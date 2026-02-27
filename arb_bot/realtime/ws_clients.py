from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from arb_bot.config import ScannerVenueConfig
from arb_bot.connectors.base import extract_top_of_book
from arb_bot.rate_limit import AsyncRateLimiter
from arb_bot.realtime.models import VenueBookMessage

try:
    import websockets
except ModuleNotFoundError:  # pragma: no cover
    websockets = None  # type: ignore[assignment]

LOGGER = logging.getLogger(__name__)

ParserResult = tuple[str, dict[str, Any], datetime | None]
MessageParser = Callable[[dict[str, Any], ScannerVenueConfig], Iterable[ParserResult]]


def parser_registry() -> dict[str, MessageParser]:
    return {
        "generic": parse_generic_message,
        "kalshi": parse_generic_message,
        "polymarket": parse_polymarket_message,
    }


def parse_generic_message(payload: dict[str, Any], cfg: ScannerVenueConfig) -> list[ParserResult]:
    events: list[ParserResult] = []
    for item in _iter_items(payload):
        market_id = _market_id_from_payload(item)
        if not market_id:
            continue
        ts = _timestamp_from_payload(item)
        events.append((market_id, item, ts))
    return events


def parse_polymarket_message(payload: dict[str, Any], cfg: ScannerVenueConfig) -> list[ParserResult]:
    events: list[ParserResult] = []

    for item in _iter_items(payload):
        token_id = _first_non_empty(item, ("token_id", "asset_id", "token", "asset"))
        market_id = _market_id_from_payload(item)
        ts = _timestamp_from_payload(item)

        if not market_id and token_id:
            alias = cfg.market_aliases.get(str(token_id), "")
            if ":" in alias:
                canonical_market, leg = alias.split(":", 1)
                bid, bid_size, ask, ask_size = extract_top_of_book(item)
                leg_name = leg.strip().upper()
                if leg_name == "YES":
                    book_payload = {
                        "yes_bid": bid,
                        "yes_ask": ask,
                        "yes_bid_size": bid_size,
                        "yes_ask_size": ask_size,
                    }
                    events.append((canonical_market, book_payload, ts))
                    continue
                if leg_name == "NO":
                    book_payload = {
                        "no_bid": bid,
                        "no_ask": ask,
                        "no_bid_size": bid_size,
                        "no_ask_size": ask_size,
                    }
                    events.append((canonical_market, book_payload, ts))
                    continue
            elif alias:
                market_id = alias

        if market_id:
            events.append((market_id, item, ts))

    return events


def _iter_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(payload, list):
        for entry in payload:
            if isinstance(entry, dict):
                items.append(entry)
        return items

    if not isinstance(payload, dict):
        return items

    for key in ("data", "markets", "books", "updates"):
        value = payload.get(key)
        if isinstance(value, list):
            for entry in value:
                if isinstance(entry, dict):
                    items.append(entry)
            if items:
                return items
    items.append(payload)
    return items


def _market_id_from_payload(payload: dict[str, Any]) -> str:
    market_id = _first_non_empty(
        payload,
        (
            "market_id",
            "marketId",
            "ticker",
            "symbol",
            "id",
        ),
    )
    return str(market_id) if market_id else ""


def _timestamp_from_payload(payload: dict[str, Any]) -> datetime | None:
    from arb_bot.realtime.normalizer import _safe_timestamp  # local import avoids cycle

    return _safe_timestamp(_first_non_empty(payload, ("ts", "timestamp", "time", "updated_at")))


def _first_non_empty(payload: dict[str, Any], keys: tuple[str, ...]) -> Any | None:
    for key in keys:
        value = payload.get(key)
        if value is not None and value != "":
            return value
    return None


class WebSocketVenueWorker:
    def __init__(
        self,
        *,
        venue_name: str,
        venue_cfg: ScannerVenueConfig,
        parser: MessageParser,
        out_queue: asyncio.Queue[VenueBookMessage],
        reconnect_initial_backoff_s: float,
        reconnect_max_backoff_s: float,
    ) -> None:
        self._venue_name = venue_name
        self._cfg = venue_cfg
        self._parser = parser
        self._queue = out_queue
        self._initial_backoff = max(0.1, reconnect_initial_backoff_s)
        self._max_backoff = max(self._initial_backoff, reconnect_max_backoff_s)
        self._send_limiter = AsyncRateLimiter(
            max_requests=venue_cfg.rate_limit.max_requests,
            per_seconds=venue_cfg.rate_limit.per_seconds,
        )

    async def run(self) -> None:
        if websockets is None:
            raise RuntimeError("websockets package is required for scanner mode")

        backoff = self._initial_backoff
        while True:
            try:
                await self._run_connected()
                backoff = self._initial_backoff
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning(
                    "Scanner socket disconnected venue=%s err=%s reconnect=%.2fs",
                    self._venue_name,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(self._max_backoff, backoff * 2.0)

    async def _run_connected(self) -> None:
        assert websockets is not None
        async with websockets.connect(self._cfg.ws_url, ping_interval=20, ping_timeout=20) as socket:
            await self._send_subscribe_messages(socket)
            async for raw_message in socket:
                payload = _decode_ws_payload(raw_message)
                if payload is None:
                    continue
                for market_id, book_payload, ts in self._parser(payload, self._cfg):
                    if not market_id:
                        continue
                    message = VenueBookMessage(
                        venue=self._venue_name,
                        market_id=str(market_id),
                        payload=book_payload,
                        ts=ts,
                    )
                    self._enqueue(message)

    async def _send_subscribe_messages(self, socket: Any) -> None:
        for message in self._cfg.subscribe:
            await self._send_limiter.acquire()
            if isinstance(message, str):
                await socket.send(message)
                continue
            await socket.send(json.dumps(message))

    def _enqueue(self, message: VenueBookMessage) -> None:
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                self._queue.put_nowait(message)
            except asyncio.QueueFull:
                return


def _decode_ws_payload(raw_message: Any) -> dict[str, Any] | None:
    if isinstance(raw_message, bytes):
        text = raw_message.decode("utf-8", errors="replace")
    elif isinstance(raw_message, str):
        text = raw_message
    else:
        return None

    text = text.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        return {"data": parsed}
    return None
