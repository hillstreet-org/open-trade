"""Portfolio: cash, positions, mark-to-market.

Position accounting uses weighted-average cost. Selling reduces quantity and
books realized P&L against the average cost, so the ledger and the position
book always reconcile.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Mapping

from .models import PortfolioSnapshot, Position, utcnow
from .money import ZERO, q2, q8


class Portfolio:
    """Virtual portfolio state. All values are simulated."""

    def __init__(
        self,
        cash: Decimal = ZERO,
        positions: Mapping[str, Position] | None = None,
        *,
        initial_capital: Decimal | None = None,
        realized_pnl: Decimal = ZERO,
        fees_paid: Decimal = ZERO,
    ) -> None:
        self.cash = q2(cash)
        self.positions: dict[str, Position] = dict(positions or {})
        self.initial_capital = q2(initial_capital if initial_capital is not None else cash)
        self.realized_pnl = q2(realized_pnl)
        self.fees_paid = q2(fees_paid)

    # -- position helpers --------------------------------------------------

    def position(self, symbol: str) -> Position:
        symbol = symbol.upper()
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol=symbol)
        return self.positions[symbol]

    def open_positions(self) -> list[Position]:
        return [p for p in self.positions.values() if p.is_open]

    # -- mutations ---------------------------------------------------------

    def apply_buy(
        self,
        symbol: str,
        quantity: Decimal,
        price: Decimal,
        fee: Decimal,
        *,
        at: datetime | None = None,
    ) -> Decimal:
        """Apply a buy fill. Returns the cash delta (negative)."""
        symbol = symbol.upper()
        pos = self.position(symbol)
        cost = q2(quantity * price)
        total = q2(cost + fee)
        if total > self.cash:
            raise ValueError(f"insufficient cash: need {total}, have {self.cash}")

        new_qty = q8(pos.quantity + quantity)
<<<<<<< HEAD
        # The commission is part of what the units cost, so it belongs in the
        # cost basis. Without it, apply_sell's (price - average_cost) * qty
        # omits the buy fee and realized_pnl overstates the true profit by
        # exactly that fee, while unrealized_pnl is overstated by the same
        # amount for as long as the position is open.
        if pos.quantity > ZERO:
            pos.average_cost = q2(
                (pos.average_cost * pos.quantity + price * quantity + fee) / new_qty
            )
        else:
            pos.average_cost = q2((cost + fee) / quantity)
=======
        if pos.quantity > ZERO:
            pos.average_cost = q2(
                (pos.average_cost * pos.quantity + price * quantity) / new_qty
            )
        else:
            pos.average_cost = q2(price)
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
            pos.opened_at = at or utcnow()
        pos.quantity = new_qty
        pos.fees_paid = q2(pos.fees_paid + fee)
        pos.last_mark = price

        self.cash = q2(self.cash - total)
        self.fees_paid = q2(self.fees_paid + fee)
        return -total

    def apply_sell(
        self,
        symbol: str,
        quantity: Decimal,
        price: Decimal,
        fee: Decimal,
        *,
        at: datetime | None = None,
    ) -> tuple[Decimal, Decimal]:
        """Apply a sell fill. Returns (cash_delta, realized_pnl_delta)."""
        symbol = symbol.upper()
        pos = self.position(symbol)
        if quantity > pos.quantity:
            raise ValueError(f"insufficient position: sell {quantity}, hold {pos.quantity}")

        proceeds = q2(quantity * price)
        net = q2(proceeds - fee)
        pnl = q2((price - pos.average_cost) * quantity - fee)

        pos.quantity = q8(pos.quantity - quantity)
        pos.realized_pnl = q2(pos.realized_pnl + pnl)
        pos.fees_paid = q2(pos.fees_paid + fee)
        pos.last_mark = price
        if pos.quantity == ZERO:
            pos.average_cost = ZERO
            pos.opened_at = None

        self.cash = q2(self.cash + net)
        self.realized_pnl = q2(self.realized_pnl + pnl)
        self.fees_paid = q2(self.fees_paid + fee)
        return net, pnl

    def mark(self, prices: Mapping[str, Decimal]) -> None:
        for symbol, price in prices.items():
            pos = self.positions.get(symbol.upper())
            if pos is not None:
                pos.last_mark = price

    # -- valuation ---------------------------------------------------------

    def positions_value(self, prices: Mapping[str, Decimal] | None = None) -> Decimal:
        total = ZERO
        for pos in self.positions.values():
            if not pos.is_open:
                continue
            price = (prices or {}).get(pos.symbol, pos.last_mark)
            total += pos.quantity * price
        return q2(total)

    def unrealized_pnl(self, prices: Mapping[str, Decimal] | None = None) -> Decimal:
        total = ZERO
        for pos in self.positions.values():
            if not pos.is_open:
                continue
            price = (prices or {}).get(pos.symbol, pos.last_mark)
            total += (price - pos.average_cost) * pos.quantity
        return q2(total)

    def snapshot(self, prices: Mapping[str, Decimal] | None = None) -> PortfolioSnapshot:
        pv = self.positions_value(prices)
        return PortfolioSnapshot(
            cash=self.cash,
            positions_value=pv,
            equity=q2(self.cash + pv),
            realized_pnl=self.realized_pnl,
            unrealized_pnl=self.unrealized_pnl(prices),
            fees_paid=self.fees_paid,
            initial_capital=self.initial_capital,
        )

    # -- serialization -----------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "cash": str(self.cash),
            "initial_capital": str(self.initial_capital),
            "realized_pnl": str(self.realized_pnl),
            "fees_paid": str(self.fees_paid),
            "positions": {s: p.to_dict() for s, p in self.positions.items()},
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Portfolio":
        return cls(
            cash=Decimal(raw["cash"]),
            positions={s: Position.from_dict(p) for s, p in raw.get("positions", {}).items()},
            initial_capital=Decimal(raw["initial_capital"]),
            realized_pnl=Decimal(raw["realized_pnl"]),
            fees_paid=Decimal(raw["fees_paid"]),
        )
