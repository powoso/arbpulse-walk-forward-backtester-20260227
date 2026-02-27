from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ContractLeg(str, Enum):
    YES = "YES"
    NO = "NO"


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class ArbDirection(str, Enum):
    LONG_BOTH = "LONG_BOTH"
    SHORT_BOTH = "SHORT_BOTH"


@dataclass(slots=True)
class Quote:
    venue: str
    market_id: str
    yes_bid: float
    yes_ask: float
    no_bid: float
    no_ask: float
    yes_bid_size: float = 0.0
    yes_ask_size: float = 0.0
    no_bid_size: float = 0.0
    no_ask_size: float = 0.0
    ts: datetime = field(default_factory=utc_now)


@dataclass(slots=True)
class ArbitrageOpportunity:
    quote: Quote
    direction: ArbDirection
    gross_edge_per_contract: float
    net_edge_per_contract: float
    edge_bps: float
    capital_per_contract: float
    max_contracts_liquidity: int


@dataclass(slots=True)
class OrderRequest:
    venue: str
    market_id: str
    leg: ContractLeg
    side: OrderSide
    contracts: int
    limit_price: float
    quote_ts: datetime


@dataclass(slots=True)
class OrderFill:
    venue: str
    market_id: str
    leg: ContractLeg
    side: OrderSide
    requested_contracts: int
    filled_contracts: int
    requested_price: float
    avg_fill_price: float
    status: str
    venue_order_id: str
    ts: datetime = field(default_factory=utc_now)


@dataclass(slots=True)
class ExecutedArbitrage:
    opportunity: ArbitrageOpportunity
    contracts: int
    yes_fill: OrderFill
    no_fill: OrderFill
    expected_profit: float
    realized_locked_in_profit: float
    average_slippage_bps: float
    ts: datetime = field(default_factory=utc_now)
