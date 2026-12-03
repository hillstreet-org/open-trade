"""Trading service: the bridge between the simulation engine and the database.

This is the only place where a virtual fill becomes a database row. It enforces
the ordering that matters:

    validate -> engine fill -> persist engine state -> write DB rows -> audit

If the DB write fails the engine state is still journalled on disk, so the next
reconciliation replays it. Nothing is ever silently lost.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from open_trade_simulation import (
    FeeModel,
    RestartSafeStore,
    Side,
    SimulationEngine,
    SlippageModel,
)
from open_trade_simulation.money import D, ZERO, q2
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from .settings_service import SimParams
from ..models import (
    EquitySnapshot,
    Fill as FillRow,
    LedgerEntry as LedgerRow,
    Order as OrderRow,
    Position as PositionRow,
    TradeRecord as TradeRow,
    TradingAccount,
)

logger = logging.getLogger(__name__)


class TradingServiceError(RuntimeError):
    pass


def _fee_model(params: SimParams | None = None) -> FeeModel:
    """Fee model, taking the taker fee from the user's settings when given.

    The settings page is the source of truth for a simulated fill's cost, so a
    user who sets 25 bps sees 25 bps charged. Without params we fall back to the
    deployment defaults, which is what tests and one-off scripts use.
    """
    taker = params.fee_taker_bps if params is not None else D(str(settings.fee_taker_bps))
    return FeeModel(taker_bps=taker, maker_bps=D(str(settings.fee_maker_bps)))


def _slippage_model(params: SimParams | None = None) -> SlippageModel:
    base = (
        params.slippage_base_bps
        if params is not None
        else D(str(settings.slippage_base_bps))
    )
    return SlippageModel(
        base_bps=base,
        impact_coefficient=D(str(settings.slippage_impact_coefficient)),
        max_bps=D(str(settings.slippage_max_bps)),
    )


def account_store(account_id: str) -> RestartSafeStore:
    return RestartSafeStore(Path(settings.state_dir) / "accounts", name=account_id)


def load_engine(account: TradingAccount, params: SimParams | None = None) -> SimulationEngine:
    """Restore the engine for an account, seeding it on first use."""
    store = account_store(account.id)
    engine = SimulationEngine.restore(
        store,
        fee_model=_fee_model(params),
        slippage_model=_slippage_model(params),
        account_id=account.id,
    )
    if not engine.fills and not engine.orders and engine.portfolio.cash == ZERO:
        # First use: fund from the account row so the peso amount the user chose
        # is the source of truth, not a hardcoded constant.
        engine = SimulationEngine(
            initial_capital=D(account.initial_capital),
            fee_model=_fee_model(params),
            slippage_model=_slippage_model(params),
            store=store,
            account_id=account.id,
        )
        engine.persist()
    return engine


def sync_account_from_engine(
    db: Session, account: TradingAccount, engine: SimulationEngine
) -> None:
    """Mirror engine state into the account row (cash, pnl, fees)."""
    account.cash = q2(engine.portfolio.cash)
    account.realized_pnl = q2(engine.portfolio.realized_pnl)
    account.fees_paid = q2(engine.portfolio.fees_paid)
    db.add(account)


def sync_positions(db: Session, account: TradingAccount, engine: SimulationEngine) -> None:
    existing = {
        p.symbol: p
        for p in db.scalars(select(PositionRow).where(PositionRow.account_id == account.id))
    }
    for symbol, pos in engine.portfolio.positions.items():
        row = existing.get(symbol)
        if row is None:
            row = PositionRow(account_id=account.id, symbol=symbol)
            db.add(row)
        row.quantity = pos.quantity
        row.average_cost = pos.average_cost
        row.realized_pnl = pos.realized_pnl
        row.fees_paid = pos.fees_paid
        row.last_mark = pos.last_mark
        row.opened_at = pos.opened_at


def persist_order(
    db: Session, account: TradingAccount, order: Any, *, source: str = "manual"
) -> OrderRow:
    """Upsert one engine order into the orders table."""
    row = db.scalar(
        select(OrderRow).where(
            OrderRow.account_id == account.id,
            OrderRow.client_order_id == order.client_order_id,
        )
    )
    if row is None:
        row = OrderRow(
            account_id=account.id,
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            side=order.side.value,
            order_type=order.order_type.value,
            quantity=order.quantity,
            limit_price=order.limit_price,
            strategy_id=order.strategy_id,
            source=source,
        )
        db.add(row)
    row.status = order.status.value
    row.filled_quantity = order.filled_quantity
    row.average_fill_price = order.average_fill_price
    row.fee_paid = order.fee_paid
    row.slippage_paid = order.slippage_paid
    row.reject_reason = order.reject_reason
    db.flush()
    return row


def _canonical_ts(value: datetime | None) -> str:
    """Canonical, timezone-stable string for a timestamp.

    The engine writes tz-aware UTC datetimes, but SQLite (which stores no
    timezone) hands them back tz-naive. Comparing the two objects directly is
    always False, which is exactly how one order became four fill rows. We
    normalise both sides to a naive UTC ISO string before comparing.
    """
    if value is None:
        return ""
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="microseconds")


def persist_new_fills(
    db: Session, account: TradingAccount, engine: SimulationEngine, order_row: OrderRow
) -> list[FillRow]:
    """Insert any engine fills for this order that are not yet in the DB.

    Idempotent: the dedupe key is ``(canonical filled_at, quantity)``, with the
    timestamp normalised on both sides so a tz-aware engine value and a tz-naive
    SQLite value compare equal.
    """
    existing = list(db.scalars(select(FillRow).where(FillRow.order_id == order_row.id)))
    seen = {(_canonical_ts(f.filled_at), str(f.quantity)) for f in existing}
    created: list[FillRow] = []
    for fill in engine.fills:
        engine_order = engine.orders.get(fill.order_id)
        if engine_order is None or engine_order.client_order_id != order_row.client_order_id:
            continue
        key = (_canonical_ts(fill.filled_at), str(fill.quantity))
        if key in seen:
            continue
        seen.add(key)
        row = FillRow(
            account_id=account.id,
            order_id=order_row.id,
            symbol=fill.symbol,
            side=fill.side.value,
            quantity=fill.quantity,
            price=fill.price,
            notional=fill.notional,
            fee=fill.fee,
            slippage=fill.slippage,
            filled_at=fill.filled_at,
        )
        db.add(row)
        created.append(row)
    db.flush()
    return created


def _db_order_id_for_engine_reference(
    db: Session, account: TradingAccount, engine: SimulationEngine, reference: str | None
) -> str | None:
    """Translate an engine order id into the id of the persisted ``orders`` row.

    The simulation engine mints its own ids (``ord-<hex>``) while the ORM mints
    ``ord_<hex>``, so the engine's id is *never* a primary key in ``orders``.
    Copying it straight into ``ledger_entries.reference`` produced a dangling
    pointer on every single trade: the ledger could not be joined back to the
    order that caused it, so a cash movement had no traceable cause.

    ``client_order_id`` is the stable key both sides share (``persist_order``
    upserts on it), so resolve through that. Anything that is not an engine
    order reference (a deposit, a manual adjustment) is passed through as-is.
    """
    if not reference:
        return reference
    engine_order = engine.orders.get(reference)
    if engine_order is None:
        return reference
    row_id = db.scalar(
        select(OrderRow.id).where(
            OrderRow.account_id == account.id,
            OrderRow.client_order_id == engine_order.client_order_id,
        )
    )
    return row_id or reference


def persist_ledger(db: Session, account: TradingAccount, engine: SimulationEngine) -> None:
    """Append any ledger entries the DB has not seen yet."""
    last_seq = (
        db.scalar(
            select(LedgerRow.seq)
            .where(LedgerRow.account_id == account.id)
            .order_by(LedgerRow.seq.desc())
            .limit(1)
        )
        or 0
    )
    for entry in engine.ledger.entries:
        if entry.seq <= last_seq:
            continue
        db.add(
            LedgerRow(
                account_id=account.id,
                seq=entry.seq,
                entry_type=entry.entry_type.value,
                amount=entry.amount,
                balance_after=entry.balance_after,
                symbol=entry.symbol,
                quantity=entry.quantity,
                reference=_db_order_id_for_engine_reference(
                    db, account, engine, entry.reference
                ),
                memo=entry.memo,
                created_at=entry.created_at,
            )
        )
    db.flush()


def persist_trades(db: Session, account: TradingAccount, engine: SimulationEngine) -> None:
<<<<<<< HEAD
    # Dedupe by trade id, not by row count. ``engine.reset()`` clears
    # ``engine.trades`` while the ``trade_records`` rows stay in the DB, so a
    # count-based slice (``engine.trades[existing_count:]``) silently dropped
    # every trade of the new session after a reset. Matching on the id the
    # engine already assigns keeps this idempotent and reset-safe.
    existing_ids = set(
        db.scalars(select(TradeRow.id).where(TradeRow.account_id == account.id))
    )
    for trade in engine.trades:
        if trade.id in existing_ids:
            continue
        existing_ids.add(trade.id)
        db.add(
            TradeRow(
                id=trade.id,
=======
    existing_count = len(
        list(db.scalars(select(TradeRow.id).where(TradeRow.account_id == account.id)))
    )
    for trade in engine.trades[existing_count:]:
        db.add(
            TradeRow(
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
                account_id=account.id,
                symbol=trade.symbol,
                side=trade.side.value,
                quantity=trade.quantity,
                entry_price=trade.entry_price,
                exit_price=trade.exit_price,
                realized_pnl=trade.realized_pnl,
                fees=trade.fees,
                return_pct=trade.return_pct,
                opened_at=trade.opened_at,
                closed_at=trade.closed_at,
                strategy_id=trade.strategy_id,
            )
        )
    db.flush()


def write_equity_snapshot(
    db: Session,
    account: TradingAccount,
    engine: SimulationEngine,
    prices: dict[str, Decimal],
    fx_rate: Decimal,
) -> EquitySnapshot:
    snap = engine.snapshot(prices)
    row = EquitySnapshot(
        account_id=account.id,
        as_of=datetime.now(timezone.utc),
        cash=snap.cash,
        positions_value=snap.positions_value,
        equity=snap.equity,
        realized_pnl=snap.realized_pnl,
        unrealized_pnl=snap.unrealized_pnl,
        fx_rate=fx_rate,
        equity_php=q2(snap.equity * fx_rate),
    )
    db.add(row)
    db.flush()
    return row


def reconcile(db: Session, account: TradingAccount, engine: SimulationEngine) -> None:
    """Full mirror of engine state into the DB. Idempotent."""
    sync_account_from_engine(db, account, engine)
    sync_positions(db, account, engine)
    persist_ledger(db, account, engine)
    persist_trades(db, account, engine)
    for order in engine.orders.values():
        row = persist_order(db, account, order)
        persist_new_fills(db, account, engine, row)
    db.flush()


def execute_proposal(
    db: Session,
    account: TradingAccount,
    engine: SimulationEngine,
    *,
    symbol: str,
    target_weight: Decimal,
    price: Decimal,
    strategy_id: str | None = None,
    source: str = "agent",
) -> OrderRow:
    """Turn a target weight into one simulated order and persist it.

    This is the single path from an agent proposal to a fill, shared by the
    manual "Run agent" button and the automated paper-trading loop. Keeping it
    in one place means the automated loop cannot bypass the risk gate, the
    audit trail or the idempotent fill dedupe that the manual path uses.

    Paper only: ``engine.submit_order`` is the simulation engine. There is no
    branch here that could reach an exchange.
    """
    equity = engine.snapshot({symbol: price}).equity
    target_value = q2(equity * target_weight)
    pos = engine.portfolio.position(symbol)
    current_value = q2(pos.quantity * price)
    delta = q2(target_value - current_value)

    # A rebalance smaller than 1% of equity is dust: it would churn fees for no
    # meaningful change in exposure.
    if abs(delta) < q2(equity * Decimal("0.01")):
        raise ValueError("rebalance below 1% of equity; skipped as dust")

    if delta > 0:
        qty = min(
            delta / price,
            engine.max_affordable_quantity(symbol=symbol, reference_price=price),
        )
        order = engine.submit_order(
            symbol=symbol,
            side=Side.BUY,
            quantity=qty,
            reference_price=price,
            strategy_id=strategy_id,
        )
    else:
        qty = min(pos.quantity, (-delta) / price)
        order = engine.submit_order(
            symbol=symbol,
            side=Side.SELL,
            quantity=qty,
            reference_price=price,
            strategy_id=strategy_id,
        )

    if order.status.value == "rejected":
        raise ValueError(order.reject_reason or "order rejected")

    engine.persist()
    row = persist_order(db, account, order, source=source)
    persist_new_fills(db, account, engine, row)
    reconcile(db, account, engine)
    return row
