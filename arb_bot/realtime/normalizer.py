from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from arb_bot.realtime.models import NormalizedBook, utc_now


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 10_000_000_000:
            ts = ts / 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _first(payload: dict[str, Any], keys: tuple[str, ...]) -> Any | None:
    for key in keys:
        value = payload.get(key)
        if value is not None:
            return value
    return None


def _normalize_price(value: Any, *, tick_size: float, side: str) -> float:
    price = _safe_float(value)
    if price > 1.0:
        price = price / 100.0
    price = max(0.0, min(1.0, price))
    tick = max(0.0001, tick_size)
    steps = price / tick
    if side == "bid":
        normalized = math.floor(steps + 1e-12) * tick
    else:
        normalized = math.ceil(steps - 1e-12) * tick
    return max(0.0, min(1.0, round(normalized, 6)))


def _normalize_size(value: Any) -> float:
    return max(0.0, _safe_float(value))


def _extract_leg(payload: dict[str, Any], leg: str) -> tuple[float, float, float, float]:
    direct = payload.get(leg)
    if isinstance(direct, dict):
        bid = _first(direct, ("bid", "best_bid", "b"))
        ask = _first(direct, ("ask", "best_ask", "a"))
        bid_size = _first(direct, ("bid_size", "best_bid_size", "size_bid", "bs"))
        ask_size = _first(direct, ("ask_size", "best_ask_size", "size_ask", "as"))
        return _safe_float(bid), _safe_float(ask), _safe_float(bid_size), _safe_float(ask_size)

    bid = _first(
        payload,
        (
            f"{leg}_bid",
            f"{leg}Bid",
            f"{leg}_best_bid",
            f"{leg}_price_bid",
        ),
    )
    ask = _first(
        payload,
        (
            f"{leg}_ask",
            f"{leg}Ask",
            f"{leg}_best_ask",
            f"{leg}_price_ask",
        ),
    )
    bid_size = _first(
        payload,
        (
            f"{leg}_bid_size",
            f"{leg}BidSize",
            f"{leg}_size_bid",
        ),
    )
    ask_size = _first(
        payload,
        (
            f"{leg}_ask_size",
            f"{leg}AskSize",
            f"{leg}_size_ask",
        ),
    )
    return _safe_float(bid), _safe_float(ask), _safe_float(bid_size), _safe_float(ask_size)


class BookNormalizer:
    def normalize(
        self,
        *,
        venue: str,
        market_id: str,
        canonical_market_id: str,
        payload: dict[str, Any],
        tick_size: float,
        explicit_ts: datetime | None = None,
    ) -> NormalizedBook | None:
        yes_bid_raw, yes_ask_raw, yes_bid_size_raw, yes_ask_size_raw = _extract_leg(payload, "yes")
        no_bid_raw, no_ask_raw, no_bid_size_raw, no_ask_size_raw = _extract_leg(payload, "no")

        if no_bid_raw <= 0 and yes_ask_raw > 0:
            no_bid_raw = max(0.0, 1.0 - yes_ask_raw)
        if no_ask_raw <= 0 and yes_bid_raw > 0:
            no_ask_raw = max(0.0, 1.0 - yes_bid_raw)
        if yes_bid_raw <= 0 and no_ask_raw > 0:
            yes_bid_raw = max(0.0, 1.0 - no_ask_raw)
        if yes_ask_raw <= 0 and no_bid_raw > 0:
            yes_ask_raw = max(0.0, 1.0 - no_bid_raw)

        yes_bid = _normalize_price(yes_bid_raw, tick_size=tick_size, side="bid")
        yes_ask = _normalize_price(yes_ask_raw, tick_size=tick_size, side="ask")
        no_bid = _normalize_price(no_bid_raw, tick_size=tick_size, side="bid")
        no_ask = _normalize_price(no_ask_raw, tick_size=tick_size, side="ask")

        yes_bid_size = _normalize_size(yes_bid_size_raw)
        yes_ask_size = _normalize_size(yes_ask_size_raw)
        no_bid_size = _normalize_size(no_bid_size_raw)
        no_ask_size = _normalize_size(no_ask_size_raw)

        if yes_bid <= 0 and yes_ask <= 0 and no_bid <= 0 and no_ask <= 0:
            return None
        if 0.0 < yes_ask < yes_bid:
            yes_ask = yes_bid
        if 0.0 < no_ask < no_bid:
            no_ask = no_bid

        timestamp = (
            explicit_ts
            or _safe_timestamp(_first(payload, ("ts", "timestamp", "time", "updated_at")))
            or utc_now()
        )
        return NormalizedBook(
            venue=venue,
            market_id=market_id,
            canonical_market_id=canonical_market_id,
            yes_bid=yes_bid,
            yes_ask=yes_ask,
            no_bid=no_bid,
            no_ask=no_ask,
            yes_bid_size=yes_bid_size,
            yes_ask_size=yes_ask_size,
            no_bid_size=no_bid_size,
            no_ask_size=no_ask_size,
            tick_size=max(0.0001, tick_size),
            ts=timestamp,
            raw_payload=payload,
        )
