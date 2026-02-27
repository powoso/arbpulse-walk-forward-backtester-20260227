from __future__ import annotations

import random

from arb_bot.connectors.base import normalize_price
from arb_bot.models import OrderFill, OrderRequest, OrderSide


class PaperExecutor:
    def __init__(self, max_slippage_bps: float, *, seed: int | None = None) -> None:
        self._max_slippage_bps = max(0.0, max_slippage_bps)
        self._rng = random.Random(seed)

    def fill(self, order: OrderRequest) -> OrderFill:
        slip_bps = self._rng.uniform(0.0, self._max_slippage_bps)
        multiplier = 1.0 + (slip_bps / 10_000.0)
        if order.side == OrderSide.SELL:
            multiplier = 1.0 - (slip_bps / 10_000.0)

        fill_price = normalize_price(order.limit_price * multiplier)
        return OrderFill(
            venue=order.venue,
            market_id=order.market_id,
            leg=order.leg,
            side=order.side,
            requested_contracts=order.contracts,
            filled_contracts=order.contracts,
            requested_price=order.limit_price,
            avg_fill_price=fill_price,
            status="filled",
            venue_order_id="paper",
        )

