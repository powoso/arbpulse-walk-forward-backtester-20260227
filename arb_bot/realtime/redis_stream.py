from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from arb_bot.config import ScannerConfig
from arb_bot.realtime.models import MarketSignal, NormalizedBook

try:
    import redis.asyncio as redis_async  # type: ignore[import-untyped]
except ModuleNotFoundError:  # pragma: no cover
    redis_async = None  # type: ignore[assignment]

LOGGER = logging.getLogger(__name__)


class BaseStreamSink:
    async def publish_tick(self, tick: NormalizedBook) -> None:
        raise NotImplementedError

    async def publish_signal(self, signal: MarketSignal) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError


class NoopStreamSink(BaseStreamSink):
    async def publish_tick(self, tick: NormalizedBook) -> None:
        return

    async def publish_signal(self, signal: MarketSignal) -> None:
        return

    async def close(self) -> None:
        return


class RedisStreamSink(BaseStreamSink):
    def __init__(
        self,
        *,
        redis_url: str,
        tick_stream: str,
        signal_stream: str,
        maxlen: int,
    ) -> None:
        self._redis_url = redis_url
        self._tick_stream = tick_stream
        self._signal_stream = signal_stream
        self._maxlen = max(1_000, maxlen)
        self._client: Any | None = None
        self._connect_lock = asyncio.Lock()

    async def publish_tick(self, tick: NormalizedBook) -> None:
        await self._xadd(self._tick_stream, tick.as_dict())

    async def publish_signal(self, signal: MarketSignal) -> None:
        await self._xadd(self._signal_stream, signal.as_dict())

    async def close(self) -> None:
        client = self._client
        if client is None:
            return
        self._client = None
        close_fn = getattr(client, "aclose", None) or getattr(client, "close", None)
        if close_fn is None:
            return
        result = close_fn()
        if asyncio.iscoroutine(result):
            await result

    async def _xadd(self, stream: str, payload: dict[str, Any]) -> None:
        try:
            client = await self._ensure_client()
            fields = {
                key: json.dumps(value, separators=(",", ":")) if isinstance(value, (dict, list)) else str(value)
                for key, value in payload.items()
            }
            await client.xadd(stream, fields, maxlen=self._maxlen, approximate=True)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Redis stream publish failed stream=%s err=%s", stream, exc)
            await self.close()

    async def _ensure_client(self) -> Any:
        if redis_async is None:  # pragma: no cover
            raise RuntimeError("redis package is required for Redis stream publishing")
        if self._client is not None:
            return self._client
        async with self._connect_lock:
            if self._client is not None:
                return self._client
            client = redis_async.from_url(self._redis_url, decode_responses=True)
            try:
                await client.ping()
            except Exception:
                close_fn = getattr(client, "aclose", None) or getattr(client, "close", None)
                if close_fn is not None:
                    result = close_fn()
                    if asyncio.iscoroutine(result):
                        await result
                raise
            self._client = client
            return client


def create_stream_sink(scanner_cfg: ScannerConfig) -> BaseStreamSink:
    if not scanner_cfg.redis_url:
        return NoopStreamSink()
    if redis_async is None:
        LOGGER.warning("redis package not installed; Redis stream publishing disabled")
        return NoopStreamSink()
    return RedisStreamSink(
        redis_url=scanner_cfg.redis_url,
        tick_stream=scanner_cfg.redis_tick_stream,
        signal_stream=scanner_cfg.redis_signal_stream,
        maxlen=scanner_cfg.redis_maxlen,
    )
