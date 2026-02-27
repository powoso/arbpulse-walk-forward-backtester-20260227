from __future__ import annotations

import asyncio
import time
from collections import deque


class AsyncRateLimiter:
    """Token-window limiter for request throttling."""

    def __init__(self, max_requests: int, per_seconds: float) -> None:
        self.max_requests = max(1, max_requests)
        self.per_seconds = max(0.001, per_seconds)
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            sleep_for = 0.0
            async with self._lock:
                now = time.monotonic()
                while self._timestamps and now - self._timestamps[0] >= self.per_seconds:
                    self._timestamps.popleft()

                if len(self._timestamps) < self.max_requests:
                    self._timestamps.append(now)
                    return

                sleep_for = self.per_seconds - (now - self._timestamps[0])

            await asyncio.sleep(max(0.0, sleep_for))

