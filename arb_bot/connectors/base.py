from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from arb_bot.models import OrderFill, OrderRequest, Quote


class BaseVenueConnector(ABC):
    name: str

    @abstractmethod
    async def stream_quotes(self, poll_interval_s: float) -> AsyncIterator[Quote]:
        raise NotImplementedError

    @abstractmethod
    async def submit_order(self, order: OrderRequest) -> OrderFill:
        raise NotImplementedError

    @abstractmethod
    async def close(self) -> None:
        raise NotImplementedError


def normalize_price(value: Any) -> float:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return 0.0
    if price > 1.0:
        price = price / 100.0
    return max(0.0, min(1.0, price))


def normalize_size(value: Any) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def extract_top_of_book(payload: dict[str, Any]) -> tuple[float, float, float, float]:
    bids = payload.get("bids") or payload.get("buy") or payload.get("yes_bids") or []
    asks = payload.get("asks") or payload.get("sell") or payload.get("yes_asks") or []

    best_bid, bid_size = _best_bid(bids)
    best_ask, ask_size = _best_ask(asks)
    return best_bid, bid_size, best_ask, ask_size


def _best_bid(levels: Any) -> tuple[float, float]:
    best_price = 0.0
    best_size = 0.0
    for level in _iter_levels(levels):
        price = normalize_price(level[0])
        size = normalize_size(level[1])
        if price > best_price:
            best_price = price
            best_size = size
    return best_price, best_size


def _best_ask(levels: Any) -> tuple[float, float]:
    best_price = 1.1
    best_size = 0.0
    for level in _iter_levels(levels):
        price = normalize_price(level[0])
        size = normalize_size(level[1])
        if 0.0 < price < best_price:
            best_price = price
            best_size = size
    if best_price > 1.0:
        return 0.0, 0.0
    return best_price, best_size


def _iter_levels(levels: Any) -> list[tuple[float, float]]:
    output: list[tuple[float, float]] = []
    if isinstance(levels, list):
        for level in levels:
            if isinstance(level, dict):
                output.append(
                    (
                        level.get("price", level.get("p")),
                        level.get("size", level.get("quantity", level.get("q", 0))),
                    )
                )
            elif isinstance(level, (tuple, list)) and len(level) >= 2:
                output.append((level[0], level[1]))
    return output

