from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat()


@dataclass(slots=True)
class VenueBookMessage:
    venue: str
    market_id: str
    payload: dict[str, Any]
    ts: datetime | None = None
    received_at: datetime = field(default_factory=utc_now)


@dataclass(slots=True)
class NormalizedBook:
    venue: str
    market_id: str
    canonical_market_id: str
    yes_bid: float
    yes_ask: float
    no_bid: float
    no_ask: float
    yes_bid_size: float
    yes_ask_size: float
    no_bid_size: float
    no_ask_size: float
    tick_size: float
    ts: datetime = field(default_factory=utc_now)
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "venue": self.venue,
            "market_id": self.market_id,
            "canonical_market_id": self.canonical_market_id,
            "yes_bid": self.yes_bid,
            "yes_ask": self.yes_ask,
            "no_bid": self.no_bid,
            "no_ask": self.no_ask,
            "yes_bid_size": self.yes_bid_size,
            "yes_ask_size": self.yes_ask_size,
            "no_bid_size": self.no_bid_size,
            "no_ask_size": self.no_ask_size,
            "tick_size": self.tick_size,
            "ts": iso_utc(self.ts),
        }


@dataclass(slots=True)
class MarketSignal:
    market_id: str
    generated_at: datetime
    direction: str
    long_edge_per_contract: float
    short_edge_per_contract: float
    arbitrage_score: float
    momentum_bps: float
    liquidity_imbalance: float
    expected_value: float
    executable_contracts: int
    confidence: float
    best_yes_bid: float
    best_yes_bid_venue: str
    best_yes_ask: float
    best_yes_ask_venue: str
    best_no_bid: float
    best_no_bid_venue: str
    best_no_ask: float
    best_no_ask_venue: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "market_id": self.market_id,
            "generated_at": iso_utc(self.generated_at),
            "direction": self.direction,
            "long_edge_per_contract": self.long_edge_per_contract,
            "short_edge_per_contract": self.short_edge_per_contract,
            "arbitrage_score": self.arbitrage_score,
            "momentum_bps": self.momentum_bps,
            "liquidity_imbalance": self.liquidity_imbalance,
            "expected_value": self.expected_value,
            "executable_contracts": self.executable_contracts,
            "confidence": self.confidence,
            "best_yes_bid": self.best_yes_bid,
            "best_yes_bid_venue": self.best_yes_bid_venue,
            "best_yes_ask": self.best_yes_ask,
            "best_yes_ask_venue": self.best_yes_ask_venue,
            "best_no_bid": self.best_no_bid,
            "best_no_bid_venue": self.best_no_bid_venue,
            "best_no_ask": self.best_no_ask,
            "best_no_ask_venue": self.best_no_ask_venue,
        }
