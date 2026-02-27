from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib import error as url_error
from urllib import request as url_request

from arb_bot.config import ScannerConfig
from arb_bot.rate_limit import AsyncRateLimiter
from arb_bot.realtime.metrics import SignalEngine
from arb_bot.realtime.models import MarketSignal, VenueBookMessage
from arb_bot.realtime.normalizer import BookNormalizer
from arb_bot.realtime.redis_stream import BaseStreamSink, create_stream_sink
from arb_bot.realtime.ws_clients import MessageParser, WebSocketVenueWorker, parser_registry

LOGGER = logging.getLogger(__name__)

AlertCallback = Callable[[MarketSignal], None | Awaitable[None]]
TradeCallback = Callable[[MarketSignal], bool | dict[str, Any] | None | Awaitable[bool | dict[str, Any] | None]]


class RealtimeMarketScanner:
    def __init__(
        self,
        *,
        scanner_cfg: ScannerConfig,
        alert_callback: AlertCallback | None = None,
        trade_callback: TradeCallback | None = None,
        parser_overrides: dict[str, MessageParser] | None = None,
    ) -> None:
        self._cfg = scanner_cfg
        self._alert_callback = alert_callback
        self._trade_callback = trade_callback
        self._normalizer = BookNormalizer()
        self._signal_engine = SignalEngine(
            momentum_window_s=scanner_cfg.momentum_window_s,
            taker_fee_bps=scanner_cfg.taker_fee_bps,
            liquidity_target_contracts=scanner_cfg.liquidity_target_contracts,
        )
        self._queue: asyncio.Queue[VenueBookMessage] = asyncio.Queue(maxsize=scanner_cfg.queue_size)
        self._stream_sink: BaseStreamSink = create_stream_sink(scanner_cfg)
        self._webhook_limiter = AsyncRateLimiter(
            max_requests=scanner_cfg.webhook_rate_limit.max_requests,
            per_seconds=scanner_cfg.webhook_rate_limit.per_seconds,
        )
        self._trade_limiter = AsyncRateLimiter(
            max_requests=scanner_cfg.trade_rate_limit.max_requests,
            per_seconds=scanner_cfg.trade_rate_limit.per_seconds,
        )
        self._merged_books: dict[tuple[str, str], dict[str, Any]] = {}
        self._latest_signals: dict[str, MarketSignal] = {}
        self._last_dispatched_ts: dict[str, float] = {}
        self._workers = self._build_workers(parser_overrides or {})

    async def run(self, run_seconds: float | None = None) -> None:
        if not self._workers:
            raise RuntimeError("No enabled scanner venues configured")

        tasks = [asyncio.create_task(worker.run()) for worker in self._workers]
        loop = asyncio.get_running_loop()
        start = loop.time()
        try:
            while True:
                if run_seconds is not None:
                    elapsed = loop.time() - start
                    remaining = run_seconds - elapsed
                    if remaining <= 0:
                        break
                    try:
                        message = await asyncio.wait_for(self._queue.get(), timeout=min(1.0, remaining))
                    except TimeoutError:
                        continue
                else:
                    message = await self._queue.get()
                try:
                    await self._process_message(message)
                except Exception as exc:  # noqa: BLE001
                    LOGGER.warning(
                        "Scanner message handling failed venue=%s market=%s err=%s",
                        message.venue,
                        message.market_id,
                        exc,
                    )
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self._stream_sink.close()

    def _build_workers(self, parser_overrides: dict[str, MessageParser]) -> list[WebSocketVenueWorker]:
        available_parsers = parser_registry()
        available_parsers.update(parser_overrides)

        workers: list[WebSocketVenueWorker] = []
        for venue_name, venue_cfg in self._cfg.venues.items():
            if not venue_cfg.enabled:
                continue
            if not venue_cfg.ws_url:
                LOGGER.warning("Scanner venue %s is enabled but ws_url is empty", venue_name)
                continue
            parser = available_parsers.get(venue_cfg.parser)
            if parser is None:
                LOGGER.warning("Unknown scanner parser=%s for venue=%s", venue_cfg.parser, venue_name)
                continue
            workers.append(
                WebSocketVenueWorker(
                    venue_name=venue_name,
                    venue_cfg=venue_cfg,
                    parser=parser,
                    out_queue=self._queue,
                    reconnect_initial_backoff_s=self._cfg.reconnect_initial_backoff_s,
                    reconnect_max_backoff_s=self._cfg.reconnect_max_backoff_s,
                )
            )
        return workers

    async def _process_message(self, message: VenueBookMessage) -> None:
        venue_cfg = self._cfg.venues.get(message.venue)
        if venue_cfg is None:
            return
        canonical_market_id = venue_cfg.market_aliases.get(message.market_id, message.market_id)
        state_key = (message.venue, canonical_market_id)
        merged_payload = _merge_payload(self._merged_books.get(state_key, {}), message.payload)
        self._merged_books[state_key] = merged_payload
        book = self._normalizer.normalize(
            venue=message.venue,
            market_id=message.market_id,
            canonical_market_id=canonical_market_id,
            payload=merged_payload,
            tick_size=venue_cfg.tick_size,
            explicit_ts=message.ts,
        )
        if book is None:
            return

        await self._stream_sink.publish_tick(book)
        signal = self._signal_engine.update(book)
        if signal is None:
            return
        self._latest_signals[signal.market_id] = signal

        if not self._is_dispatch_candidate(signal):
            return
        await self._stream_sink.publish_signal(signal)
        await self._send_webhook(signal)
        await self._run_alert_callback(signal)
        if self._cfg.auto_trade:
            await self._run_trade_callback(signal)

    def _is_dispatch_candidate(self, signal: MarketSignal) -> bool:
        if signal.expected_value < self._cfg.min_expected_value:
            return False
        if signal.arbitrage_score <= 0:
            return False

        top_signals = sorted(
            self._latest_signals.values(),
            key=lambda item: item.expected_value,
            reverse=True,
        )[: self._cfg.top_n]
        if signal.market_id not in {item.market_id for item in top_signals}:
            return False

        now = time.monotonic()
        last_dispatched = self._last_dispatched_ts.get(signal.market_id, 0.0)
        if now - last_dispatched < self._cfg.signal_cooldown_s:
            return False
        self._last_dispatched_ts[signal.market_id] = now
        return True

    async def _send_webhook(self, signal: MarketSignal) -> None:
        if not self._cfg.webhook_url:
            return
        await self._webhook_limiter.acquire()
        payload = {"signal": signal.as_dict()}
        for attempt in range(1, self._cfg.webhook_retries + 1):
            try:
                await asyncio.to_thread(
                    _post_json,
                    self._cfg.webhook_url,
                    payload,
                    self._cfg.webhook_timeout_s,
                )
                return
            except Exception as exc:  # noqa: BLE001
                if attempt >= self._cfg.webhook_retries:
                    LOGGER.warning("Webhook delivery failed market=%s err=%s", signal.market_id, exc)
                    return
                await asyncio.sleep(self._cfg.webhook_backoff_s * attempt)

    async def _run_alert_callback(self, signal: MarketSignal) -> None:
        callback = self._alert_callback
        if callback is None:
            return
        try:
            result = callback(signal)
            if inspect.isawaitable(result):
                await result
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Alert callback failed market=%s err=%s", signal.market_id, exc)

    async def _run_trade_callback(self, signal: MarketSignal) -> None:
        callback = self._trade_callback
        if callback is None:
            return
        await self._trade_limiter.acquire()
        try:
            decision = callback(signal)
            if inspect.isawaitable(decision):
                decision = await decision
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Trade callback failed market=%s err=%s", signal.market_id, exc)
            return

        if decision is False or decision is None:
            return
        if isinstance(decision, dict):
            LOGGER.info("Auto-trade callback accepted market=%s payload=%s", signal.market_id, json.dumps(decision))
            return
        LOGGER.info("Auto-trade callback accepted market=%s", signal.market_id)


def _post_json(url: str, payload: dict[str, Any], timeout_s: float) -> None:
    body = json.dumps(payload).encode("utf-8")
    request = url_request.Request(
        url=url,
        method="POST",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with url_request.urlopen(request, timeout=timeout_s) as response:
            status = getattr(response, "status", 200)
            if status >= 300:
                raise RuntimeError(f"webhook returned status {status}")
    except url_error.URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc


def _merge_payload(previous: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    merged = dict(previous)
    for key, value in update.items():
        if key in {"yes", "no"} and isinstance(value, dict):
            prior = merged.get(key)
            if isinstance(prior, dict):
                next_leg = dict(prior)
                next_leg.update(value)
                merged[key] = next_leg
                continue
        merged[key] = value
    return merged
