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
    SimulationEngine,
    SlippageModel,
)
from open_trade_simulation.money import D, ZERO, q2
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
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


def _fee_model() -> FeeModel:
    return FeeModel(
        taker_bps=D(str(settings.fee_taker_bps)),
        maker_bps=D(str(settings.fee_maker_bps)),
    )


def _slippage_model() -> SlippageModel:
    return SlippageModel(
        base_bps=D(str(settings.slippage_base_bps)),
        impact_coefficient=D(str(settings.slippage_impact_coefficient)),
        max_bps=D(str(settings.slippage_max_bps)),
    )


def account_store(account_id: str) -> RestartSafeStore:
    return RestartSafeStore(Path(settings.state_dir) / "accounts", name=account_id)


def load_engine(account: TradingAccount) -> SimulationEngine:
    """Restore the engine for an account, seeding it on first use."""
    store = account_store(account.id)
    engine = SimulationEngine.restore(
        store, fee_model=_fee_model(), slippage_model=_slippage_model(), account_id=account.id
    )
    if not engine.fills and not engine.orders and engine.portfolio.cash == ZERO:
        # First use: fund from the account row so the peso amount the user chose
        # is the source of truth, not a hardcoded constant.
        engine = SimulationEngine(
            initial_capital=D(account.initial_capital),
            fee_model=_fee_model(),
            slippage_model=_slippage_model(),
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
                reference=entry.reference,
                memo=entry.memo,
                created_at=entry.created_at,
            )
        )
    db.flush()


def persist_trades(db: Session, account: TradingAccount, engine: SimulationEngine) -> None:
    existing_count = len(
        list(db.scalars(select(TradeRow.id).where(TradeRow.account_id == account.id)))
    )
    for trade in engine.trades[existing_count:]:
        db.add(
            TradeRow(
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
