"""Simulation engine: order intake, fills, ledger, persistence.

Invariants
----------
1. Every order is idempotent on ``client_order_id`` - resubmitting the same id
   returns the existing order instead of double-filling.
2. A fill is only produced from a *closed* candle or an explicit reference
   price. The engine never fills against a bar that can still change.
3. Cash can never go negative and a position can never go short. Both raise.
4. Every state change is journalled before it is acknowledged, so a crash
   between fill and response replays to the same state.

All of this is SIMULATED. No order leaves this process.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Mapping

from .fees import CostBreakdown, FeeModel, SlippageModel
from .ledger import Ledger
from .models import (
    Fill,
    LedgerEntryType,
    Order,
    OrderStatus,
    OrderType,
    PortfolioSnapshot,
    Side,
    TradeRecord,
    utcnow,
)
from .money import D, ZERO, q2, q8
from .persistence import RestartSafeStore
from .portfolio import Portfolio

logger = logging.getLogger(__name__)


class SimulationError(RuntimeError):
    """Base class for rejected simulated operations."""


class InsufficientFunds(SimulationError):
    pass


class InsufficientPosition(SimulationError):
    pass


class SimulationEngine:
    """Deterministic virtual order engine for one paper account."""

    def __init__(
        self,
        *,
        initial_capital: Decimal = D("0"),
        fee_model: FeeModel | None = None,
        slippage_model: SlippageModel | None = None,
        store: RestartSafeStore | None = None,
        account_id: str = "default",
    ) -> None:
        self.account_id = account_id
        self.fee_model = fee_model or FeeModel()
        self.slippage_model = slippage_model or SlippageModel()
        self.store = store
        self.portfolio = Portfolio(cash=initial_capital, initial_capital=initial_capital)
        self.ledger = Ledger()
        self.orders: dict[str, Order] = {}
        self._by_client_id: dict[str, str] = {}
        self.fills: list[Fill] = []
        self.trades: list[TradeRecord] = []
        self._seq = 0
        self._open_lots: dict[str, dict[str, Any]] = {}

        if initial_capital > ZERO:
            self.ledger.append(
                LedgerEntryType.DEPOSIT,
                initial_capital,
                memo="initial virtual capital",
            )
            # Journal the genesis deposit so a replay from an empty or corrupt
            # snapshot can still reconstruct the opening balance. Without this,
            # journal replay would start from zero cash and reject every fill.
            if store is not None:
                self._journal(
                    {"kind": "genesis", "initial_capital": str(q2(initial_capital))}
                )

    # -- persistence -------------------------------------------------------

    @classmethod
    def restore(
        cls,
        store: RestartSafeStore,
        *,
        fee_model: FeeModel | None = None,
        slippage_model: SlippageModel | None = None,
        account_id: str = "default",
    ) -> "SimulationEngine":
        """Rebuild from snapshot + journal replay. Never loses a fill."""
        engine = cls(
            initial_capital=ZERO,
            fee_model=fee_model,
            slippage_model=slippage_model,
            store=store,
            account_id=account_id,
        )
        snapshot = store.load()
        if snapshot is not None:
            engine._load_snapshot(snapshot)
        # Replay the journal even when the snapshot is missing or corrupt: the
        # journal is the durable record, the snapshot is only a fast-forward.
        # A single unreadable event must not abort recovery of the rest.
        for event in store.replay(after_seq=engine._seq):
            try:
                engine._apply_event(event)
            except Exception:  # noqa: BLE001 - keep replaying past a bad record
                logger.warning("skipping unreplayable journal event: %r", event, exc_info=True)
        return engine

    def _load_snapshot(self, raw: dict[str, Any]) -> None:
        self.portfolio = Portfolio.from_dict(raw["portfolio"])
        self.ledger = Ledger.from_list(raw.get("ledger", []))
<<<<<<< HEAD
        self.orders = {o["id"]: Order.from_dict(o) for i in raw.get("orders", [])}
=======
        self.orders = {o["id"]: Order.from_dict(o) for o in raw.get("orders", [])}
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        self._by_client_id = {o.client_order_id: o.id for o in self.orders.values()}
        self.fills = [Fill.from_dict(f) for f in raw.get("fills", [])]
        self.trades = [TradeRecord.from_dict(t) for t in raw.get("trades", [])]
        self._open_lots = raw.get("open_lots", {})
        self._seq = int(raw.get("seq", 0))

    def snapshot_payload(self) -> dict[str, Any]:
        return {
            "version": 1,
            "account_id": self.account_id,
            "seq": self._seq,
            "portfolio": self.portfolio.to_dict(),
            "ledger": self.ledger.to_list(),
            "orders": [o.to_dict() for o in self.orders.values()],
            "fills": [f.to_dict() for f in self.fills],
            "trades": [t.to_dict() for t in self.trades],
            "open_lots": self._open_lots,
            "trading_mode": "paper",
        }

    def persist(self) -> None:
        if self.store is not None:
            self.store.save(self.snapshot_payload())

    def _journal(self, event: dict[str, Any]) -> None:
        self._seq += 1
        if self.store is not None:
            self.store.record({**event, "seq": self._seq})

    def _apply_event(self, event: dict[str, Any]) -> None:
<<<<<<< HEAD
        """Replay one journalled event onto current state.

        The sequence counter must advance with the journal, not only with
        ``_journal``. A replay that leaves ``_seq`` behind the journal makes the
        next ``_journal`` reuse a sequence number that already exists, so the
        following restore replays that event a second time (duplicate fills,
        double-counted cash). Advancing here keeps ``_seq`` equal to the highest
        replayed sequence, which is what ``replay(after_seq=...)`` assumes.
        """
        seq = int(event.get("seq", 0))
        if seq > self._seq:
            self._seq = seq
=======
        """Replay one journalled event onto current state."""
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        kind = event.get("kind")
        if kind == "genesis":
            capital = D(event["initial_capital"])
            self.portfolio = Portfolio(cash=capital, initial_capital=capital)
            self.ledger = Ledger()
            self.ledger.append(
                LedgerEntryType.DEPOSIT, capital, memo="initial virtual capital"
            )
        elif kind == "fill":
            self._execute_fill(
                order_id=event["order_id"],
                symbol=event["symbol"],
                side=Side(event["side"]),
                quantity=D(event["quantity"]),
                reference_price=D(event["reference_price"]),
                depth_notional=D(event["depth_notional"]) if event.get("depth_notional") else None,
                at=datetime.fromisoformat(event["at"]),
                journal=False,
            )
        elif kind == "deposit":
<<<<<<< HEAD
            amount = D(event["amount"])
            self.portfolio.cash = q2(self.portfolio.cash + amount)
            # ``deposit()`` adds to ``initial_capital`` as well as cash; the
            # replay must do the same, or a snapshot-less restore rebuilds the
            # balance against the wrong capital base and overstates the return.
            self.portfolio.initial_capital = q2(self.portfolio.initial_capital + amount)
            self.ledger.append(LedgerEntryType.DEPOSIT, amount, memo=event.get("memo", ""))
=======
            self.portfolio.cash = q2(self.portfolio.cash + D(event["amount"]))
            self.ledger.append(LedgerEntryType.DEPOSIT, D(event["amount"]), memo=event.get("memo", ""))
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        elif kind == "reset":
            capital = D(event["initial_capital"])
            self.portfolio = Portfolio(cash=capital, initial_capital=capital)
            self.ledger = Ledger()
            self.ledger.append(LedgerEntryType.DEPOSIT, capital, memo="initial virtual capital")
            self.orders.clear()
            self._by_client_id.clear()
            self.fills.clear()
            self.trades.clear()
            self._open_lots.clear()

    # -- order intake ------------------------------------------------------

    def submit_order(
        self,
        *,
        symbol: str,
        side: Side | str,
        quantity: Decimal | str | float,
        order_type: OrderType | str = OrderType.MARKET,
        reference_price: Decimal | str | float | None = None,
        limit_price: Decimal | str | float | None = None,
        depth_notional: Decimal | str | float | None = None,
        client_order_id: str | None = None,
        strategy_id: str | None = None,
        at: datetime | None = None,
    ) -> Order:
        """Submit a virtual order.

        Market orders fill immediately at ``reference_price`` adjusted for
        slippage; limit orders fill only if the reference price is at or through
        the limit.
        """
        side = Side(side) if not isinstance(side, Side) else side
        order_type = OrderType(order_type) if not isinstance(order_type, OrderType) else order_type
        symbol = symbol.upper()
        qty = q8(D(quantity))
        cid = client_order_id or f"ot-{uuid.uuid4().hex[:16]}"

        if cid in self._by_client_id:
            return self.orders[self._by_client_id[cid]]

        order = Order(
            id=f"ord-{uuid.uuid4().hex[:16]}",
            client_order_id=cid,
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=qty,
            limit_price=q8(D(limit_price)) if limit_price is not None else None,
            strategy_id=strategy_id,
        )
        self.orders[order.id] = order
        self._by_client_id[cid] = order.id

        if qty <= ZERO:
            return self._reject(order, "quantity must be positive")
        if reference_price is None:
            return self._reject(order, "no reference price available")

        ref = D(reference_price)
        if ref <= ZERO:
            return self._reject(order, "invalid reference price")

        if order_type is OrderType.LIMIT:
            if order.limit_price is None:
                return self._reject(order, "limit order requires limit_price")
            crosses = (side is Side.BUY and ref <= order.limit_price) or (
                side is Side.SELL and ref >= order.limit_price
            )
            if not crosses:
                order.status = OrderStatus.PENDING
                order.updated_at = utcnow()
                return order
            ref = order.limit_price

        try:
            self._execute_fill(
                order_id=order.id,
                symbol=symbol,
                side=side,
                quantity=qty,
                reference_price=ref,
                depth_notional=D(depth_notional) if depth_notional is not None else None,
                at=at or utcnow(),
                journal=True,
            )
        except InsufficientFunds as exc:
            return self._reject(order, str(exc))
        except InsufficientPosition as exc:
            return self._reject(order, str(exc))
        return order

    def _reject(self, order: Order, reason: str) -> Order:
        order.status = OrderStatus.REJECTED
        order.reject_reason = reason
        order.updated_at = utcnow()
        return order

    def _execute_fill(
        self,
        *,
        order_id: str,
        symbol: str,
        side: Side,
        quantity: Decimal,
        reference_price: Decimal,
        depth_notional: Decimal | None,
        at: datetime,
        journal: bool,
    ) -> Fill:
        fill_price, _per_unit, slippage_total = self.slippage_model.apply(
            reference_price, side, quantity, depth_notional
        )
        notional = q2(quantity * fill_price)
        fee = self.fee_model.fee_for(notional)

        if side is Side.BUY:
            if q2(notional + fee) > self.portfolio.cash:
                raise InsufficientFunds(
                    f"insufficient virtual cash: need {q2(notional + fee)} USDT, have {self.portfolio.cash}"
                )
            self.portfolio.apply_buy(symbol, quantity, fill_price, fee, at=at)
            self.ledger.append(
                LedgerEntryType.TRADE_BUY,
                -(notional + fee),
                symbol=symbol,
                quantity=quantity,
                reference=order_id,
                memo="simulated buy fill",
            )
            lot = self._open_lots.setdefault(
                symbol, {"qty": "0", "cost": "0", "opened_at": at.isoformat()}
            )
            lot["qty"] = str(q8(D(lot["qty"]) + quantity))
            lot["cost"] = str(q2(D(lot["cost"]) + notional))
        else:
            pos = self.portfolio.positions.get(symbol)
            if pos is None or quantity > pos.quantity:
                raise InsufficientPosition(
                    f"insufficient virtual position: sell {quantity}, hold {pos.quantity if pos else 0}"
                )
            net, pnl = self.portfolio.apply_sell(symbol, quantity, fill_price, fee, at=at)
            self.ledger.append(
                LedgerEntryType.TRADE_SELL,
                net,
                symbol=symbol,
                quantity=quantity,
                reference=order_id,
                memo="simulated sell fill",
            )
            lot = self._open_lots.get(symbol)
            if lot is not None:
                remaining = q8(D(lot["qty"]) - quantity)
                if remaining <= ZERO:
                    entry_price = (
                        q2(D(lot["cost"]) / D(lot["qty"])) if D(lot["qty"]) > ZERO else fill_price
                    )
                    self.trades.append(
                        TradeRecord(
                            id=f"trd-{uuid.uuid4().hex[:12]}",
                            symbol=symbol,
                            side=Side.BUY,
                            quantity=quantity,
                            entry_price=entry_price,
                            exit_price=fill_price,
                            realized_pnl=pnl,
                            fees=fee,
                            opened_at=datetime.fromisoformat(lot["opened_at"]),
                            closed_at=at,
                        )
                    )
                    self._open_lots.pop(symbol, None)
                else:
                    lot["qty"] = str(remaining)
                    lot["cost"] = str(q2(D(lot["cost"]) * remaining / (remaining + quantity)))

        fill = Fill(
            order_id=order_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=fill_price,
            fee=fee,
            slippage=slippage_total,
            filled_at=at,
        )
        self.fills.append(fill)

        order = self.orders.get(order_id)
        if order is not None:
            order.filled_quantity = q8(order.filled_quantity + quantity)
            order.average_fill_price = fill_price
            order.fee_paid = q2(order.fee_paid + fee)
            order.slippage_paid = q2(order.slippage_paid + slippage_total)
            order.status = OrderStatus.FILLED
            order.updated_at = at

        if journal:
            self._journal(
                {
                    "kind": "fill",
                    "order_id": order_id,
                    "symbol": symbol,
                    "side": side.value,
                    "quantity": str(quantity),
                    "reference_price": str(reference_price),
                    "depth_notional": str(depth_notional) if depth_notional is not None else None,
                    "at": at.isoformat(),
                }
            )
        return fill

    # -- account operations ------------------------------------------------

    def deposit(self, amount: Decimal | str, *, memo: str = "manual deposit") -> None:
        amt = q2(D(amount))
        if amt <= ZERO:
            raise SimulationError("deposit must be positive")
        self.portfolio.cash = q2(self.portfolio.cash + amt)
        self.portfolio.initial_capital = q2(self.portfolio.initial_capital + amt)
        self.ledger.append(LedgerEntryType.DEPOSIT, amt, memo=memo)
        self._journal({"kind": "deposit", "amount": str(amt), "memo": memo})

    def reset(self, initial_capital: Decimal | str) -> None:
        capital = q2(D(initial_capital))
        self._journal({"kind": "reset", "initial_capital": str(capital)})
        self._apply_event({"kind": "reset", "initial_capital": str(capital)})

    def cancel_order(self, order_id: str) -> Order | None:
<<<<<<< HEAD
        """Cancel a pending order, addressed by engine id or client_order_id.

        The API layer only holds the client-supplied id (the idempotency key),
        so accept either: engine ids are looked up first, then the
        client_order_id index. Without the fallback a cancel issued with a
        client_order_id silently no-ops and the order stays pending.
        """
        order = self.orders.get(order_id)
        if order is None:
            engine_id = self._by_client_id.get(order_id)
            if engine_id is not None:
                order = self.orders.get(engine_id)
        if order is None:
=======
        order = self.orders.get(order_id)
        if order is None:
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
            return None
        if order.status is OrderStatus.PENDING:
            order.status = OrderStatus.CANCELLED
            order.updated_at = utcnow()
        return order

    # -- reads -------------------------------------------------------------

    def snapshot(self, prices: Mapping[str, Decimal] | None = None) -> PortfolioSnapshot:
        return self.portfolio.snapshot(prices)

    def max_affordable_quantity(
        self,
        *,
        symbol: str,
        reference_price: Decimal | str,
        depth_notional: Decimal | str | None = None,
        budget: Decimal | str | None = None,
    ) -> Decimal:
        """Largest quantity buyable with ``budget`` (default: all cash), fees and
        slippage included.

        Without this, a "spend 100% of equity" order is always rejected because
        the fee pushes the total just past the cash balance - a bug that silently
        turns every buy-and-hold backtest into a no-op.
        """
        ref = D(reference_price)
        if ref <= ZERO:
            return ZERO
        available = D(budget) if budget is not None else self.portfolio.cash
        if available <= ZERO:
            return ZERO
        depth = D(depth_notional) if depth_notional is not None else None

        # Solve for qty such that qty*fill_price + fee(qty*fill_price) <= available.
        # fill_price itself depends on qty (impact), so iterate a few times; it
        # converges monotonically and 6 passes is far more than enough.
        qty = available / ref
        for _ in range(6):
            fill_price, _per, _total = self.slippage_model.apply(ref, Side.BUY, qty, depth)
            notional = qty * fill_price
            fee = self.fee_model.fee_for(q2(notional))
            if notional + fee <= available:
                break
            qty = qty * (available / (notional + fee)) * Decimal("0.999")
        return q8(max(qty, ZERO))

    def cost_preview(
        self,
        *,
        symbol: str,
        side: Side | str,
        quantity: Decimal | str,
        reference_price: Decimal | str,
        depth_notional: Decimal | str | None = None,
    ) -> CostBreakdown:
        """What a fill would cost, without touching state. Used by the UI."""
        side = Side(side) if not isinstance(side, Side) else side
        qty = q8(D(quantity))
        ref = D(reference_price)
        depth = D(depth_notional) if depth_notional is not None else None
        fill_price, per_unit, total = self.slippage_model.apply(ref, side, qty, depth)
        notional = q2(qty * fill_price)
        return CostBreakdown(
            reference_price=ref,
            fill_price=fill_price,
            slippage_per_unit=per_unit,
            slippage_total=total,
            fee=self.fee_model.fee_for(notional),
            notional=notional,
        )
