"""Simulation domain models.

All dataclasses are plain and serializable so a snapshot can be written to disk
and replayed exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any

from .money import D, ZERO, q2, q8


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"


class OrderStatus(str, Enum):
    PENDING = "pending"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class LedgerEntryType(str, Enum):
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    TRADE_BUY = "trade_buy"
    TRADE_SELL = "trade_sell"
    FEE = "fee"
    REALIZED_PNL = "realized_pnl"
    MARK = "mark"


@dataclass(slots=True)
class Order:
    """A virtual order. ``client_order_id`` makes submission idempotent."""

    id: str
    client_order_id: str
    symbol: str
    side: Side
    order_type: OrderType
    quantity: Decimal
    limit_price: Decimal | None = None
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: Decimal = ZERO
    average_fill_price: Decimal = ZERO
    fee_paid: Decimal = ZERO
    slippage_paid: Decimal = ZERO
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    reject_reason: str | None = None
    strategy_id: str | None = None
    simulated: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "client_order_id": self.client_order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "order_type": self.order_type.value,
            "quantity": str(self.quantity),
            "limit_price": str(self.limit_price) if self.limit_price is not None else None,
            "status": self.status.value,
            "filled_quantity": str(self.filled_quantity),
            "average_fill_price": str(self.average_fill_price),
            "fee_paid": str(self.fee_paid),
            "slippage_paid": str(self.slippage_paid),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "reject_reason": self.reject_reason,
            "strategy_id": self.strategy_id,
            "simulated": True,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Order":
        return cls(
            id=raw["id"],
            client_order_id=raw["client_order_id"],
            symbol=raw["symbol"],
            side=Side(raw["side"]),
            order_type=OrderType(raw["order_type"]),
            quantity=D(raw["quantity"]),
            limit_price=D(raw["limit_price"]) if raw.get("limit_price") else None,
            status=OrderStatus(raw["status"]),
            filled_quantity=D(raw["filled_quantity"]),
            average_fill_price=D(raw["average_fill_price"]),
            fee_paid=D(raw["fee_paid"]),
            slippage_paid=D(raw["slippage_paid"]),
            created_at=datetime.fromisoformat(raw["created_at"]),
            updated_at=datetime.fromisoformat(raw["updated_at"]),
            reject_reason=raw.get("reject_reason"),
            strategy_id=raw.get("strategy_id"),
        )


@dataclass(slots=True)
class Fill:
    order_id: str
    symbol: str
    side: Side
    quantity: Decimal
    price: Decimal
    fee: Decimal
    slippage: Decimal
    filled_at: datetime = field(default_factory=utcnow)
    simulated: bool = True

    @property
    def notional(self) -> Decimal:
        return q2(self.quantity * self.price)

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "quantity": str(self.quantity),
            "price": str(self.price),
            "fee": str(self.fee),
            "slippage": str(self.slippage),
            "notional": str(self.notional),
            "filled_at": self.filled_at.isoformat(),
            "simulated": True,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Fill":
        return cls(
            order_id=raw["order_id"],
            symbol=raw["symbol"],
            side=Side(raw["side"]),
            quantity=D(raw["quantity"]),
            price=D(raw["price"]),
            fee=D(raw["fee"]),
            slippage=D(raw["slippage"]),
            filled_at=datetime.fromisoformat(raw["filled_at"]),
        )


@dataclass(slots=True)
class Position:
    symbol: str
    quantity: Decimal = ZERO
    average_cost: Decimal = ZERO
    realized_pnl: Decimal = ZERO
    fees_paid: Decimal = ZERO
    opened_at: datetime | None = None
    last_mark: Decimal = ZERO

    @property
    def is_open(self) -> bool:
        return self.quantity > ZERO

    def market_value(self, price: Decimal) -> Decimal:
        return q2(self.quantity * price)

    def unrealized_pnl(self, price: Decimal) -> Decimal:
        if self.quantity <= ZERO:
            return ZERO
        return q2((price - self.average_cost) * self.quantity)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "quantity": str(self.quantity),
            "average_cost": str(self.average_cost),
            "realized_pnl": str(self.realized_pnl),
            "fees_paid": str(self.fees_paid),
            "opened_at": self.opened_at.isoformat() if self.opened_at else None,
            "last_mark": str(self.last_mark),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Position":
        return cls(
            symbol=raw["symbol"],
            quantity=D(raw["quantity"]),
            average_cost=D(raw["average_cost"]),
            realized_pnl=D(raw["realized_pnl"]),
            fees_paid=D(raw["fees_paid"]),
            opened_at=datetime.fromisoformat(raw["opened_at"]) if raw.get("opened_at") else None,
            last_mark=D(raw.get("last_mark", "0")),
        )


@dataclass(slots=True)
class LedgerEntry:
    """Append-only ledger line. ``balance_after`` is the cash balance."""

    seq: int
    entry_type: LedgerEntryType
    amount: Decimal
    balance_after: Decimal
    symbol: str | None = None
    quantity: Decimal | None = None
    reference: str | None = None
    memo: str = ""
    created_at: datetime = field(default_factory=utcnow)
    simulated: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "entry_type": self.entry_type.value,
            "amount": str(self.amount),
            "balance_after": str(self.balance_after),
            "symbol": self.symbol,
            "quantity": str(self.quantity) if self.quantity is not None else None,
            "reference": self.reference,
            "memo": self.memo,
            "created_at": self.created_at.isoformat(),
            "simulated": True,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "LedgerEntry":
        return cls(
            seq=int(raw["seq"]),
            entry_type=LedgerEntryType(raw["entry_type"]),
            amount=D(raw["amount"]),
            balance_after=D(raw["balance_after"]),
            symbol=raw.get("symbol"),
            quantity=D(raw["quantity"]) if raw.get("quantity") is not None else None,
            reference=raw.get("reference"),
            memo=raw.get("memo", ""),
            created_at=datetime.fromisoformat(raw["created_at"]),
        )


@dataclass(slots=True)
class PortfolioSnapshot:
    """Point-in-time valuation of the virtual portfolio."""

    cash: Decimal
    positions_value: Decimal
    equity: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    fees_paid: Decimal
    initial_capital: Decimal
    as_of: datetime = field(default_factory=utcnow)
    simulated: bool = True

    @property
    def total_return_pct(self) -> Decimal:
        if self.initial_capital == ZERO:
            return ZERO
        return q2((self.equity - self.initial_capital) / self.initial_capital * Decimal("100"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "cash": str(self.cash),
            "positions_value": str(self.positions_value),
            "equity": str(self.equity),
            "realized_pnl": str(self.realized_pnl),
            "unrealized_pnl": str(self.unrealized_pnl),
            "fees_paid": str(self.fees_paid),
            "initial_capital": str(self.initial_capital),
            "total_return_pct": str(self.total_return_pct),
            "as_of": self.as_of.isoformat(),
            "simulated": True,
        }


@dataclass(slots=True)
class EquityPoint:
    timestamp: datetime
    equity: Decimal
    cash: Decimal
    positions_value: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "equity": str(self.equity),
            "cash": str(self.cash),
            "positions_value": str(self.positions_value),
        }


@dataclass(slots=True)
class TradeRecord:
    """A closed round-trip, used for the journal and win-rate stats."""

    id: str
    symbol: str
    side: Side
    quantity: Decimal
    entry_price: Decimal
    exit_price: Decimal
    realized_pnl: Decimal
    fees: Decimal
    opened_at: datetime
    closed_at: datetime
    strategy_id: str | None = None
    notes: str = ""
    simulated: bool = True

    @property
    def return_pct(self) -> Decimal:
        cost = self.entry_price * self.quantity
        if cost == ZERO:
            return ZERO
        return q2(self.realized_pnl / cost * Decimal("100"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "symbol": self.symbol,
            "side": self.side.value,
            "quantity": str(self.quantity),
            "entry_price": str(self.entry_price),
            "exit_price": str(self.exit_price),
            "realized_pnl": str(self.realized_pnl),
            "fees": str(self.fees),
            "return_pct": str(self.return_pct),
            "opened_at": self.opened_at.isoformat(),
            "closed_at": self.closed_at.isoformat(),
            "strategy_id": self.strategy_id,
            "notes": self.notes,
            "simulated": True,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TradeRecord":
        return cls(
            id=raw["id"],
            symbol=raw["symbol"],
            side=Side(raw["side"]),
            quantity=D(raw["quantity"]),
            entry_price=D(raw["entry_price"]),
            exit_price=D(raw["exit_price"]),
            realized_pnl=D(raw["realized_pnl"]),
            fees=D(raw["fees"]),
            opened_at=datetime.fromisoformat(raw["opened_at"]),
            closed_at=datetime.fromisoformat(raw["closed_at"]),
            strategy_id=raw.get("strategy_id"),
            notes=raw.get("notes", ""),
        )
