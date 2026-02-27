from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib import error as url_error
from urllib import parse as url_parse
from urllib import request as url_request

from arb_bot.rate_limit import AsyncRateLimiter


class HTTPRequestError(Exception):
    def __init__(self, status_code: int | None, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class ThrottledHTTPClient:
    def __init__(
        self,
        *,
        base_url: str,
        limiter: AsyncRateLimiter,
        timeout_s: float = 10.0,
        retries: int = 3,
        backoff_s: float = 0.35,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._limiter = limiter
        self._timeout_s = timeout_s
        self._retries = max(1, retries)
        self._backoff_s = max(0.0, backoff_s)
        self._headers = headers or {}

    async def close(self) -> None:
        return

    async def get_json(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self._request_json("GET", path, params=params)

    async def post_json(self, path: str, *, json_body: dict[str, Any]) -> dict[str, Any]:
        return await self._request_json("POST", path, json_body=json_body)

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(1, self._retries + 1):
            try:
                await self._limiter.acquire()
                return await asyncio.to_thread(
                    self._request_json_sync,
                    method,
                    path,
                    params,
                    json_body,
                )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                status_code = getattr(exc, "status_code", None)
                should_retry = (
                    status_code in {429, 500, 502, 503, 504}
                    or status_code is None
                )
                if attempt < self._retries and should_retry:
                    await asyncio.sleep(self._backoff_s * attempt)
                    continue
                break
        assert last_error is not None
        raise last_error

    def _request_json_sync(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None,
        json_body: dict[str, Any] | None,
    ) -> dict[str, Any]:
        url = self._build_url(path, params)
        payload = None
        headers = dict(self._headers)
        if json_body is not None:
            payload = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = url_request.Request(
            url=url,
            method=method,
            data=payload,
            headers=headers,
        )
        try:
            with url_request.urlopen(request, timeout=self._timeout_s) as response:
                status_code = getattr(response, "status", 200)
                body = response.read().decode("utf-8")
                if status_code >= 400:
                    raise HTTPRequestError(status_code, body)
                parsed = json.loads(body) if body else {}
                return parsed if isinstance(parsed, dict) else {"data": parsed}
        except url_error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise HTTPRequestError(exc.code, body) from exc
        except url_error.URLError as exc:
            raise HTTPRequestError(None, str(exc.reason)) from exc

    def _build_url(self, path: str, params: dict[str, Any] | None) -> str:
        base = path if path.startswith("http://") or path.startswith("https://") else f"{self._base_url}/{path.lstrip('/')}"
        if not params:
            return base
        query = url_parse.urlencode({key: value for key, value in params.items() if value is not None})
        separator = "&" if "?" in base else "?"
        return f"{base}{separator}{query}"

