"""GATE 7 - Agent orchestration tests.

Scope note: the AI Engineer's standalone ``agents/`` package is NOT present in
this deliverable (its artifact URLs 404). Orchestration is therefore tested
where it actually ships: ``apps/api/app/services/agent.py`` and
``apps/api/app/routers/agent.py``.

Covers: proposal validation, guardrails, kill switch, autonomy levels, agent
timeouts / market-read failures, event-queue backoff and dead-lettering, audit
of agent decisions, and the Control Center controls.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from app.services.agent import (
    AgentEventQueue,
    AgentGuards,
    AgentOrchestrator,
    DeterministicReasoner,
    Proposal,
)


# ---------------------------------------------------------------------------
# reasoner determinism
# ---------------------------------------------------------------------------


def test_reasoner_is_deterministic():
    r = DeterministicReasoner()
    closes = [Decimal(100 + i) for i in range(60)]
    a = r.propose(symbol="BTCUSDT", closes=closes, current_weight=Decimal("0"), max_weight=Decimal("0.4"))
    b = r.propose(symbol="BTCUSDT", closes=closes, current_weight=Decimal("0"), max_weight=Decimal("0.4"))
    assert a.to_dict() == b.to_dict()


def test_reasoner_holds_with_insufficient_history():
    r = DeterministicReasoner()
    p = r.propose(symbol="BTCUSDT", closes=[Decimal(100)] * 5, current_weight=Decimal("0"), max_weight=Decimal("0.4"))
    assert p.action == "hold"
    assert p.confidence == 0


def test_reasoner_buys_on_uptrend():
    r = DeterministicReasoner()
    closes = [Decimal(100) * (Decimal("1.01") ** i) for i in range(60)]
    p = r.propose(symbol="BTCUSDT", closes=closes, current_weight=Decimal("0"), max_weight=Decimal("0.4"))
    assert p.action == "buy"
    assert p.target_weight == Decimal("0.4")


def test_reasoner_sells_on_downtrend():
    r = DeterministicReasoner()
    closes = [Decimal(100) * (Decimal("0.99") ** i) for i in range(60)]
    p = r.propose(symbol="BTCUSDT", closes=closes, current_weight=Decimal("0.4"), max_weight=Decimal("0.4"))
    assert p.action == "sell"
    assert p.target_weight == 0


def test_reasoner_holds_on_flat_market():
    r = DeterministicReasoner()
    p = r.propose(symbol="BTCUSDT", closes=[Decimal(100)] * 60, current_weight=Decimal("0"), max_weight=Decimal("0.4"))
    assert p.action == "hold"


def test_reasoner_handles_zero_price_history():
    r = DeterministicReasoner()
    p = r.propose(symbol="BTCUSDT", closes=[Decimal(0)] * 60, current_weight=Decimal("0"), max_weight=Decimal("0.4"))
    assert p.action == "hold"


# ---------------------------------------------------------------------------
# guardrails
# ---------------------------------------------------------------------------


def _proposal(**kw):
    base = dict(
        symbol="BTCUSDT",
        action="buy",
        target_weight=Decimal("0.2"),
        confidence=Decimal("0.8"),
        rationale="test",
    )
    base.update(kw)
    return Proposal(**base)


def test_guard_rejects_unknown_action():
    g = AgentGuards()
    assert not g.check(_proposal(action="short"), equity=Decimal("100"), open_positions=0).allowed


def test_guard_rejects_weight_above_one():
    g = AgentGuards()
    assert not g.check(_proposal(target_weight=Decimal("1.5")), equity=Decimal("100"), open_positions=0).allowed


def test_guard_rejects_negative_weight():
    g = AgentGuards()
    assert not g.check(_proposal(target_weight=Decimal("-0.1")), equity=Decimal("100"), open_positions=0).allowed


def test_guard_rejects_zero_equity():
    g = AgentGuards()
    assert not g.check(_proposal(), equity=Decimal("0"), open_positions=0).allowed


def test_guard_rejects_when_position_cap_reached():
    g = AgentGuards()
    res = g.check(_proposal(), equity=Decimal("100"), open_positions=99)
    assert not res.allowed
    assert "open positions" in res.reason


def test_guard_allows_valid_proposal():
    g = AgentGuards()
    assert g.check(_proposal(), equity=Decimal("100"), open_positions=0).allowed


def test_guard_rejects_when_kill_switch_engaged():
    from app.models import AgentConfig

    cfg = AgentConfig(user_id="u", enabled=True, kill_switch=True, max_position_pct=Decimal("40"))
    g = AgentGuards(cfg)
    res = g.check(_proposal(), equity=Decimal("100"), open_positions=0)
    assert not res.allowed
    assert "kill switch" in res.reason


def test_guard_rejects_disabled_agent():
    from app.models import AgentConfig

    cfg = AgentConfig(user_id="u", enabled=False, kill_switch=False, max_position_pct=Decimal("40"))
    g = AgentGuards(cfg)
    assert not g.check(_proposal(), equity=Decimal("100"), open_positions=0).allowed


def test_guard_rejects_symbol_outside_allowlist():
    from app.models import AgentConfig

    cfg = AgentConfig(
        user_id="u",
        enabled=True,
        kill_switch=False,
        max_position_pct=Decimal("40"),
        allowed_symbols=["ETHUSDT"],
    )
    g = AgentGuards(cfg)
    res = g.check(_proposal(symbol="BTCUSDT"), equity=Decimal("100"), open_positions=0)
    assert not res.allowed
    assert "allowed symbol" in res.reason


def test_guard_rejects_weight_above_per_position_cap():
    from app.models import AgentConfig

    cfg = AgentConfig(user_id="u", enabled=True, kill_switch=False, max_position_pct=Decimal("10"))
    g = AgentGuards(cfg)
    res = g.check(_proposal(target_weight=Decimal("0.5")), equity=Decimal("100"), open_positions=0)
    assert not res.allowed
    assert "cap" in res.reason


# ---------------------------------------------------------------------------
# event queue
# ---------------------------------------------------------------------------


def test_event_queue_enqueue_and_claim(db_engine):
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        q = AgentEventQueue(db, worker_id="w1")
        q.enqueue(user_id="u1", event_type="cycle")
        ev = q.claim_next()
        assert ev is not None
        assert ev.status == "processing"
        assert ev.locked_by == "w1"
        assert ev.attempts == 1
    finally:
        db.close()


def test_event_queue_claim_is_exclusive(db_engine):
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        q = AgentEventQueue(db, worker_id="w1")
        q.enqueue(user_id="u1", event_type="cycle")
        first = q.claim_next()
        second = q.claim_next()
        assert first is not None
        assert second is None, "a claimed event must not be handed to a second worker"
    finally:
        db.close()


def test_event_queue_backoff_then_dead_letter(db_engine):
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        q = AgentEventQueue(db, worker_id="w1")
        ev = q.enqueue(user_id="u1", event_type="cycle")
        ev.max_attempts = 2
        db.flush()

        q.claim_next()
        q.fail(ev, "boom")
        assert ev.status == "queued"
        assert ev.available_at is not None

        # Force it available again and fail a second time -> dead
        from datetime import datetime, timezone

        ev.available_at = datetime.now(timezone.utc)
        db.flush()
        q.claim_next()
        q.fail(ev, "boom again")
        assert ev.status == "dead"
        assert ev.last_error == "boom again"
    finally:
        db.close()


def test_event_queue_stats(db_engine):
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        q = AgentEventQueue(db)
        q.enqueue(user_id="u1", event_type="a")
        q.enqueue(user_id="u1", event_type="b")
        stats = q.stats()
        assert stats["queued"] == 2
    finally:
        db.close()


# ---------------------------------------------------------------------------
# orchestrator: timeouts and market failures
# ---------------------------------------------------------------------------


class _SlowMarket:
    """Every read hangs - simulates an agent timeout."""

    async def price(self, symbol):
        await asyncio.sleep(10)
        return Decimal("100")

    async def closes(self, symbol, limit):
        await asyncio.sleep(10)
        return []


class _BrokenMarket:
    async def price(self, symbol):
        raise RuntimeError("market down")

    async def closes(self, symbol, limit):
        raise RuntimeError("market down")


class _GoodMarket:
    def __init__(self, trend=1.01):
        self.trend = trend

    async def price(self, symbol):
        return Decimal("65000")

    async def closes(self, symbol, limit):
        return [Decimal(100) * (Decimal(str(self.trend)) ** i) for i in range(limit)]


def _account(db, user_id="u1"):
    from app.models import TradingAccount, User
    from app.security import hash_password

    if db.get(User, user_id) is None:
        db.add(
            User(
                id=user_id,
                email=f"{user_id}@qa.local",
                display_name=user_id,
                password_hash=hash_password("qa-password-1"),
                role="trader",
            )
        )
        db.flush()
    a = TradingAccount(
        user_id=user_id,
        initial_capital_php=Decimal("500"),
        initial_capital=Decimal("8.55"),
        cash=Decimal("8.55"),
    )
    db.add(a)
    db.flush()
    return a


def test_orchestrator_survives_market_read_failure(db_engine):
    """One unreadable symbol must not kill the run; it degrades to no proposals."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        acct = _account(db)
        orch = AgentOrchestrator(db)
        run = asyncio.run(
            orch.run_cycle(user_id="u1", account=acct, market=_BrokenMarket(), trigger="manual")
        )
        assert run.status == "completed"
        assert run.proposals == []
        assert "No market data" in run.reasoning
    finally:
        db.close()


def test_orchestrator_times_out_cleanly(db_engine):
    """A hanging market read must be bounded by a timeout, not hang forever."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        acct = _account(db)
        orch = AgentOrchestrator(db)

        async def bounded():
            return await asyncio.wait_for(
                orch.run_cycle(user_id="u1", account=acct, market=_SlowMarket(), trigger="manual"),
                timeout=0.5,
            )

        with pytest.raises(asyncio.TimeoutError):
            asyncio.run(bounded())
        # The run row must not be left in "running" forever.
        from app.models import AgentRun
        from sqlalchemy import select

        runs = list(db.scalars(select(AgentRun)))
        assert runs, "a run row should exist"
        # DEF-03 FIXED: the run is finalised, never left in "running".
        # An outer wait_for cancels the cycle, so the terminal state is
        # "cancelled"; the orchestrator's own deadline yields "timeout". Both
        # are terminal, and both carry finished_at + error.
        assert runs[0].status in {"timeout", "cancelled"}, (
            f"a timed-out run must be finalised, got status={runs[0].status!r}"
        )
        assert runs[0].finished_at is not None
        assert runs[0].error
    finally:
        db.close()


def test_orchestrator_kill_switch_blocks_run(db_engine):
    from app.db import SessionLocal
    from app.models import AgentConfig

    db = SessionLocal()
    try:
        acct = _account(db)
        db.add(AgentConfig(user_id="u1", enabled=True, kill_switch=True, max_position_pct=Decimal("40")))
        db.flush()
        orch = AgentOrchestrator(db)
        run = asyncio.run(
            orch.run_cycle(user_id="u1", account=acct, market=_GoodMarket(), trigger="manual")
        )
        assert run.status == "blocked"
        assert "kill switch" in run.reasoning
        assert run.proposals == []
    finally:
        db.close()


def test_orchestrator_suggest_mode_does_not_execute(db_engine):
    from app.db import SessionLocal
    from app.models import AgentConfig

    db = SessionLocal()
    try:
        acct = _account(db)
        db.add(
            AgentConfig(
                user_id="u1",
                enabled=True,
                kill_switch=False,
                autonomy_level="suggest",
                max_position_pct=Decimal("40"),
                allowed_symbols=["BTCUSDT", "ETHUSDT", "SOLUSDT"],
            )
        )
        db.flush()
        executed = []

        async def execute(proposal, price):
            executed.append(proposal.symbol)
            return "ord-x"

        orch = AgentOrchestrator(db)
        run = asyncio.run(
            orch.run_cycle(
                user_id="u1", account=acct, market=_GoodMarket(), trigger="manual", execute=execute
            )
        )
        assert run.status == "completed"
        assert executed == [], "suggest mode must never execute"
        assert any("approval" in d["reason"] for d in run.decisions)
    finally:
        db.close()


def test_orchestrator_auto_mode_executes_through_handler(db_engine):
    from app.db import SessionLocal
    from app.models import AgentConfig

    db = SessionLocal()
    try:
        acct = _account(db)
        db.add(
            AgentConfig(
                user_id="u1",
                enabled=True,
                kill_switch=False,
                autonomy_level="auto",
                require_approval=False,
                max_position_pct=Decimal("40"),
                allowed_symbols=["BTCUSDT"],
            )
        )
        db.flush()
        executed = []

        async def execute(proposal, price):
            executed.append(proposal.symbol)
            return "ord-x"

        orch = AgentOrchestrator(db)
        run = asyncio.run(
            orch.run_cycle(
                user_id="u1", account=acct, market=_GoodMarket(), trigger="manual", execute=execute
            )
        )
        assert run.status == "completed"
        assert executed, "auto mode with approval off must execute"
        assert any(d["executed"] for d in run.decisions)
    finally:
        db.close()


def test_orchestrator_records_execution_failure_without_crashing(db_engine):
    from app.db import SessionLocal
    from app.models import AgentConfig

    db = SessionLocal()
    try:
        acct = _account(db)
        db.add(
            AgentConfig(
                user_id="u1",
                enabled=True,
                kill_switch=False,
                autonomy_level="auto",
                require_approval=False,
                max_position_pct=Decimal("40"),
                allowed_symbols=["BTCUSDT"],
            )
        )
        db.flush()

        async def execute(proposal, price):
            raise ValueError("insufficient virtual cash")

        orch = AgentOrchestrator(db)
        run = asyncio.run(
            orch.run_cycle(
                user_id="u1", account=acct, market=_GoodMarket(), trigger="manual", execute=execute
            )
        )
        assert run.status == "completed"
        assert any("execution failed" in d["reason"] for d in run.decisions)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Control Center (HTTP)
# ---------------------------------------------------------------------------


def test_agent_config_defaults_to_suggest_and_disabled(client, trader, state_dir):
    r = client.get("/api/v1/agent/config", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["autonomy_level"] == "suggest"
    assert body["enabled"] is False


def test_agent_pause_resume_via_config(client, trader, state_dir):
    h = trader["headers"]
    r = client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    assert r.status_code == 200
    assert r.json()["autonomy_level"] == "paused"

    r = client.patch("/api/v1/agent/config", json={"autonomy_level": "suggest", "enabled": True}, headers=h)
    assert r.status_code == 200
    assert r.json()["enabled"] is True


def test_agent_kill_switch_disables_agent(client, trader, state_dir):
    h = trader["headers"]
    client.patch("/api/v1/agent/config", json={"enabled": True}, headers=h)
    r = client.post("/api/v1/agent/kill-switch?engage=true", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["kill_switch"] is True
    assert body["enabled"] is False


def test_agent_run_creates_audited_run(client, trader, state_dir):
    h = trader["headers"]
    r = client.post("/api/v1/agent/run", headers=h)
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] in ("completed", "blocked")
    assert run["model"] == "deterministic-v1"
    assert run["trading_mode"] == "paper"

    runs = client.get("/api/v1/agent/runs", headers=h).json()
    assert any(x["id"] == run["id"] for x in runs)


def test_agent_run_blocked_when_kill_switch_engaged(client, trader, state_dir):
    h = trader["headers"]
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)
    r = client.post("/api/v1/agent/run", headers=h)
    assert r.status_code == 201
    assert r.json()["status"] == "blocked"


def test_agent_queue_stats_endpoint(client, trader, state_dir):
    r = client.get("/api/v1/agent/queue", headers=trader["headers"])
    assert r.status_code == 200
    assert "queued" in r.json()


def test_agent_events_endpoint(client, trader, state_dir):
    r = client.get("/api/v1/agent/events", headers=trader["headers"])
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_agent_run_requires_account(client, viewer, state_dir):
    """A user with no trading account gets a clean 404, not a 500."""
    r = client.post("/api/v1/agent/run", headers=viewer["headers"])
    assert r.status_code in (403, 404)


def test_agent_config_update_is_audited(client, admin, state_dir):
    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    audit = client.get("/api/v1/audit", headers=h).json()
    assert any(a["action"] == "agent.config.update" for a in audit)
