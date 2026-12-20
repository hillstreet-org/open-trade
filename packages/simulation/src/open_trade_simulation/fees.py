"""Fee and slippage simulation.

Both models are explicit and configurable because they are the difference
between a backtest that flatters you and one that tells the truth. Defaults are
chosen to be *pessimistic* for a retail-size paper account on Binance spot.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .money import D, ZERO, q2
from .models import Side


@dataclass(slots=True)
class CostBreakdown:
    """Every cost component of one simulated fill, itemised."""

    reference_price: Decimal
    fill_price: Decimal
    slippage_per_unit: Decimal
    slippage_total: Decimal
    fee: Decimal
    notional: Decimal

    @property
    def total_cost(self) -> Decimal:
        return q2(self.fee + self.slippage_total)

    def to_dict(self) -> dict[str, str]:
        return {
            "reference_price": str(self.reference_price),
            "fill_price": str(self.fill_price),
            "slippage_per_unit": str(self.slippage_per_unit),
            "slippage_total": str(self.slippage_total),
            "fee": str(self.fee),
            "notional": str(self.notional),
            "total_cost": str(self.total_cost),
        }


@dataclass(slots=True)
class FeeModel:
    """Taker/maker fee in basis points.

    Binance spot standard taker is 10 bps (0.10%). We default to 10 bps for
    market orders and 10 bps for limit orders that cross, 0 bps for a resting
    limit fill (maker). A minimum fee floor models the exchange's minimum
    notional economics.
    """

    taker_bps: Decimal = D("10")
    maker_bps: Decimal = D("0")
    minimum_fee: Decimal = D("0")

    def fee_for(self, notional: Decimal, *, maker: bool = False) -> Decimal:
        bps = self.maker_bps if maker else self.taker_bps
        fee = q2(notional * bps / Decimal("10000"))
        return max(fee, self.minimum_fee)


@dataclass(slots=True)
class SlippageModel:
    """Slippage as a function of order size relative to top-of-book depth.

    Two components:
      * ``base_bps`` - a fixed spread-crossing cost, always paid.
      * ``impact_coefficient`` - linear market impact scaled by the ratio of
        order notional to available top-of-book notional. A 1x-depth order pays
        ``impact_coefficient`` bps on top of the base.

    Slippage always moves the price *against* the trader.
    """

    base_bps: Decimal = D("2")
    impact_coefficient: Decimal = D("15")
    max_bps: Decimal = D("150")

    def slippage_bps(self, notional: Decimal, depth_notional: Decimal | None) -> Decimal:
        bps = self.base_bps
        if depth_notional and depth_notional > ZERO:
            ratio = notional / depth_notional
            bps += self.impact_coefficient * ratio
        return min(bps, self.max_bps)

    def apply(
        self,
        reference_price: Decimal,
        side: Side,
        quantity: Decimal,
        depth_notional: Decimal | None = None,
    ) -> tuple[Decimal, Decimal, Decimal]:
        """Return (fill_price, slippage_per_unit, slippage_total)."""
        notional = reference_price * quantity
        bps = self.slippage_bps(notional, depth_notional)
        per_unit = reference_price * bps / Decimal("10000")
        if side is Side.BUY:
            fill_price = reference_price + per_unit
        else:
            fill_price = reference_price - per_unit
        fill_price = max(fill_price, Decimal("0.00000001"))
        total = q2(abs(fill_price - reference_price) * quantity)
        return fill_price, per_unit, total
