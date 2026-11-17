"""Automated paper trading.

Runs the agent decision cycle on a schedule and executes the resulting
proposals against the **simulation engine only**. This is the "automated
buy/sell" the product asks for, and the boundary is structural rather than a
flag:

* the only order call is ``SimulationEngine.submit_order`` (in-memory paper
  book), reached through ``trading_svc.execute_proposal``;
* there is no exchange client, no API key, no signed request and no withdrawal
  or transfer code anywhere in this module or its imports;
* every order is gated by the user's own Settings page limits
  (``RiskEngine.from_params``), written to the audit log, and deduplicated by
  the engine's ``client_order_id``.

Real-money trading is **not** enabled by this module and cannot be enabled by
changing a setting. Turning ``auto_trade_enabled`` on starts simulated orders.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..models import AgentConfig, AgentEvent, Notification, TradingAccount
from . import settings_service
from . import trading as trading_svc
from .agent import AgentEventQueue, AgentOrchestrator, Proposal
from .risk import RiskEngine

logger = logging.getLogger(__name__)

# Event type used for the durable queue. Reusing the existing queue gives us
# at-least-once delivery, exponential backoff and a dead-letter state for free.
AUTO_TRADE_EVENT = "agent.auto_trade"


@dataclass(slots=True)
class AutoTradeResult:
    """What one automated cycle did, for the API and the audit log."""

    user_id: str
    account_id: str
    ran: bool = False
    reason: str = ""
    proposals: int = 0
    executed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    order_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "account_id": self.account_id,
            "ran": self.ran,
            "reason": self.reason,
            "proposals": self.proposals,
            "executed": self.executed,
            "skipped": self.skipped,
            "errors": self.errors,
            "order_ids": self.order_ids,
            "simulated": True,
            "live_trading": False,
        }


def _symbols(values: dict) -> list[str]:
    raw = values.get("auto_trade_symbols") or ""
    if isinstance(raw, list):
        items = raw
    else:
        items = str(raw).split(",")
    return [s.strip().upper() for s in items if str(s).strip()]


def _due(db: Session, user_id: str, values: dict) -> bool:
    """Has enough time passed since the last automated cycle?"""
    try:
        interval = int(values.get("auto_trade_interval_seconds", 900))
    except (TypeError, ValueError):
        interval = 900
    interval = max(60, interval)

    last = db.scalar(
        select(AgentEvent.created_at)
        .where(
            AgentEvent.user_id == user_id,
            AgentEvent.event_type == AUTO_TRADE_EVENT,
            AgentEvent.status == "done",
        )
        .order_by(AgentEvent.created_at.desc())
        .limit(1)
    )
    if last is None:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - last >= timedelta(seconds=interval)


def _notify(db: Session, user_id: str, title: str, body: str, link: str | None = None) -> None:
    db.add(
        Notification(
            user_id=user_id,
            category="trading",
            severity="info",
            title=title[:160],
            body=body,
            link=link,
        )
    )


async def run_cycle_for_user(
    db: Session,
    *,
    user_id: str,
    market,
    force: bool = False,
) -> AutoTradeResult:
    """One automated decision + execution cycle for a single user.

    Returns a result object rather than raising: a single user's failure must
    not stop the loop for everyone else.
    """
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user_id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        return AutoTradeResult(user_id=user_id, account_id="", reason="no active account")

    result = AutoTradeResult(user_id=user_id, account_id=account.id)

    values = settings_service.all_for(db, user_id)
    if not values.get("auto_trade_enabled"):
        result.reason = "auto trading is off"
        return result

    cfg = db.scalar(select(AgentConfig).where(AgentConfig.user_id == user_id))
    if cfg is not None and cfg.kill_switch:
        result.reason = "kill switch engaged"
        return result
    if cfg is not None and not cfg.enabled:
        result.reason = "agent is disabled"
        return result

    if not force and not _due(db, user_id, values):
        result.reason = "not due yet"
        return result

    params = settings_service.params_for(db, user_id)
    engine = trading_svc.load_engine(account, params)
    risk = RiskEngine.from_params(params)

    # Daily-loss and drawdown gates run before any new exposure is taken.
    from .risk import peak_and_day_start

    peak, day_start = peak_and_day_start(db, account.id)
    snapshot = engine.snapshot({})
    pre_checks = risk.evaluate(
        equity=snapshot.equity,
        positions=[],
        prices={},
        peak_equity=peak,
        day_start_equity=day_start,
    )
    blocking = [c for c in pre_checks if not c.passed and c.severity == "critical"]
    if blocking:
        result.reason = f"risk gate: {blocking[0].message}"
        _notify(
            db,
            user_id,
            "Automated trading paused by a risk limit",
            f"{blocking[0].message}. No new simulated orders were placed.",
            "/risk",
        )
        record_audit(
            db,
            action="auto_trade.blocked",
            user_id=user_id,
            actor="scheduler",
            resource_type="account",
            resource_id=account.id,
            detail={"reason": blocking[0].message, "simulated": True},
        )
        db.flush()
        return result

    symbols = _symbols(values) or ["BTCUSDT", "ETHUSDT"]

    async def execute(proposal: Proposal, price: Decimal) -> str:
        # Re-check the per-order gate with the user's own limits. The
        # orchestrator already filters, but the gate is the authority.
        equity = engine.snapshot({proposal.symbol: price}).equity
        notional = abs(equity * proposal.target_weight)
        open_positions = sum(1 for p in engine.portfolio.positions.values() if p.is_open)
        check = risk.pre_trade_check(
            equity=equity, order_notional=notional, open_positions=open_positions
        )
        if not check.passed:
            raise ValueError(check.message)
        row = trading_svc.execute_proposal(
            db,
            account,
            engine,
            symbol=proposal.symbol,
            target_weight=proposal.target_weight,
            price=price,
            strategy_id=proposal.strategy_id,
            source="auto",
        )
        return row.id

    orchestrator = AgentOrchestrator(db)
    try:
        run = await orchestrator.run_cycle(
            user_id=user_id,
            account=account,
            market=market,
            trigger="scheduled",
            objective=f"Automated paper cycle over {', '.join(symbols)}",
            execute=execute,
        )
    except Exception as exc:  # noqa: BLE001 - one user must not kill the loop
        logger.exception("automated cycle failed for %s", user_id)
        result.reason = f"cycle failed: {exc}"
        result.errors.append(str(exc))
        _notify(
            db,
            user_id,
            "Automated paper cycle failed",
            f"The scheduled cycle raised: {exc}. No orders were placed by it.",
            "/agent",
        )
        db.flush()
        return result

    result.ran = True
    result.proposals = len(run.proposals)
    # ``run.decisions`` is the authoritative record: each entry says whether the
    # proposal was accepted and whether it actually reached the engine.
    decisions = run.decisions or []
    executed = [d for d in decisions if d.get("executed")]
    result.executed = len(executed)
    result.order_ids = [d["order_id"] for d in executed if d.get("order_id")]
    result.skipped = max(0, result.proposals - result.executed)
    result.reason = run.status
    # Surface *why* nothing executed, so a user is never left guessing.
    if result.proposals and not result.executed:
        reasons = sorted({str(d.get("reason", "")) for d in decisions if d.get("reason")})
        if reasons:
            result.errors = reasons[:3]

    if result.executed:
        _notify(
            db,
            user_id,
            f"{result.executed} simulated order(s) placed",
            "Automated paper trading executed against the simulation engine. "
            "No real funds moved.",
            "/trade",
        )

    record_audit(
        db,
        action="auto_trade.cycle",
        user_id=user_id,
        actor="scheduler",
        resource_type="agent_run",
        resource_id=run.id,
        detail={
            "proposals": result.proposals,
            "executed": result.executed,
            "skipped": result.skipped,
            "status": run.status,
            "simulated": True,
            "live_trading": False,
        },
    )
    db.flush()
    return result


def enqueue_due_users(db: Session) -> int:
    """Queue one auto-trade event per user who has it enabled and is due.

    Idempotency comes from the queue: an event already ``queued`` or
    ``running`` for that user is not enqueued again, so a slow cycle cannot
    stack up behind itself.
    """
    queue = AgentEventQueue(db, worker_id="scheduler")
    queued = 0
    users = list(
        db.scalars(
            select(TradingAccount.user_id).where(TradingAccount.is_active.is_(True)).distinct()
        )
    )
    for user_id in users:
        values = settings_service.all_for(db, user_id)
        if not values.get("auto_trade_enabled"):
            continue
        if not _due(db, user_id, values):
            continue
        pending = db.scalar(
            select(AgentEvent.id).where(
                AgentEvent.user_id == user_id,
                AgentEvent.event_type == AUTO_TRADE_EVENT,
                AgentEvent.status.in_(("queued", "running")),
            )
        )
        if pending is not None:
            continue
        queue.enqueue(user_id=user_id, event_type=AUTO_TRADE_EVENT, payload={"simulated": True})
        queued += 1
    if queued:
        db.flush()
    return queued
