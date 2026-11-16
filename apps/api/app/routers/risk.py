"""Risk monitoring."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Position as PositionRow, RiskEvent, TradingAccount
from ..schemas import RiskEventOut, RiskSummaryOut
from ..security import require_permission
from ..services import market_service
from ..services.risk import RiskEngine, peak_and_day_start
from ..services.trading import load_engine

router = APIRouter(prefix="/risk", tags=["risk"])


@router.get("/summary", response_model=RiskSummaryOut)
async def summary(
    user=Depends(require_permission("risk:read")), db: Session = Depends(get_db)
) -> RiskSummaryOut:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        raise HTTPException(status_code=404, detail="no active trading account")

    engine = load_engine(account)
    positions = list(db.scalars(select(PositionRow).where(PositionRow.account_id == account.id)))
    prices: dict[str, Decimal] = {}
    for p in positions:
        try:
            prices[p.symbol] = Decimal(str(await market_service().get_price(p.symbol)))
        except Exception:  # noqa: BLE001
            prices[p.symbol] = p.last_mark

    snap = engine.snapshot(prices)
    peak, day_start = peak_and_day_start(db, account.id)
    checks = RiskEngine().evaluate(
        equity=snap.equity,
        positions=positions,
        prices=prices,
        peak_equity=peak,
        day_start_equity=day_start,
    )
    events = list(
        db.scalars(
            select(RiskEvent)
            .where(RiskEvent.account_id == account.id, RiskEvent.acknowledged.is_(False))
        )
    )
    return RiskSummaryOut(
        checks=[c.to_dict() for c in checks],
        open_events=len(events),
        critical_events=sum(1 for e in events if e.severity == "critical"),
        limits={
            "max_position_pct": str(settings.risk_max_position_pct),
            "max_daily_loss_pct": str(settings.risk_max_daily_loss_pct),
            "max_drawdown_pct": str(settings.risk_max_drawdown_pct),
            "max_open_positions": str(settings.risk_max_open_positions),
        },
        as_of=datetime.now(timezone.utc),
    )


@router.get("/events", response_model=list[RiskEventOut])
def list_events(
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("risk:read")),
    db: Session = Depends(get_db),
) -> list[RiskEventOut]:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        return []
    rows = db.scalars(
        select(RiskEvent)
        .where(RiskEvent.account_id == account.id)
        .order_by(RiskEvent.created_at.desc())
        .limit(limit)
    )
    return [RiskEventOut.model_validate(r) for r in rows]


@router.post("/events/{event_id}/acknowledge", response_model=RiskEventOut)
def acknowledge(
    event_id: str,
    user=Depends(require_permission("risk:read")),
    db: Session = Depends(get_db),
) -> RiskEventOut:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True)
        )
    )
    row = db.scalar(
        select(RiskEvent).where(
            RiskEvent.id == event_id,
            RiskEvent.account_id == (account.id if account else ""),
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="risk event not found")
    row.acknowledged = True
    db.flush()
    return RiskEventOut.model_validate(row)
