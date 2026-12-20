"""AI Agent Control Center."""

from __future__ import annotations

import logging
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from open_trade_simulation.money import D
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..models import AgentEvent, AgentRun, TradingAccount
from ..schemas import (
    AgentConfigOut,
    AgentConfigUpdate,
    AgentEventOut,
    AgentRunOut,
)
from ..security import client_ip, require_permission
from ..services import market_service
from ..services import auto_trade
from ..services import settings_service
from ..services import trading as trading_svc
from ..services.agent import AgentEventQueue, AgentOrchestrator, Proposal

router = APIRouter(prefix="/agent", tags=["agent"])

logger = logging.getLogger(__name__)


class _MarketView:
    """Narrowed market view handed to the orchestrator.

    Must satisfy the full contract `run_cycle_for_user` uses —
    `get_candles(symbol, interval, limit=...)` and `get_price(symbol)` —
    not just the `price()`/`closes()` pair the orchestrator needs. The
    scheduler passes its own adapter with both spellings; missing either
    here made every manual cycle fail with market-data errors.
    """

    async def price(self, symbol: str) -> Decimal:
        return D(str(await market_service().get_price(symbol)))

    async def get_price(self, symbol: str):
        return await market_service().get_price(symbol)

    async def get_candles(self, symbol: str, interval: str = "1h", limit: int = 48):
        return await market_service().get_candles(symbol, interval, limit=limit)

    async def closes(self, symbol: str, limit: int) -> list[Decimal]:
        candles = await market_service().get_candles(symbol, "1h", limit=limit)
        return [D(str(c.close)) for c in candles]


def _build_runtime(db: Session, user_id: str, account_id: str | None):
    """Build the professional agent layer, or ``None`` if it is not usable.

    A missing provider or an unapplied migration must not break the decision
    cycle: the orchestrator falls back to its deterministic summary. That is why
    this returns ``None`` rather than raising.
    """
    try:
        from ..services import agent_layer

        return agent_layer.build_runtime(db, user_id=user_id, account_id=account_id)
    except Exception:  # noqa: BLE001 - the cycle must still run
        logger.warning("agent layer unavailable; using deterministic narrative", exc_info=True)
        return None


@router.get("/config", response_model=AgentConfigOut)
def get_config(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> AgentConfigOut:
    cfg = AgentOrchestrator(db).get_config(user.id)
    db.flush()
    return AgentConfigOut.model_validate(cfg)


@router.patch("/config", response_model=AgentConfigOut)
def update_config(
    payload: AgentConfigUpdate,
    request: Request,
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> AgentConfigOut:
    cfg = AgentOrchestrator(db).get_config(user.id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(cfg, key, value)
    record_audit(
        db, action="agent.config.update", user_id=user.id, actor=user.email,
        resource_type="agent_config", resource_id=cfg.id,
        ip_address=client_ip(request), detail=data,
    )
    db.flush()
    return AgentConfigOut.model_validate(cfg)


@router.post("/run", response_model=AgentRunOut, status_code=201)
async def run_agent(
    request: Request,
    objective: str = Query(default=""),
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> AgentRunOut:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        raise HTTPException(status_code=404, detail="no active trading account")

    params = settings_service.params_for(db, user.id)
    engine = trading_svc.load_engine(account, params)

    async def execute(proposal: Proposal, price: Decimal) -> str:
        """Execution handler: the ONLY path from a proposal to a fill."""
        row = trading_svc.execute_proposal(
            db,
            account,
            engine,
            symbol=proposal.symbol,
            target_weight=proposal.target_weight,
            price=price,
            strategy_id=proposal.strategy_id,
            source="agent",
        )
        return row.id

    orchestrator = AgentOrchestrator(db, runtime=_build_runtime(db, user.id, account.id))
    run = await orchestrator.run_cycle(
        user_id=user.id,
        account=account,
        market=_MarketView(),
        trigger="manual",
        objective=objective,
        execute=execute,
    )
    record_audit(
        db, action="agent.run", user_id=user.id, actor=user.email,
        resource_type="agent_run", resource_id=run.id, ip_address=client_ip(request),
        detail={"status": run.status, "proposals": len(run.proposals)},
    )
    db.flush()
    return AgentRunOut.model_validate(run)


@router.get("/runs", response_model=list[AgentRunOut])
def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> list[AgentRunOut]:
    rows = db.scalars(
        select(AgentRun)
        .where(AgentRun.user_id == user.id)
        .order_by(AgentRun.created_at.desc())
        .limit(limit)
    )
    return [AgentRunOut.model_validate(r) for r in rows]


@router.get("/events", response_model=list[AgentEventOut])
def list_events(
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> list[AgentEventOut]:
    rows = db.scalars(
        select(AgentEvent)
        .where(AgentEvent.user_id == user.id)
        .order_by(AgentEvent.created_at.desc())
        .limit(limit)
    )
    return [AgentEventOut.model_validate(r) for r in rows]


@router.get("/queue")
def queue_stats(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> dict:
    return AgentEventQueue(db).stats()


@router.post("/kill-switch", response_model=AgentConfigOut)
def kill_switch(
    engage: bool = Query(default=True),
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> AgentConfigOut:
    cfg = AgentOrchestrator(db).get_config(user.id)
    cfg.kill_switch = engage
    if engage:
        cfg.enabled = False
    record_audit(
        db, action="agent.kill_switch", user_id=user.id, actor=user.email,
        resource_type="agent_config", resource_id=cfg.id, detail={"engaged": engage},
    )
    db.flush()
    return AgentConfigOut.model_validate(cfg)


@router.get("/auto-trade")
def auto_trade_status(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> dict:
    """Whether automated paper trading is on, and when it last ran.

    The `live_trading: false` field is not decoration - it is the API telling
    the client, in the payload itself, that this feature places paper orders
    only.
    """
    values = settings_service.all_for(db, user.id)
    last = db.scalar(
        select(AgentEvent)
        .where(
            AgentEvent.user_id == user.id,
            AgentEvent.event_type == auto_trade.AUTO_TRADE_EVENT,
        )
        .order_by(AgentEvent.created_at.desc())
        .limit(1)
    )
    return {
        "enabled": bool(values.get("auto_trade_enabled")),
        "interval_seconds": int(values.get("auto_trade_interval_seconds", 900) or 900),
        "symbols": auto_trade.configured_symbols(values),
        "active_symbols": auto_trade.active_symbols(values),
        "all_in": bool(values.get("auto_trade_all_in", True)),
        "strategy": "buy_low_sell_high",
        "band_pct": float(values.get("auto_trade_band_pct", 1.0) or 1.0),
        "lookback": int(values.get("auto_trade_lookback", 48) or 48),
        "last_event_status": last.status if last else None,
        "last_event_at": last.created_at.isoformat() if last else None,
        "trading_mode": "paper",
        "live_trading": False,
    }


@router.post("/auto-trade/run")
async def auto_trade_run_now(
    request: Request,
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Run one automated paper cycle immediately, regardless of the interval.

    This is the "run now" button. It still refuses to do anything if automated
    trading is off or the kill switch is engaged, and every order it places goes
    through the same risk gate and audit trail as the scheduled path.
    """
    result = await auto_trade.run_cycle_for_user(
        db, user_id=user.id, market=_MarketView(), force=True
    )
    record_audit(
        db,
        action="auto_trade.run_now",
        user_id=user.id,
        actor=user.email,
        resource_type="agent_config",
        resource_id=user.id,
        ip_address=client_ip(request),
        detail={**result.to_dict(), "trigger": "manual"},
    )
    db.flush()
    return result.to_dict()
