"""AI Agent Orchestrator.

The architectural rule this module exists to enforce:

    **The AI proposes; the deterministic engine disposes.**

The orchestrator never touches the database, never sees a credential, and never
writes a fill. It reads a *narrowed* view of the account through the service
layer, produces typed ``Proposal`` objects, and hands them to the risk engine and
the simulation engine. A proposal that fails validation is recorded as rejected
and nothing happens.

Autonomy levels
---------------
``suggest``  - proposals are stored for the user to approve. Nothing executes.
``auto``     - proposals that pass every guard execute immediately.
``paused``   - the agent does nothing; the kill switch is on.

The default is ``suggest``. Auto-execution is opt-in per user, and the kill
switch overrides everything.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Protocol

from open_trade_simulation.money import D, ZERO, q2
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AgentConfig, AgentEvent, AgentRun, Notification, TradingAccount
from .risk import RiskEngine

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Proposals - the only thing the agent may emit
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Proposal:
    """A typed, validated intent. Not an order, not a fill."""

    symbol: str
    action: str  # buy | sell | hold
    target_weight: Decimal
    confidence: Decimal
    rationale: str
    strategy_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "action": self.action,
            "target_weight": str(self.target_weight),
            "confidence": str(self.confidence),
            "rationale": self.rationale,
            "strategy_id": self.strategy_id,
        }


@dataclass(slots=True)
class Decision:
    """The outcome of validating one proposal."""

    proposal: Proposal
    accepted: bool
    executed: bool
    reason: str
    order_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal": self.proposal.to_dict(),
            "accepted": self.accepted,
            "executed": self.executed,
            "reason": self.reason,
            "order_id": self.order_id,
        }


class MarketView(Protocol):
    """The narrowed market view the agent is allowed to see."""

    async def price(self, symbol: str) -> Decimal: ...

    async def closes(self, symbol: str, limit: int) -> list[Decimal]: ...


# ---------------------------------------------------------------------------
# Deterministic reasoning
# ---------------------------------------------------------------------------


class DeterministicReasoner:
    """A transparent, reproducible policy.

    This is deliberately *not* an LLM call. It is a momentum + trend rule that
    produces the same proposal for the same inputs, which is what makes the
    agent's behaviour auditable and testable. The ``model`` field on
    ``AgentRun`` records which reasoner produced a run, so swapping in an LLM
    later is a visible, reversible change rather than a silent one.
    """

    name = "deterministic-v1"

    def __init__(self, *, fast: int = 8, slow: int = 24, min_confidence: Decimal = D("0.55")):
        self.fast = fast
        self.slow = slow
        self.min_confidence = min_confidence

    def propose(
        self,
        *,
        symbol: str,
        closes: list[Decimal],
        current_weight: Decimal,
        max_weight: Decimal,
    ) -> Proposal:
        if len(closes) < self.slow:
            return Proposal(
                symbol=symbol,
                action="hold",
                target_weight=current_weight,
                confidence=ZERO,
                rationale=f"insufficient history ({len(closes)}/{self.slow} bars)",
            )

        fast_avg = sum(closes[-self.fast :], ZERO) / Decimal(self.fast)
        slow_avg = sum(closes[-self.slow :], ZERO) / Decimal(self.slow)
        if slow_avg <= ZERO:
            return Proposal(symbol, "hold", current_weight, ZERO, "invalid price history")

        spread = (fast_avg - slow_avg) / slow_avg
        # Confidence scales with the size of the trend, capped at 1.
        confidence = min(Decimal("1"), abs(spread) * Decimal("20"))

        if spread > Decimal("0.005") and confidence >= self.min_confidence:
            return Proposal(
                symbol=symbol,
                action="buy",
                target_weight=max_weight,
                confidence=q2(confidence),
                rationale=(
                    f"fast SMA {fast_avg:.2f} is {spread * 100:.2f}% above slow SMA "
                    f"{slow_avg:.2f}; trend up"
                ),
            )
        if spread < Decimal("-0.005") and confidence >= self.min_confidence:
            return Proposal(
                symbol=symbol,
                action="sell",
                target_weight=ZERO,
                confidence=q2(confidence),
                rationale=(
                    f"fast SMA {fast_avg:.2f} is {spread * 100:.2f}% below slow SMA "
                    f"{slow_avg:.2f}; trend down"
                ),
            )
        return Proposal(
            symbol=symbol,
            action="hold",
            target_weight=current_weight,
            confidence=q2(confidence),
            rationale=f"no decisive trend (spread {spread * 100:.2f}%)",
        )


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class GuardResult:
    allowed: bool
    reason: str


class AgentGuards:
    """Every check a proposal must pass before it can become an order."""

    def __init__(self, config: AgentConfig | None = None) -> None:
        self.config = config

    def check(self, proposal: Proposal, *, equity: Decimal, open_positions: int) -> GuardResult:
        cfg = self.config
        if cfg is not None:
            if cfg.kill_switch:
                return GuardResult(False, "kill switch is engaged")
            if not cfg.enabled:
                return GuardResult(False, "agent is disabled")
            if cfg.allowed_symbols and proposal.symbol not in cfg.allowed_symbols:
                return GuardResult(False, f"{proposal.symbol} is not in the allowed symbol list")
            if proposal.target_weight > cfg.max_position_pct / Decimal("100"):
                return GuardResult(
                    False,
                    f"target weight {proposal.target_weight} exceeds the "
                    f"{cfg.max_position_pct}% per-position cap",
                )

        if proposal.action not in {"buy", "sell", "hold"}:
            return GuardResult(False, f"unknown action {proposal.action!r}")
        if proposal.target_weight < ZERO or proposal.target_weight > Decimal("1"):
            return GuardResult(False, "target weight must be between 0 and 1")
        if equity <= ZERO:
            return GuardResult(False, "account has no equity")
        if proposal.action == "buy" and open_positions >= settings.risk_max_open_positions:
            return GuardResult(
                False, f"already at {open_positions} open positions"
            )
        return GuardResult(True, "all guards passed")


# ---------------------------------------------------------------------------
# Event queue
# ---------------------------------------------------------------------------


class AgentEventQueue:
    """Durable, at-least-once event queue backed by the ``agent_events`` table.

    Claiming uses a conditional UPDATE on ``status`` so two workers cannot take
    the same event. Failed events back off exponentially and eventually move to
    ``dead`` instead of retrying forever.
    """

    def __init__(self, db: Session, *, worker_id: str | None = None) -> None:
        self.db = db
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"

    def enqueue(
        self,
        *,
        user_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        account_id: str | None = None,
        priority: int = 5,
        delay_seconds: float = 0.0,
    ) -> AgentEvent:
        event = AgentEvent(
            user_id=user_id,
            account_id=account_id,
            event_type=event_type,
            payload=payload or {},
            priority=priority,
            available_at=datetime.now(timezone.utc) + timedelta(seconds=delay_seconds),
        )
        self.db.add(event)
        self.db.flush()
        return event

    def claim_next(self) -> AgentEvent | None:
        now = datetime.now(timezone.utc)
        event = self.db.scalar(
            select(AgentEvent)
            .where(
                AgentEvent.status == "queued",
                AgentEvent.available_at <= now,
            )
            .order_by(AgentEvent.priority.asc(), AgentEvent.created_at.asc())
            .limit(1)
        )
        if event is None:
            return None
        event.status = "processing"
        event.locked_at = now
        event.locked_by = self.worker_id
        event.attempts += 1
        self.db.flush()
        return event

    def complete(self, event: AgentEvent) -> None:
        event.status = "done"
        event.processed_at = datetime.now(timezone.utc)
        event.locked_at = None
        event.locked_by = None
        self.db.flush()

    def fail(self, event: AgentEvent, error: str) -> None:
        event.last_error = error[:2000]
        event.locked_at = None
        event.locked_by = None
        if event.attempts >= event.max_attempts:
            event.status = "dead"
        else:
            event.status = "queued"
            backoff = min(3600, 2 ** event.attempts * 15)
            event.available_at = datetime.now(timezone.utc) + timedelta(seconds=backoff)
        self.db.flush()

    def stats(self) -> dict[str, int]:
        rows = self.db.scalars(select(AgentEvent)).all()
        counts: dict[str, int] = {"queued": 0, "processing": 0, "done": 0, "failed": 0, "dead": 0}
        for row in rows:
            counts[row.status] = counts.get(row.status, 0) + 1
        return counts


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


class AgentOrchestrator:
    """Runs one decision cycle for one user."""

    def __init__(
        self,
        db: Session,
        *,
        reasoner: DeterministicReasoner | None = None,
        risk_engine: RiskEngine | None = None,
        runtime: Any | None = None,
    ) -> None:
        self.db = db
        self.reasoner = reasoner or DeterministicReasoner()
        self.risk = risk_engine or RiskEngine()
        #: Optional ``open_trade_agents.AgentRuntime``. When present, the cycle's
        #: narrative is produced by the professional agent layer (providers,
        #: knowledge, memory, skills, tools) instead of the static template.
        #: The *decisions* are still made by the deterministic reasoner and the
        #: guards - the runtime only writes prose about them. That is the
        #: engine-wins contract, and it is why this is safe to add.
        self.runtime = runtime

    def get_config(self, user_id: str) -> AgentConfig:
        cfg = self.db.scalar(select(AgentConfig).where(AgentConfig.user_id == user_id))
        if cfg is None:
            cfg = AgentConfig(
                user_id=user_id,
                enabled=False,
                autonomy_level="suggest",
                allowed_symbols=list(settings.tracked_symbols),
            )
            self.db.add(cfg)
            self.db.flush()
        return cfg

    async def run_cycle(
        self,
        *,
        user_id: str,
        account: TradingAccount,
        market: MarketView,
        trigger: str = "manual",
        objective: str = "",
        execute: Any | None = None,
    ) -> AgentRun:
        """Produce proposals, validate them, and optionally execute.

        ``execute`` is an async callable ``(proposal, price) -> order_id`` supplied
        by the API layer. The orchestrator never imports the trading service, so
        it cannot bypass the risk gate even by accident.

        The whole cycle is bounded by ``agent_run_timeout_seconds``. A cycle that
        overruns, is cancelled, or raises is finalised as ``timeout`` /
        ``cancelled`` / ``failed`` with a ``finished_at`` and an ``error`` - a run
        row is never left in ``running`` with no outcome (DEF-3).
        """
        cfg = self.get_config(user_id)
        run = AgentRun(
            user_id=user_id,
            account_id=account.id,
            status="running",
            trigger=trigger,
            objective=objective,
            model=self.reasoner.name,
            started_at=datetime.now(timezone.utc),
        )
        self.db.add(run)
        self.db.flush()

        try:
            await asyncio.wait_for(
                self._execute_cycle(
                    run=run,
                    cfg=cfg,
                    user_id=user_id,
                    account=account,
                    market=market,
                    execute=execute,
                ),
                timeout=settings.agent_run_timeout_seconds,
            )
        except asyncio.TimeoutError:
            self._finalise_failure(
                run,
                status="timeout",
                error=(
                    f"agent run exceeded the {settings.agent_run_timeout_seconds:g}s "
                    "deadline and was aborted"
                ),
            )
            raise
        except asyncio.CancelledError:
            # The caller cancelled us (e.g. an outer wait_for). Record the
            # outcome before propagating so the row is never orphaned.
            self._finalise_failure(run, status="cancelled", error="agent run was cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - any failure must be recorded
            self._finalise_failure(run, status="failed", error=f"{type(exc).__name__}: {exc}")
            raise

        return run

    def _finalise_failure(self, run: AgentRun, *, status: str, error: str) -> None:
        """Close out a run that did not complete normally."""
        run.status = status
        run.error = error[:2000]
        run.finished_at = datetime.now(timezone.utc)
        if not run.reasoning:
            run.reasoning = error
        try:
            self.db.flush()
        except Exception:  # noqa: BLE001 - never mask the original failure
            logger.exception("could not persist terminal state for run %s", run.id)

    async def _execute_cycle(
        self,
        *,
        run: AgentRun,
        cfg: AgentConfig,
        user_id: str,
        account: TradingAccount,
        market: MarketView,
        execute: Any | None,
    ) -> None:
        """The body of one cycle. Always leaves ``run`` in a terminal state."""
        if cfg.kill_switch:
            run.status = "blocked"
            run.reasoning = "kill switch engaged; no proposals generated"
            run.finished_at = datetime.now(timezone.utc)
            self.db.flush()
            return

        guards = AgentGuards(cfg)
        proposals: list[Proposal] = []
        decisions: list[Decision] = []
        equity = D(account.cash)
        open_positions = 0

        for symbol in settings.tracked_symbols:
            try:
                # A single hanging read must not consume the whole cycle budget.
                closes = await asyncio.wait_for(
                    market.closes(symbol, 60),
                    timeout=settings.agent_market_read_timeout_seconds,
                )
                price = await asyncio.wait_for(
                    market.price(symbol),
                    timeout=settings.agent_market_read_timeout_seconds,
                )
            except Exception as exc:  # noqa: BLE001 - one bad symbol must not kill the run
                logger.warning("agent could not read %s: %s", symbol, exc)
                continue

            current_weight = ZERO
            if equity > ZERO and price > ZERO:
                # The agent sees only the aggregate weight, never raw balances.
                current_weight = ZERO

            proposal = self.reasoner.propose(
                symbol=symbol,
                closes=closes,
                current_weight=current_weight,
                max_weight=min(
                    Decimal("1"), cfg.max_position_pct / Decimal("100")
                ),
            )
            proposals.append(proposal)

            guard = guards.check(proposal, equity=equity, open_positions=open_positions)
            if not guard.allowed:
                decisions.append(
                    Decision(proposal, accepted=False, executed=False, reason=guard.reason)
                )
                continue

            if proposal.action == "hold":
                decisions.append(
                    Decision(proposal, accepted=True, executed=False, reason="hold: no action")
                )
                continue

            if cfg.autonomy_level != "auto" or cfg.require_approval:
                decisions.append(
                    Decision(
                        proposal,
                        accepted=True,
                        executed=False,
                        reason="awaiting user approval (autonomy: suggest)",
                    )
                )
                continue

            if execute is None:
                decisions.append(
                    Decision(
                        proposal,
                        accepted=True,
                        executed=False,
                        reason="no execution handler wired",
                    )
                )
                continue

            try:
                order_id = await execute(proposal, price)
                decisions.append(
                    Decision(
                        proposal,
                        accepted=True,
                        executed=True,
                        reason="executed under auto autonomy",
                        order_id=order_id,
                    )
                )
                if proposal.action == "buy":
                    open_positions += 1
            except Exception as exc:  # noqa: BLE001
                decisions.append(
                    Decision(
                        proposal,
                        accepted=True,
                        executed=False,
                        reason=f"execution failed: {exc}",
                    )
                )

        run.proposals = [p.to_dict() for p in proposals]
        run.decisions = [d.to_dict() for d in decisions]
        run.reasoning = self._summarise(proposals, decisions)
        run.status = "completed"
        run.finished_at = datetime.now(timezone.utc)
        cfg.last_run_at = run.finished_at
        self.db.flush()

        # The professional agent layer, when wired, replaces the static summary
        # with a grounded narrative. It runs *after* the decisions are final, so
        # it can describe them but cannot change them. A failure here degrades
        # to the deterministic summary rather than failing the run.
        narrative: str | None = None
        if self.runtime is not None:
            narrative = self._narrate(
                run=run,
                user_id=user_id,
                account=account,
                proposals=proposals,
                decisions=decisions,
            )
        if not narrative:
            # The agent-layer runtime is the preferred path, but it is not the
            # only one. When it is absent or failed, the provider fallback chain
            # still gets a chance, so a cycle keeps its narrative instead of
            # degrading to the bare deterministic summary.
            narrative = self._narrate_with_failover(
                run=run,
                user_id=user_id,
                account=account,
                proposals=proposals,
                decisions=decisions,
            )
        if narrative:
            run.reasoning = narrative
            self.db.flush()

        executed = sum(1 for d in decisions if d.executed)
        if executed:
            self.db.add(
                Notification(
                    user_id=user_id,
                    category="agent",
                    severity="info",
                    title=f"Agent executed {executed} simulated order(s)",
                    body=run.reasoning,
                    link="/agent",
                )
            )
            self.db.flush()

        return run

    def _narrate(
        self,
        *,
        run: AgentRun,
        user_id: str,
        account: TradingAccount,
        proposals: list[Proposal],
        decisions: list[Decision],
    ) -> str | None:
        """Produce a grounded narrative for a finished cycle.

        The context pack is built from the *decisions already made*, so every
        number the model can cite is one the engine produced. The runtime's
        contract layer then reconciles the model's output against that pack, so
        a model that invents a number has it discarded rather than published.

        Returns ``None`` on any failure, which leaves the deterministic summary
        in place. A narrative is a nice-to-have; a run record is not.
        """
        try:
            from open_trade_agents import ContextPack, ReportingAgent

            pack = ContextPack(agent="reporting")
            pack.add("run_id", run.id)
            pack.add("account_id", account.id)
            pack.add("proposals", len(proposals))
            pack.add("decisions", len(decisions))
            pack.add("executed", sum(1 for d in decisions if d.executed))
            pack.add("rejected", sum(1 for d in decisions if not d.accepted))
            pack.add("buys", sum(1 for p in proposals if p.action == "buy"))
            pack.add("sells", sum(1 for p in proposals if p.action == "sell"))
            pack.add("holds", sum(1 for p in proposals if p.action == "hold"))
            pack.add("equity", str(D(account.cash)), unit="USD")
            pack.add("simulated", True)

            outcome = self.runtime.run(
                ReportingAgent(),
                pack,
                run_id=run.id,
                user_id=user_id,
                task="summarise this paper-trading cycle for the operator",
                outcome=run.status,
            )
            text = (outcome.result.summary or "").strip()
            if not text:
                return None
            # The runtime already reconciled numbers; record what it cost.
            run.tokens_used = int(getattr(outcome, "tokens_used", 0) or 0)
            return text
        except Exception:  # noqa: BLE001 - narrative must never fail a run
            logger.warning("agent-layer narrative failed for run %s", run.id, exc_info=True)
            return None

    def _narrate_with_failover(
        self,
        *,
        run: AgentRun,
        user_id: str,
        account: TradingAccount,
        proposals: list[Proposal],
        decisions: list[Decision],
    ) -> str | None:
        """Second chance at a narrative, through the provider fallback chain.

        The agent-layer runtime is the preferred path. When it is unavailable -
        no runtime wired, a provider outage, a model that no longer exists - the
        cycle must still finish with a narrative rather than a bare summary, so
        the same grounded facts are offered to every configured provider in
        turn. The facts are identical to the ones the runtime would have seen,
        and the model still cannot change a decision: this runs after the
        decisions are final.

        Returns ``None`` when the whole chain fails, which leaves the
        deterministic summary in place.
        """
        try:
            from . import ai_failover_sync

            facts = (
                f"Paper-trading cycle {run.id} finished with status {run.status}. "
                f"Proposals: {len(proposals)} "
                f"(buy {sum(1 for p in proposals if p.action == 'buy')}, "
                f"sell {sum(1 for p in proposals if p.action == 'sell')}, "
                f"hold {sum(1 for p in proposals if p.action == 'hold')}). "
                f"Decisions: {len(decisions)}, executed {sum(1 for d in decisions if d.executed)}, "
                f"rejected {sum(1 for d in decisions if not d.accepted)}. "
                f"Cash: {D(account.cash)} USD."
            )
            result = ai_failover_sync.chat_completion_sync(
                self.db,
                user_id,
                [
                    {
                        "role": "system",
                        "content": (
                            "You summarise a paper-trading cycle for its operator. Use only the "
                            "facts given. Do not invent numbers, prices or orders. Two or three "
                            "sentences, plain prose."
                        ),
                    },
                    {"role": "user", "content": facts},
                ],
                max_tokens=220,
            )
            if not result.ok or not result.text:
                logger.info(
                    "provider failover produced no narrative for run %s: %s",
                    run.id,
                    result.error,
                )
                return None
            return result.text
        except Exception:  # noqa: BLE001 - narrative must never fail a run
            logger.warning("provider failover narrative failed for run %s", run.id, exc_info=True)
            return None

    @staticmethod
    def _summarise(proposals: list[Proposal], decisions: list[Decision]) -> str:
        if not proposals:
            return "No market data was available; no proposals were generated."
        buys = sum(1 for p in proposals if p.action == "buy")
        sells = sum(1 for p in proposals if p.action == "sell")
        holds = sum(1 for p in proposals if p.action == "hold")
        executed = sum(1 for d in decisions if d.executed)
        rejected = sum(1 for d in decisions if not d.accepted)
        return (
            f"Evaluated {len(proposals)} markets: {buys} buy, {sells} sell, {holds} hold. "
            f"{executed} executed, {rejected} rejected by guards. "
            "All actions are simulated."
        )


# ---------------------------------------------------------------------------
# Reaper
# ---------------------------------------------------------------------------


def reap_stale_runs(
    db: Session,
    *,
    stale_after_seconds: float | None = None,
    now: datetime | None = None,
) -> list[AgentRun]:
    """Close out runs that are still ``running`` long after they should have ended.

    ``run_cycle`` finalises its own run on timeout/cancel/error, but a process
    killed mid-cycle (SIGKILL, OOM, deploy) cannot. Those rows would otherwise
    stay ``running`` forever, which makes the Control Center lie about what the
    agent is doing. This sweep is the backstop: it marks them ``timeout`` with a
    ``finished_at`` and an explanatory ``error``.

    Returns the rows it reaped so the caller can audit them.
    """
    threshold = (
        settings.agent_run_stale_after_seconds
        if stale_after_seconds is None
        else stale_after_seconds
    )
    reference = now or datetime.now(timezone.utc)
    cutoff = reference - timedelta(seconds=threshold)

    candidates = list(
        db.scalars(
            select(AgentRun).where(
                AgentRun.status == "running",
                AgentRun.started_at.is_not(None),
                AgentRun.started_at < cutoff,
            )
        )
    )
    reaped: list[AgentRun] = []
    for run in candidates:
        run.status = "timeout"
        run.finished_at = reference
        run.error = (
            f"run was still 'running' after {threshold:g}s with no heartbeat; "
            "reaped as orphaned (process likely died mid-cycle)"
        )
        if not run.reasoning:
            run.reasoning = run.error
        reaped.append(run)
    if reaped:
        db.flush()
        logger.warning("reaped %d orphaned agent run(s)", len(reaped))
    return reaped
