from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable

from arb_bot.config import BotConfig
from arb_bot.connectors.base import BaseVenueConnector
from arb_bot.detector import ArbitrageDetector
from arb_bot.execution.paper import PaperExecutor
from arb_bot.models import (
    ArbDirection,
    ArbitrageOpportunity,
    ContractLeg,
    ExecutedArbitrage,
    OrderFill,
    OrderRequest,
    OrderSide,
    Quote,
)
from arb_bot.performance import PerformanceTracker
from arb_bot.risk import RiskManager

LOGGER = logging.getLogger(__name__)


class ArbitrageEngine:
    def __init__(
        self,
        *,
        bot_cfg: BotConfig,
        connectors: Iterable[BaseVenueConnector],
        risk: RiskManager,
        performance: PerformanceTracker,
        paper_mode: bool,
        settle_immediately: bool,
    ) -> None:
        self._cfg = bot_cfg
        self._connector_map = {connector.name: connector for connector in connectors}
        self._detector = ArbitrageDetector(bot_cfg)
        self._risk = risk
        self._perf = performance
        self._paper_mode = paper_mode
        self._settle_immediately = settle_immediately
        self._paper = PaperExecutor(bot_cfg.paper_slippage_bps)

    async def run_live(self, run_seconds: float | None = None) -> None:
        if not self._connector_map:
            raise RuntimeError("No enabled venue connectors are configured")

        queue: asyncio.Queue[Quote] = asyncio.Queue(maxsize=5000)
        tasks = [asyncio.create_task(self._pump_quotes(connector, queue)) for connector in self._connector_map.values()]
        loop = asyncio.get_running_loop()
        start = loop.time()

        try:
            while True:
                if run_seconds is not None:
                    elapsed = loop.time() - start
                    remaining = run_seconds - elapsed
                    if remaining <= 0:
                        break
                    try:
                        quote = await asyncio.wait_for(queue.get(), timeout=min(1.0, remaining))
                    except TimeoutError:
                        continue
                else:
                    quote = await queue.get()
                await self.handle_quote(quote)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.gather(
                *(connector.close() for connector in self._connector_map.values()),
                return_exceptions=True,
            )

    async def handle_quote(self, quote: Quote) -> None:
        opportunities = self._detector.detect(quote)
        for opp in opportunities:
            self._perf.log_opportunity(opp)
            decision = self._risk.evaluate(opp)
            if not decision.approved:
                self._perf.log_rejection(opp, decision.reason)
                continue
            contracts = decision.contracts
            self._risk.reserve(opp, contracts)
            try:
                trade = await self._execute_opportunity(opp, contracts)
            except Exception as exc:  # noqa: BLE001
                self._risk.release_reservation(opp, contracts)
                LOGGER.warning(
                    "Execution failed venue=%s market=%s direction=%s: %s",
                    opp.quote.venue,
                    opp.quote.market_id,
                    opp.direction.value,
                    exc,
                )
                continue

            if trade.contracts < contracts:
                self._risk.release_reservation(opp, contracts - trade.contracts)
            self._risk.commit_trade(
                opp,
                trade.contracts,
                trade.realized_locked_in_profit,
                settle_immediately=self._settle_immediately,
            )
            self._perf.log_trade(trade)
            LOGGER.info(
                "Executed %s %s/%s contracts=%s expected=%.6f realized=%.6f slip=%.2fbps",
                opp.quote.market_id,
                opp.quote.venue,
                opp.direction.value,
                contracts,
                trade.expected_profit,
                trade.realized_locked_in_profit,
                trade.average_slippage_bps,
            )

    async def _pump_quotes(
        self,
        connector: BaseVenueConnector,
        queue: asyncio.Queue[Quote],
    ) -> None:
        try:
            async for quote in connector.stream_quotes(self._cfg.poll_interval_ms / 1000.0):
                await queue.put(quote)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("Quote pump failed for connector %s: %s", connector.name, exc)

    async def _execute_opportunity(self, opp: ArbitrageOpportunity, contracts: int) -> ExecutedArbitrage:
        yes_order, no_order = self._build_orders(opp, contracts)
        if self._paper_mode:
            yes_fill = self._paper.fill(yes_order)
            no_fill = self._paper.fill(no_order)
        else:
            connector = self._connector_map.get(opp.quote.venue)
            if connector is None:
                raise RuntimeError(f"No connector for venue {opp.quote.venue}")
            result = await asyncio.gather(
                connector.submit_order(yes_order),
                connector.submit_order(no_order),
                return_exceptions=True,
            )
            if isinstance(result[0], Exception) or isinstance(result[1], Exception):
                errors = [str(item) for item in result if isinstance(item, Exception)]
                raise RuntimeError("; ".join(errors))
            yes_fill = result[0]
            no_fill = result[1]
            assert isinstance(yes_fill, OrderFill)
            assert isinstance(no_fill, OrderFill)

        paired_contracts = min(yes_fill.filled_contracts, no_fill.filled_contracts)
        if paired_contracts <= 0:
            raise RuntimeError("No matched contracts filled across both legs")

        expected_profit = opp.net_edge_per_contract * paired_contracts
        realized_per_contract = self._locked_profit_per_contract(
            direction=opp.direction,
            yes_price=yes_fill.avg_fill_price,
            no_price=no_fill.avg_fill_price,
        )
        realized_locked_in_profit = realized_per_contract * paired_contracts
        avg_slip = (_leg_slippage_bps(yes_fill) + _leg_slippage_bps(no_fill)) / 2.0

        return ExecutedArbitrage(
            opportunity=opp,
            contracts=paired_contracts,
            yes_fill=yes_fill,
            no_fill=no_fill,
            expected_profit=expected_profit,
            realized_locked_in_profit=realized_locked_in_profit,
            average_slippage_bps=avg_slip,
        )

    def _locked_profit_per_contract(self, *, direction: ArbDirection, yes_price: float, no_price: float) -> float:
        fee = (yes_price + no_price) * (self._cfg.taker_fee_bps / 10_000.0)
        if direction == ArbDirection.LONG_BOTH:
            return 1.0 - yes_price - no_price - fee
        return yes_price + no_price - 1.0 - fee

    @staticmethod
    def _build_orders(opp: ArbitrageOpportunity, contracts: int) -> tuple[OrderRequest, OrderRequest]:
        if opp.direction == ArbDirection.LONG_BOTH:
            yes_side = OrderSide.BUY
            no_side = OrderSide.BUY
            yes_price = opp.quote.yes_ask
            no_price = opp.quote.no_ask
        else:
            yes_side = OrderSide.SELL
            no_side = OrderSide.SELL
            yes_price = opp.quote.yes_bid
            no_price = opp.quote.no_bid

        yes_order = OrderRequest(
            venue=opp.quote.venue,
            market_id=opp.quote.market_id,
            leg=ContractLeg.YES,
            side=yes_side,
            contracts=contracts,
            limit_price=yes_price,
            quote_ts=opp.quote.ts,
        )
        no_order = OrderRequest(
            venue=opp.quote.venue,
            market_id=opp.quote.market_id,
            leg=ContractLeg.NO,
            side=no_side,
            contracts=contracts,
            limit_price=no_price,
            quote_ts=opp.quote.ts,
        )
        return yes_order, no_order


def _leg_slippage_bps(fill: OrderFill) -> float:
    if fill.requested_price <= 0:
        return 0.0
    if fill.side == OrderSide.BUY:
        return ((fill.avg_fill_price - fill.requested_price) / fill.requested_price) * 10_000.0
    return ((fill.requested_price - fill.avg_fill_price) / fill.requested_price) * 10_000.0
