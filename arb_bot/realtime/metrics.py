from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime

from arb_bot.realtime.models import MarketSignal, NormalizedBook


class SignalEngine:
    def __init__(
        self,
        *,
        momentum_window_s: float,
        taker_fee_bps: float,
        liquidity_target_contracts: int,
    ) -> None:
        self._momentum_window_s = max(5.0, momentum_window_s)
        self._taker_fee_bps = max(0.0, taker_fee_bps)
        self._liquidity_target = max(1, liquidity_target_contracts)
        self._books_by_market: dict[str, dict[str, NormalizedBook]] = defaultdict(dict)
        self._mid_history: dict[str, deque[tuple[float, float]]] = defaultdict(deque)

    def update(self, book: NormalizedBook) -> MarketSignal | None:
        market_id = book.canonical_market_id
        self._books_by_market[market_id][book.venue] = book
        books = self._books_by_market[market_id]
        if not books:
            return None

        best_yes_bid = self._best_bid(books, "yes")
        best_yes_ask = self._best_ask(books, "yes")
        best_no_bid = self._best_bid(books, "no")
        best_no_ask = self._best_ask(books, "no")
        if best_yes_bid is None or best_yes_ask is None or best_no_bid is None or best_no_ask is None:
            return None

        yes_bid, yes_bid_size, yes_bid_venue = best_yes_bid
        yes_ask, yes_ask_size, yes_ask_venue = best_yes_ask
        no_bid, no_bid_size, no_bid_venue = best_no_bid
        no_ask, no_ask_size, no_ask_venue = best_no_ask

        long_combined = yes_ask + no_ask
        short_combined = yes_bid + no_bid
        long_fee = long_combined * (self._taker_fee_bps / 10_000.0)
        short_fee = short_combined * (self._taker_fee_bps / 10_000.0)
        long_edge = 1.0 - long_combined - long_fee
        short_edge = short_combined - 1.0 - short_fee
        arb_edge = max(0.0, long_edge, short_edge)
        direction = "LONG_BOTH" if long_edge >= short_edge else "SHORT_BOTH"
        contracts = int(max(0.0, min(yes_ask_size, no_ask_size))) if direction == "LONG_BOTH" else int(
            max(0.0, min(yes_bid_size, no_bid_size))
        )

        imbalance = self._liquidity_imbalance(books)
        momentum_bps = self._update_momentum(
            market_id,
            ts=book.ts,
            yes_bid=yes_bid,
            yes_ask=yes_ask,
        )
        confidence = self._confidence(
            contracts=contracts,
            momentum_bps=momentum_bps,
            imbalance=imbalance,
        )
        expected_value = arb_edge * max(1, contracts) * (1.0 + confidence)

        return MarketSignal(
            market_id=market_id,
            generated_at=book.ts,
            direction=direction,
            long_edge_per_contract=long_edge,
            short_edge_per_contract=short_edge,
            arbitrage_score=arb_edge * 10_000.0,
            momentum_bps=momentum_bps,
            liquidity_imbalance=imbalance,
            expected_value=expected_value,
            executable_contracts=contracts,
            confidence=confidence,
            best_yes_bid=yes_bid,
            best_yes_bid_venue=yes_bid_venue,
            best_yes_ask=yes_ask,
            best_yes_ask_venue=yes_ask_venue,
            best_no_bid=no_bid,
            best_no_bid_venue=no_bid_venue,
            best_no_ask=no_ask,
            best_no_ask_venue=no_ask_venue,
        )

    def _best_bid(
        self,
        books: dict[str, NormalizedBook],
        leg: str,
    ) -> tuple[float, float, str] | None:
        best_price = 0.0
        best_size = 0.0
        best_venue = ""
        for venue, book in books.items():
            price = book.yes_bid if leg == "yes" else book.no_bid
            size = book.yes_bid_size if leg == "yes" else book.no_bid_size
            if price > best_price:
                best_price = price
                best_size = size
                best_venue = venue
        if best_price <= 0 or not best_venue:
            return None
        return best_price, best_size, best_venue

    def _best_ask(
        self,
        books: dict[str, NormalizedBook],
        leg: str,
    ) -> tuple[float, float, str] | None:
        best_price = 2.0
        best_size = 0.0
        best_venue = ""
        for venue, book in books.items():
            price = book.yes_ask if leg == "yes" else book.no_ask
            size = book.yes_ask_size if leg == "yes" else book.no_ask_size
            if 0.0 < price < best_price:
                best_price = price
                best_size = size
                best_venue = venue
        if best_price > 1.0 or not best_venue:
            return None
        return best_price, best_size, best_venue

    def _update_momentum(self, market_id: str, *, ts: datetime, yes_bid: float, yes_ask: float) -> float:
        if yes_bid <= 0 or yes_ask <= 0:
            return 0.0
        midpoint = (yes_bid + yes_ask) / 2.0
        history = self._mid_history[market_id]
        ts_value = ts.timestamp()
        history.append((ts_value, midpoint))
        floor_ts = ts_value - self._momentum_window_s
        while history and history[0][0] < floor_ts:
            history.popleft()
        if len(history) < 2:
            return 0.0

        start_mid = history[0][1]
        if start_mid <= 0:
            return 0.0
        return ((midpoint - start_mid) / start_mid) * 10_000.0

    @staticmethod
    def _liquidity_imbalance(books: dict[str, NormalizedBook]) -> float:
        bid_liquidity = 0.0
        ask_liquidity = 0.0
        for book in books.values():
            bid_liquidity += book.yes_bid_size + book.no_bid_size
            ask_liquidity += book.yes_ask_size + book.no_ask_size
        denom = bid_liquidity + ask_liquidity
        if denom <= 0:
            return 0.0
        return (bid_liquidity - ask_liquidity) / denom

    def _confidence(self, *, contracts: int, momentum_bps: float, imbalance: float) -> float:
        liquidity_factor = min(1.0, contracts / float(self._liquidity_target))
        momentum_factor = min(1.0, abs(momentum_bps) / 200.0)
        imbalance_factor = min(1.0, abs(imbalance))
        return min(1.0, 0.55 * liquidity_factor + 0.30 * momentum_factor + 0.15 * imbalance_factor)
