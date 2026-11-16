"""Strategy research and backtesting."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from open_trade_market_data import MarketDataUnavailable
from open_trade_simulation import (
    BacktestConfig,
    Backtester,
    buy_and_hold,
    momentum,
    sma_crossover,
)
from open_trade_simulation.money import D
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..models import BacktestRun, Strategy, TradingAccount
from ..schemas import BacktestOut, BacktestRequest, StrategyCreate, StrategyOut
from ..security import require_permission
from ..services import market_service
from ..services.trading import load_engine

router = APIRouter(prefix="/strategies", tags=["strategies"])


def _build(kind: str, params: dict):
    if kind == "sma_crossover":
        return sma_crossover(int(params.get("fast", 10)), int(params.get("slow", 30)))
    if kind == "momentum":
        return momentum(int(params.get("lookback", 24)), D(str(params.get("threshold", "0.02"))))
    if kind == "buy_and_hold":
        return buy_and_hold()
    raise HTTPException(status_code=400, detail=f"unknown strategy kind {kind}")


@router.get("", response_model=list[StrategyOut])
def list_strategies(
    user=Depends(require_permission("strategy:read")), db: Session = Depends(get_db)
) -> list[StrategyOut]:
    rows = db.scalars(
        select(Strategy).where(Strategy.user_id == user.id).order_by(Strategy.created_at.desc())
    )
    return [StrategyOut.model_validate(r) for r in rows]


@router.post("", response_model=StrategyOut, status_code=201)
def create_strategy(
    payload: StrategyCreate,
    user=Depends(require_permission("strategy:write")),
    db: Session = Depends(get_db),
) -> StrategyOut:
    row = Strategy(
        user_id=user.id,
        name=payload.name,
        kind=payload.kind,
        description=payload.description,
        params=payload.params,
        symbols=payload.symbols,
        interval=payload.interval,
    )
    db.add(row)
    db.flush()
    return StrategyOut.model_validate(row)


@router.delete("/{strategy_id}", status_code=204)
def delete_strategy(
    strategy_id: str,
    user=Depends(require_permission("strategy:write")),
    db: Session = Depends(get_db),
) -> None:
    row = db.scalar(
        select(Strategy).where(Strategy.id == strategy_id, Strategy.user_id == user.id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="strategy not found")
    db.delete(row)
    db.flush()


@router.post("/backtest", response_model=BacktestOut, status_code=201)
async def run_backtest(
    payload: BacktestRequest,
    user=Depends(require_permission("backtest:run")),
    db: Session = Depends(get_db),
) -> BacktestOut:
    kind = payload.kind
    params = dict(payload.params)
    if payload.strategy_id:
        strat = db.scalar(
            select(Strategy).where(
                Strategy.id == payload.strategy_id, Strategy.user_id == user.id
            )
        )
        if strat is None:
            raise HTTPException(status_code=404, detail="strategy not found")
        kind, params = strat.kind, dict(strat.params)

    account = db.scalar(
        select(TradingAccount).where(TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True))
    )
    capital = D(payload.initial_capital) if payload.initial_capital else D(account.initial_capital if account else "8.55")

    run = BacktestRun(
        user_id=user.id,
        strategy_id=payload.strategy_id,
        symbol=payload.symbol.upper(),
        interval=payload.interval,
        status="running",
        initial_capital=capital,
        started_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()

    svc = market_service()
    try:
        candles = await svc.get_candles(payload.symbol.upper(), payload.interval, limit=payload.bars)
    except MarketDataUnavailable as exc:
        run.status = "failed"
        run.error = str(exc)
        run.finished_at = datetime.now(timezone.utc)
        db.flush()
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    report = svc.quality_report(payload.symbol.upper(), payload.interval)
    quality = report.to_dict() if report else {}
    if report is not None and not report.passed:
        run.status = "failed"
        run.error = f"data quality gate failed (score {report.score:.2f}): {'; '.join(report.issues)}"
        run.data_quality = quality
        run.finished_at = datetime.now(timezone.utc)
        db.flush()
        raise HTTPException(status_code=422, detail=run.error)

    cfg = BacktestConfig(
        symbol=payload.symbol.upper(), interval=payload.interval, initial_capital=capital
    )
    result = Backtester(cfg).run(candles, _build(kind, params))

    run.status = "completed"
    run.final_equity = result.final_equity
    run.bars_processed = result.bars_processed
    run.metrics = result.metrics.to_dict()
    run.equity_curve = [p.to_dict() for p in result.equity_curve]
    run.trades = result.trades
    run.data_quality = quality
    run.finished_at = datetime.now(timezone.utc)
    record_audit(
        db, action="backtest.run", user_id=user.id, actor=user.email,
        resource_type="backtest", resource_id=run.id,
        detail={"symbol": run.symbol, "kind": kind, "bars": result.bars_processed},
    )
    db.flush()
    return BacktestOut.model_validate(run)


@router.get("/backtests", response_model=list[BacktestOut])
def list_backtests(
    limit: int = Query(default=20, ge=1, le=100),
    user=Depends(require_permission("strategy:read")),
    db: Session = Depends(get_db),
) -> list[BacktestOut]:
    rows = db.scalars(
        select(BacktestRun)
        .where(BacktestRun.user_id == user.id)
        .order_by(BacktestRun.created_at.desc())
        .limit(limit)
    )
    return [BacktestOut.model_validate(r) for r in rows]


@router.get("/backtests/{run_id}", response_model=BacktestOut)
def get_backtest(
    run_id: str,
    user=Depends(require_permission("strategy:read")),
    db: Session = Depends(get_db),
) -> BacktestOut:
    row = db.scalar(
        select(BacktestRun).where(BacktestRun.id == run_id, BacktestRun.user_id == user.id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="backtest not found")
    return BacktestOut.model_validate(row)
