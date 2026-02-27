from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from arb_bot.config import BotConfig
from arb_bot.connectors.base import normalize_price, normalize_size
from arb_bot.engine import ArbitrageEngine
from arb_bot.models import Quote
from arb_bot.performance import PerformanceTracker
from arb_bot.risk import RiskManager


class CSVHistoricalFeed:
    """
    Expected headers:
    timestamp,venue,market_id,yes_bid,yes_ask,no_bid,no_ask,yes_bid_size,yes_ask_size,no_bid_size,no_ask_size
    """

    def __init__(self, csv_path: str | Path) -> None:
        self._path = Path(csv_path)

    def quotes(self) -> list[Quote]:
        output: list[Quote] = []
        with self._path.open("r", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                output.append(_row_to_quote(row))
        output.sort(key=lambda quote: quote.ts)
        return output


class Backtester:
    def __init__(self, *, bot_cfg: BotConfig, history_csv: str | Path, log_dir: str) -> None:
        self.risk = RiskManager(bot_cfg)
        self.performance = PerformanceTracker(log_dir=log_dir)
        self.feed = CSVHistoricalFeed(history_csv)
        self.engine = ArbitrageEngine(
            bot_cfg=bot_cfg,
            connectors=[],
            risk=self.risk,
            performance=self.performance,
            paper_mode=True,
            settle_immediately=True,
        )

    async def run(self) -> dict[str, Any]:
        for quote in self.feed.quotes():
            await self.engine.handle_quote(quote)
        summary = self.performance.summary()
        summary["realized_pnl"] = round(self.risk.realized_pnl, 6)
        summary["locked_in_pnl"] = round(self.risk.locked_in_pnl, 6)
        return summary


def _row_to_quote(row: dict[str, str]) -> Quote:
    ts = _parse_timestamp(row.get("timestamp"))
    return Quote(
        venue=row.get("venue", "unknown"),
        market_id=row.get("market_id", ""),
        yes_bid=normalize_price(row.get("yes_bid")),
        yes_ask=normalize_price(row.get("yes_ask")),
        no_bid=normalize_price(row.get("no_bid")),
        no_ask=normalize_price(row.get("no_ask")),
        yes_bid_size=normalize_size(row.get("yes_bid_size")),
        yes_ask_size=normalize_size(row.get("yes_ask_size")),
        no_bid_size=normalize_size(row.get("no_bid_size")),
        no_ask_size=normalize_size(row.get("no_ask_size")),
        ts=ts,
    )


def _parse_timestamp(value: str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except ValueError:
            return datetime.now(timezone.utc)

