from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from arb_bot.models import ArbitrageOpportunity, ExecutedArbitrage


class PerformanceTracker:
    def __init__(self, log_dir: str) -> None:
        self._log_path = Path(log_dir)
        self._log_path.mkdir(parents=True, exist_ok=True)
        self._opportunity_file = self._log_path / "opportunities.jsonl"
        self._trades_file = self._log_path / "trades.jsonl"
        self._rejections_file = self._log_path / "risk_rejections.jsonl"

        self.opportunities_seen = 0
        self.trades_executed = 0
        self.contracts_executed = 0
        self.locked_in_profit = 0.0
        self.total_slippage_bps = 0.0

    def log_opportunity(self, opp: ArbitrageOpportunity) -> None:
        self.opportunities_seen += 1
        payload = {
            "venue": opp.quote.venue,
            "market_id": opp.quote.market_id,
            "direction": opp.direction.value,
            "edge_bps": opp.edge_bps,
            "net_edge_per_contract": opp.net_edge_per_contract,
            "capital_per_contract": opp.capital_per_contract,
            "max_contracts_liquidity": opp.max_contracts_liquidity,
            "timestamp": opp.quote.ts.isoformat(),
        }
        self._write_jsonl(self._opportunity_file, payload)

    def log_rejection(self, opp: ArbitrageOpportunity, reason: str) -> None:
        payload = {
            "venue": opp.quote.venue,
            "market_id": opp.quote.market_id,
            "direction": opp.direction.value,
            "reason": reason,
            "edge_bps": opp.edge_bps,
            "timestamp": opp.quote.ts.isoformat(),
        }
        self._write_jsonl(self._rejections_file, payload)

    def log_trade(self, trade: ExecutedArbitrage) -> None:
        self.trades_executed += 1
        self.contracts_executed += trade.contracts
        self.locked_in_profit += trade.realized_locked_in_profit
        self.total_slippage_bps += trade.average_slippage_bps
        payload = {
            "venue": trade.opportunity.quote.venue,
            "market_id": trade.opportunity.quote.market_id,
            "direction": trade.opportunity.direction.value,
            "contracts": trade.contracts,
            "expected_profit": trade.expected_profit,
            "locked_in_profit": trade.realized_locked_in_profit,
            "average_slippage_bps": trade.average_slippage_bps,
            "yes_fill": _serialize_fill(asdict(trade.yes_fill)),
            "no_fill": _serialize_fill(asdict(trade.no_fill)),
            "timestamp": trade.ts.isoformat(),
        }
        self._write_jsonl(self._trades_file, payload)

    def summary(self) -> dict[str, Any]:
        avg_slippage = (
            self.total_slippage_bps / self.trades_executed if self.trades_executed > 0 else 0.0
        )
        return {
            "opportunities_seen": self.opportunities_seen,
            "trades_executed": self.trades_executed,
            "contracts_executed": self.contracts_executed,
            "locked_in_profit": round(self.locked_in_profit, 6),
            "average_slippage_bps": round(avg_slippage, 4),
        }

    @staticmethod
    def _write_jsonl(path: Path, payload: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, default=str))
            handle.write("\n")


def _serialize_fill(fill: dict[str, Any]) -> dict[str, Any]:
    leg = fill.get("leg")
    side = fill.get("side")
    fill["leg"] = getattr(leg, "value", str(leg))
    fill["side"] = getattr(side, "value", str(side))
    fill["ts"] = str(fill.get("ts"))
    return fill
