from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

from arb_bot.config import BotConfig, MarketConfig, VenueConfig
from arb_bot.connectors.base import BaseVenueConnector, extract_top_of_book, normalize_price, normalize_size
from arb_bot.http_client import ThrottledHTTPClient
from arb_bot.models import OrderFill, OrderRequest, Quote
from arb_bot.rate_limit import AsyncRateLimiter

LOGGER = logging.getLogger(__name__)


class KalshiConnector(BaseVenueConnector):
    name = "kalshi"

    def __init__(self, venue_cfg: VenueConfig, bot_cfg: BotConfig) -> None:
        self._venue_cfg = venue_cfg
        self._bot_cfg = bot_cfg
        limiter = AsyncRateLimiter(
            max_requests=venue_cfg.rate_limit.max_requests,
            per_seconds=venue_cfg.rate_limit.per_seconds,
        )
        self._public = ThrottledHTTPClient(
            base_url=venue_cfg.public_base_url,
            limiter=limiter,
            timeout_s=bot_cfg.request_timeout_s,
            retries=bot_cfg.retry_attempts,
            backoff_s=bot_cfg.retry_backoff_s,
        )

        self._private: ThrottledHTTPClient | None = None
        private_base_url = venue_cfg.private_base_url or venue_cfg.public_base_url
        if private_base_url:
            self._private = ThrottledHTTPClient(
                base_url=private_base_url,
                limiter=limiter,
                timeout_s=bot_cfg.request_timeout_s,
                retries=bot_cfg.retry_attempts,
                backoff_s=bot_cfg.retry_backoff_s,
                headers=_auth_headers(venue_cfg.api_key_env, venue_cfg.api_secret_env),
            )

    async def close(self) -> None:
        await self._public.close()
        if self._private is not None:
            await self._private.close()

    async def stream_quotes(self, poll_interval_s: float) -> AsyncIterator[Quote]:
        while True:
            tasks = [self._fetch_market_quote(market) for market in self._venue_cfg.markets]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    LOGGER.warning("Kalshi quote fetch failed: %s", result)
                    continue
                if result is not None:
                    yield result
            await asyncio.sleep(poll_interval_s)

    async def submit_order(self, order: OrderRequest) -> OrderFill:
        if self._private is None:
            raise RuntimeError("Kalshi private client is not configured")
        payload = {
            "ticker": order.market_id,
            "side": order.side.value.lower(),
            "yes_no": order.leg.value.lower(),
            "count": order.contracts,
            "type": "limit",
            "price": int(round(order.limit_price * 100)),
        }
        raw = await self._private.post_json(self._venue_cfg.execution_endpoint, json_body=payload)
        return _order_fill_from_payload(order, raw, default_venue=self.name)

    async def _fetch_market_quote(self, market: MarketConfig) -> Quote | None:
        endpoint = self._venue_cfg.orderbook_endpoint_template.format(market_id=market.market_id)
        raw = await self._public.get_json(endpoint)
        quote = _quote_from_payload(self.name, market.market_id, raw)
        if quote is None:
            LOGGER.warning("Failed to parse Kalshi quote for market %s", market.market_id)
        return quote


def _auth_headers(api_key_env: str | None, api_secret_env: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key_env:
        key = os.getenv(api_key_env)
        if key:
            headers["KALSHI-ACCESS-KEY"] = key
            headers["X-API-KEY"] = key
    if api_secret_env:
        secret = os.getenv(api_secret_env)
        if secret:
            headers["X-API-SECRET"] = secret
    return headers


def _quote_from_payload(venue: str, market_id: str, payload: dict[str, Any]) -> Quote | None:
    direct = _try_direct_fields(payload, venue, market_id)
    if direct is not None:
        return direct

    orderbook = payload.get("orderbook", payload.get("book", payload))
    yes_payload = orderbook.get("yes")
    no_payload = orderbook.get("no")
    if yes_payload is None or no_payload is None:
        return None

    yes_bid, yes_bid_size, yes_ask, yes_ask_size = _extract_side_book(yes_payload)
    no_bid, no_bid_size, no_ask, no_ask_size = _extract_side_book(no_payload)

    if no_bid <= 0 and yes_ask > 0:
        no_bid = normalize_price(1.0 - yes_ask)
    if no_ask <= 0 and yes_bid > 0:
        no_ask = normalize_price(1.0 - yes_bid)

    return Quote(
        venue=venue,
        market_id=market_id,
        yes_bid=yes_bid,
        yes_ask=yes_ask,
        no_bid=no_bid,
        no_ask=no_ask,
        yes_bid_size=yes_bid_size,
        yes_ask_size=yes_ask_size,
        no_bid_size=no_bid_size,
        no_ask_size=no_ask_size,
    )


def _try_direct_fields(payload: dict[str, Any], venue: str, market_id: str) -> Quote | None:
    fields = ["yes_bid", "yes_ask", "no_bid", "no_ask"]
    if not all(field in payload for field in fields):
        return None
    return Quote(
        venue=venue,
        market_id=market_id,
        yes_bid=normalize_price(payload.get("yes_bid")),
        yes_ask=normalize_price(payload.get("yes_ask")),
        no_bid=normalize_price(payload.get("no_bid")),
        no_ask=normalize_price(payload.get("no_ask")),
        yes_bid_size=normalize_size(payload.get("yes_bid_size", 0.0)),
        yes_ask_size=normalize_size(payload.get("yes_ask_size", 0.0)),
        no_bid_size=normalize_size(payload.get("no_bid_size", 0.0)),
        no_ask_size=normalize_size(payload.get("no_ask_size", 0.0)),
    )


def _extract_side_book(side_payload: dict[str, Any]) -> tuple[float, float, float, float]:
    if any(key in side_payload for key in ("bids", "asks", "buy", "sell")):
        return extract_top_of_book(side_payload)

    bid = normalize_price(side_payload.get("bid", side_payload.get("best_bid")))
    ask = normalize_price(side_payload.get("ask", side_payload.get("best_ask")))
    bid_size = normalize_size(side_payload.get("bid_size", side_payload.get("best_bid_size", 0.0)))
    ask_size = normalize_size(side_payload.get("ask_size", side_payload.get("best_ask_size", 0.0)))
    return bid, bid_size, ask, ask_size


def _order_fill_from_payload(
    order: OrderRequest,
    payload: dict[str, Any],
    *,
    default_venue: str,
) -> OrderFill:
    data = payload.get("order", payload)
    filled_contracts = int(data.get("filled_count", data.get("filled_contracts", order.contracts)) or 0)
    raw_price = data.get("avg_fill_price", data.get("price", order.limit_price))
    avg_fill_price = normalize_price(raw_price)
    status = str(data.get("status", "accepted"))
    venue_order_id = str(data.get("id", data.get("order_id", "")))
    return OrderFill(
        venue=default_venue,
        market_id=order.market_id,
        leg=order.leg,
        side=order.side,
        requested_contracts=order.contracts,
        filled_contracts=filled_contracts,
        requested_price=order.limit_price,
        avg_fill_price=avg_fill_price,
        status=status,
        venue_order_id=venue_order_id,
    )

