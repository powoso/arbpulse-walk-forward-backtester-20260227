from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from arb_bot.config import BotConfig
from arb_bot.models import ArbitrageOpportunity


@dataclass(slots=True)
class RiskDecision:
    approved: bool
    reason: str
    contracts: int


class RiskManager:
    def __init__(self, cfg: BotConfig) -> None:
        self._cfg = cfg
        self.open_exposure = 0.0
        self.reserved_exposure = 0.0
        self.open_positions = 0
        self.locked_in_pnl = 0.0
        self.realized_pnl = 0.0
        self._last_trade_at: dict[str, datetime] = {}

    def evaluate(self, opp: ArbitrageOpportunity) -> RiskDecision:
        if opp.edge_bps < self._cfg.min_net_edge_bps:
            return RiskDecision(False, "edge below threshold", 0)
        if opp.max_contracts_liquidity < self._cfg.min_liquidity_contracts:
            return RiskDecision(False, "liquidity below threshold", 0)
        if self.open_positions >= self._cfg.max_open_positions:
            return RiskDecision(False, "max open positions reached", 0)
        if -self.realized_pnl >= self._cfg.max_daily_loss:
            return RiskDecision(False, "daily loss limit reached", 0)
        if opp.capital_per_contract <= 0:
            return RiskDecision(False, "invalid capital per contract", 0)

        contracts = self._max_contracts_for(opp)
        if contracts <= 0:
            return RiskDecision(False, "no contract capacity remaining", 0)

        last_trade = self._last_trade_at.get(self._market_key(opp))
        if last_trade is not None:
            elapsed_ms = (opp.quote.ts - last_trade).total_seconds() * 1000.0
            if elapsed_ms < self._cfg.min_trade_interval_ms:
                return RiskDecision(False, "trade interval throttle", 0)

        return RiskDecision(True, "approved", contracts)

    def reserve(self, opp: ArbitrageOpportunity, contracts: int) -> None:
        self.reserved_exposure += opp.capital_per_contract * contracts

    def release_reservation(self, opp: ArbitrageOpportunity, contracts: int) -> None:
        self.reserved_exposure -= opp.capital_per_contract * contracts
        self.reserved_exposure = max(0.0, self.reserved_exposure)

    def commit_trade(
        self,
        opp: ArbitrageOpportunity,
        contracts: int,
        locked_in_profit: float,
        *,
        settle_immediately: bool,
    ) -> None:
        required_capital = opp.capital_per_contract * contracts
        self.release_reservation(opp, contracts)
        self.open_exposure += required_capital
        self.open_positions += 1
        self.locked_in_pnl += locked_in_profit
        self._last_trade_at[self._market_key(opp)] = opp.quote.ts

        if settle_immediately:
            self.open_exposure -= required_capital
            self.open_exposure = max(0.0, self.open_exposure)
            self.open_positions = max(0, self.open_positions - 1)
            self.realized_pnl += locked_in_profit

    def record_realized_pnl(self, pnl_delta: float) -> None:
        self.realized_pnl += pnl_delta

    def available_cash(self) -> float:
        return self._cfg.starting_cash + self.realized_pnl - self.open_exposure - self.reserved_exposure

    def _max_contracts_for(self, opp: ArbitrageOpportunity) -> int:
        by_liquidity = opp.max_contracts_liquidity
        by_position = self._cfg.max_position_contracts
        by_trade_cap = int(self._cfg.max_capital_per_trade / opp.capital_per_contract)
        remaining_exposure = max(
            0.0, self._cfg.max_total_exposure - self.open_exposure - self.reserved_exposure
        )
        by_total_exposure = int(remaining_exposure / opp.capital_per_contract)
        by_cash = int(max(0.0, self.available_cash()) / opp.capital_per_contract)

        return max(0, min(by_liquidity, by_position, by_trade_cap, by_total_exposure, by_cash))

    @staticmethod
    def _market_key(opp: ArbitrageOpportunity) -> str:
        return f"{opp.quote.venue}:{opp.quote.market_id}:{opp.direction.value}"

