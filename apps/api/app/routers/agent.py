"""AI Agent Control Center."""

from __future__ import annotations

import logging
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from open_trade_simulation import Side
from open_trade_simulation.money import D, q2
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
from ..services import trading as trading_svc
from ..services.agent import AgentEventQueue, AgentOrchestrator, Proposal

router = APIRouter(prefix="/agent", tags=["agent"])

logger = logging.getLogger(__name__)


class _MarketView:
    """Narrowed market view handed to the orchestrator."""

    async def price(self, symbol: str) -> Decimal:
        return D(str(await market_service().get_price(symbol)))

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

    engine = trading_svc.load_engine(account)

    async def execute(proposal: Proposal, price: Decimal) -> str:
        """Execution handler: the ONLY path from a proposal to a fill."""
        equity = engine.snapshot({proposal.symbol: price}).equity
        target_value = q2(equity * proposal.target_weight)
        pos = engine.portfolio.position(proposal.symbol)
        current_value = q2(pos.quantity * price)
        delta = q2(target_value - current_value)
        if abs(delta) < q2(equity * Decimal("0.01")):
            raise ValueError("rebalance below 1% of equity; skipped as dust")
        if delta > 0:
            qty = min(
                delta / price,
                engine.max_affordable_quantity(symbol=proposal.symbol, reference_price=price),
            )
            order = engine.submit_order(
                symbol=proposal.symbol, side=Side.BUY, quantity=qty,
                reference_price=price, strategy_id=proposal.strategy_id,
            )
        else:
            qty = min(pos.quantity, (-delta) / price)
            order = engine.submit_order(
                symbol=proposal.symbol, side=Side.SELL, quantity=qty,
                reference_price=price, strategy_id=proposal.strategy_id,
            )
        if order.status.value == "rejected":
            raise ValueError(order.reject_reason or "order rejected")
        engine.persist()
        row = trading_svc.persist_order(db, account, order, source="agent")
        trading_svc.persist_new_fills(db, account, engine, row)
        trading_svc.reconcile(db, account, engine)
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
