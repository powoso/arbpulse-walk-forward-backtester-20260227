from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

from arb_bot.config import BotConfig, MarketConfig, VenueConfig
from arb_bot.connectors.base import BaseVenueConnector, extract_top_of_book, normalize_price
from arb_bot.http_client import ThrottledHTTPClient
from arb_bot.models import OrderFill, OrderRequest, Quote
from arb_bot.rate_limit import AsyncRateLimiter

LOGGER = logging.getLogger(__name__)


class PolymarketConnector(BaseVenueConnector):
    name = "polymarket"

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
                    LOGGER.warning("Polymarket quote fetch failed: %s", result)
                    continue
                if result is not None:
                    yield result
            await asyncio.sleep(poll_interval_s)

    async def submit_order(self, order: OrderRequest) -> OrderFill:
        if self._private is None:
            raise RuntimeError("Polymarket private client is not configured")
        payload = {
            "market_id": order.market_id,
            "contract": order.leg.value,
            "side": order.side.value.lower(),
            "size": order.contracts,
            "price": round(order.limit_price, 6),
            "type": "limit",
        }
        raw = await self._private.post_json(
            self._venue_cfg.execution_endpoint,
            json_body=payload,
        )
        return _order_fill_from_payload(order, raw, default_venue=self.name)

    async def _fetch_market_quote(self, market: MarketConfig) -> Quote | None:
        if self._venue_cfg.quote_mode == "token_books":
            if not market.yes_token_id or not market.no_token_id:
                LOGGER.warning(
                    "Skipping market %s: quote_mode=token_books requires yes_token_id/no_token_id",
                    market.market_id,
                )
                return None
            yes_book, no_book = await asyncio.gather(
                self._public.get_json(
                    self._venue_cfg.orderbook_endpoint,
                    params={"token_id": market.yes_token_id},
                ),
                self._public.get_json(
                    self._venue_cfg.orderbook_endpoint,
                    params={"token_id": market.no_token_id},
                ),
            )
            yes_bid, yes_bid_size, yes_ask, yes_ask_size = extract_top_of_book(yes_book)
            no_bid, no_bid_size, no_ask, no_ask_size = extract_top_of_book(no_book)
            return Quote(
                venue=self.name,
                market_id=market.market_id,
                yes_bid=yes_bid,
                yes_ask=yes_ask,
                no_bid=no_bid,
                no_ask=no_ask,
                yes_bid_size=yes_bid_size,
                yes_ask_size=yes_ask_size,
                no_bid_size=no_bid_size,
                no_ask_size=no_ask_size,
            )

        # Fallback mode: endpoint returns both YES/NO in one payload.
        endpoint = self._venue_cfg.orderbook_endpoint_template.format(market_id=market.market_id)
        raw = await self._public.get_json(endpoint)
        return _quote_from_single_payload(self.name, market.market_id, raw)


def _auth_headers(api_key_env: str | None, api_secret_env: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key_env:
        key = os.getenv(api_key_env)
        if key:
            headers["X-API-KEY"] = key
    if api_secret_env:
        secret = os.getenv(api_secret_env)
        if secret:
            headers["X-API-SECRET"] = secret
    return headers


def _quote_from_single_payload(venue: str, market_id: str, payload: dict[str, Any]) -> Quote:
    yes_bid = normalize_price(payload.get("yes_bid"))
    yes_ask = normalize_price(payload.get("yes_ask"))
    no_bid = normalize_price(payload.get("no_bid"))
    no_ask = normalize_price(payload.get("no_ask"))

    return Quote(
        venue=venue,
        market_id=market_id,
        yes_bid=yes_bid,
        yes_ask=yes_ask,
        no_bid=no_bid,
        no_ask=no_ask,
        yes_bid_size=float(payload.get("yes_bid_size", 0.0) or 0.0),
        yes_ask_size=float(payload.get("yes_ask_size", 0.0) or 0.0),
        no_bid_size=float(payload.get("no_bid_size", 0.0) or 0.0),
        no_ask_size=float(payload.get("no_ask_size", 0.0) or 0.0),
    )


def _order_fill_from_payload(
    order: OrderRequest,
    payload: dict[str, Any],
    *,
    default_venue: str,
) -> OrderFill:
    data = payload.get("order", payload)
    filled_contracts = int(data.get("filled_size", data.get("filled_contracts", order.contracts)) or 0)
    avg_fill_price = normalize_price(data.get("avg_price", data.get("filled_price", order.limit_price)))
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

