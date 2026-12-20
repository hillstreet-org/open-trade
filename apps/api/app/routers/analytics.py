"""Performance analytics and trade journal."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from open_trade_simulation import PerformanceAnalyzer
from open_trade_simulation.models import EquityPoint
from open_trade_simulation.money import D, ZERO, q2
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    EquitySnapshot,
    Position as PositionRow,
    TradeRecord as TradeRow,
    TradingAccount,
)
from ..schemas import AnalyticsOut, EquityPointOut, TradeNoteUpdate, TradeOut
from ..security import require_permission
from ..services import market_service
from ..services.trading import load_engine

router = APIRouter(tags=["analytics"])


def _account(db: Session, user_id: str) -> TradingAccount:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user_id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        raise HTTPException(status_code=404, detail="no active trading account")
    return account


@router.get("/analytics", response_model=AnalyticsOut)
async def analytics(
    user=Depends(require_permission("analytics:read")), db: Session = Depends(get_db)
) -> AnalyticsOut:
    account = _account(db, user.id)
    rows = list(
        db.scalars(
            select(EquitySnapshot)
            .where(EquitySnapshot.account_id == account.id)
            .order_by(EquitySnapshot.as_of.asc())
        )
    )
    engine = load_engine(account)
    positions = list(db.scalars(select(PositionRow).where(PositionRow.account_id == account.id)))
    prices: dict[str, Decimal] = {}
    for p in positions:
        try:
            prices[p.symbol] = Decimal(str(await market_service().get_price(p.symbol)))
        except Exception:  # noqa: BLE001
            prices[p.symbol] = p.last_mark

    curve = [
        EquityPoint(timestamp=r.as_of, equity=r.equity, cash=r.cash, positions_value=r.positions_value)
        for r in rows
    ]
    if not curve:
        snap = engine.snapshot(prices)
        curve = [
            EquityPoint(
                timestamp=datetime.now(timezone.utc),
                equity=snap.equity,
                cash=snap.cash,
                positions_value=snap.positions_value,
            )
        ]

    trades = list(db.scalars(select(TradeRow).where(TradeRow.account_id == account.id)))
    metrics = PerformanceAnalyzer().analyze(curve, D(account.initial_capital), trades)

    snap = engine.snapshot(prices)
    allocation = []
    if snap.equity > ZERO:
        for p in positions:
            if p.quantity <= ZERO:
                continue
            value = q2(p.quantity * prices.get(p.symbol, p.last_mark))
            allocation.append(
                {
                    "symbol": p.symbol,
                    "value": str(value),
                    "weight_pct": str(q2(value / snap.equity * Decimal("100"))),
                }
            )
        allocation.append(
            {
                "symbol": "CASH",
                "value": str(snap.cash),
                "weight_pct": str(q2(snap.cash / snap.equity * Decimal("100"))),
            }
        )

    return AnalyticsOut(
        metrics=metrics.to_dict(),
        equity_curve=[
            EquityPointOut(
                as_of=r.as_of,
                equity=str(r.equity),
                equity_php=str(r.equity_php),
                cash=str(r.cash),
                positions_value=str(r.positions_value),
            )
            for r in rows
        ],
        allocation=allocation,
        period_start=rows[0].as_of if rows else None,
        period_end=rows[-1].as_of if rows else None,
    )


@router.get("/journal", response_model=list[TradeOut])
def journal(
    limit: int = Query(default=100, ge=1, le=500),
    user=Depends(require_permission("journal:read")),
    db: Session = Depends(get_db),
) -> list[TradeOut]:
    account = _account(db, user.id)
    rows = db.scalars(
        select(TradeRow)
        .where(TradeRow.account_id == account.id)
        .order_by(TradeRow.closed_at.desc())
        .limit(limit)
    )
    return [TradeOut.model_validate(r) for r in rows]


@router.patch("/journal/{trade_id}", response_model=TradeOut)
def update_journal(
    trade_id: str,
    payload: TradeNoteUpdate,
    user=Depends(require_permission("journal:write")),
    db: Session = Depends(get_db),
) -> TradeOut:
    account = _account(db, user.id)
    row = db.scalar(
        select(TradeRow).where(TradeRow.id == trade_id, TradeRow.account_id == account.id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="trade not found")
    row.notes = payload.notes
    row.tags = payload.tags
    db.flush()
    return TradeOut.model_validate(row)
