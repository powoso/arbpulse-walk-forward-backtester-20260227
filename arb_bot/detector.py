from __future__ import annotations

from arb_bot.config import BotConfig
from arb_bot.models import ArbDirection, ArbitrageOpportunity, Quote


class ArbitrageDetector:
    def __init__(self, bot_config: BotConfig) -> None:
        self._cfg = bot_config

    def detect(self, quote: Quote) -> list[ArbitrageOpportunity]:
        opportunities: list[ArbitrageOpportunity] = []
        opportunities.extend(self._detect_long_both(quote))
        opportunities.extend(self._detect_short_both(quote))
        return opportunities

    def _detect_long_both(self, quote: Quote) -> list[ArbitrageOpportunity]:
        if not self._is_valid_book(quote.yes_ask, quote.no_ask):
            return []
        if quote.yes_ask_size <= 0 or quote.no_ask_size <= 0:
            return []

        combined_cost = quote.yes_ask + quote.no_ask
        gross_edge = 1.0 - combined_cost
        fees = self._fees(combined_cost)
        net_edge = gross_edge - fees
        capital = combined_cost
        if capital <= 0:
            return []
        edge_bps = (net_edge / capital) * 10_000.0

        max_size = int(max(0.0, min(quote.yes_ask_size, quote.no_ask_size)))
        opp = ArbitrageOpportunity(
            quote=quote,
            direction=ArbDirection.LONG_BOTH,
            gross_edge_per_contract=gross_edge,
            net_edge_per_contract=net_edge,
            edge_bps=edge_bps,
            capital_per_contract=capital,
            max_contracts_liquidity=max_size,
        )
        return [opp]

    def _detect_short_both(self, quote: Quote) -> list[ArbitrageOpportunity]:
        if not self._is_valid_book(quote.yes_bid, quote.no_bid):
            return []
        if quote.yes_bid_size <= 0 or quote.no_bid_size <= 0:
            return []

        combined_credit = quote.yes_bid + quote.no_bid
        gross_edge = combined_credit - 1.0
        fees = self._fees(combined_credit)
        net_edge = gross_edge - fees
        capital = self._cfg.short_margin_per_contract
        if capital <= 0:
            return []
        edge_bps = (net_edge / capital) * 10_000.0

        max_size = int(max(0.0, min(quote.yes_bid_size, quote.no_bid_size)))
        opp = ArbitrageOpportunity(
            quote=quote,
            direction=ArbDirection.SHORT_BOTH,
            gross_edge_per_contract=gross_edge,
            net_edge_per_contract=net_edge,
            edge_bps=edge_bps,
            capital_per_contract=capital,
            max_contracts_liquidity=max_size,
        )
        return [opp]

    def _fees(self, combined_price: float) -> float:
        return combined_price * (self._cfg.taker_fee_bps / 10_000.0)

    @staticmethod
    def _is_valid_book(yes_price: float, no_price: float) -> bool:
        return 0.0 < yes_price <= 1.0 and 0.0 < no_price <= 1.0

