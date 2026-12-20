"""Regression tests for the five defects fixed in this release.

Each test fails on the pre-fix code and passes after. They are the durable
evidence that the defects cannot silently return.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

# ---------------------------------------------------------------------------
# DEF-1: get_price must raise, never return a synthetic offline price
# ---------------------------------------------------------------------------


def _raise_api_error(*_a, **_kw):
    from open_trade_market_data import BinanceAPIError

    raise BinanceAPIError(503, -1001, "upstream is dead")


@pytest.mark.asyncio
async def test_def1_get_price_raises_when_upstream_dead():
    from open_trade_market_data import MarketConfig, MarketDataService, MarketDataUnavailable

    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.ticker_24h = _raise_api_error
    svc.rest.klines = _raise_api_error
    with pytest.raises(MarketDataUnavailable):
        await svc.get_price("BTCUSDT")


@pytest.mark.asyncio
async def test_def1_get_price_never_returns_offline_reference():
    """Even after the offline feed has populated the ticker cache, get_price refuses."""
    from open_trade_market_data import MarketConfig, MarketDataService, MarketDataUnavailable

    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.ticker_24h = _raise_api_error
    svc.rest.klines = _raise_api_error
    # Populate the cache with the synthetic feed, as the dashboard would.
    tickers = await svc.get_tickers(["BTCUSDT"])
    assert tickers[0].source == "offline-reference"
    with pytest.raises(MarketDataUnavailable):
        await svc.get_price("BTCUSDT")


@pytest.mark.asyncio
async def test_def1_offline_feed_still_available_and_labelled():
    """The dashboard path must keep working - it is only the price path that is strict."""
    from open_trade_market_data import MarketConfig, MarketDataService
    from open_trade_market_data.models import DegradationLevel

    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.ticker_24h = _raise_api_error
    tickers = await svc.get_tickers(["BTCUSDT"])
    assert tickers and all(t.source == "offline-reference" for t in tickers)
    status = svc.status()
    assert status.level is DegradationLevel.STALE
    assert "not live" in status.message.lower()


@pytest.mark.asyncio
async def test_def1_order_returns_503_when_no_price(client, trader, fake_market):
    """The 503 guard in routers/portfolio.py is now reachable."""
    fake_market.fail = True
    r = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00002"},
        headers=trader["headers"],
    )
    assert r.status_code == 503, r.text
    assert "no price" in r.json()["detail"].lower()


# ---------------------------------------------------------------------------
# DEF-2: persist_new_fills must be idempotent across a tz round trip
# ---------------------------------------------------------------------------


def test_def2_canonical_ts_normalises_tz_aware_and_naive():
    from app.services.trading import _canonical_ts

    aware = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    naive = datetime(2026, 1, 1, 12, 0, 0)
    assert _canonical_ts(aware) == _canonical_ts(naive)


def test_def2_canonical_ts_converts_other_offsets_to_utc():
    from app.services.trading import _canonical_ts

    plus8 = datetime(2026, 1, 1, 20, 0, 0, tzinfo=timezone(timedelta(hours=8)))
    utc = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert _canonical_ts(plus8) == _canonical_ts(utc)


def test_def2_duplicate_submit_creates_exactly_one_fill_row(client, trader, state_dir):
    payload = {
        "symbol": "BTCUSDT",
        "side": "buy",
        "quantity": "0.00002",
        "client_order_id": "reg-dup-001",
    }
    r1 = client.post("/api/v1/portfolio/orders", json=payload, headers=trader["headers"])
    assert r1.status_code == 201, r1.text
    r2 = client.post("/api/v1/portfolio/orders", json=payload, headers=trader["headers"])
    assert r2.status_code == 201
    assert r2.json()["id"] == r1.json()["id"]

    fills = client.get("/api/v1/portfolio/fills", headers=trader["headers"]).json()
    assert len(fills) == 1, f"expected 1 fill, got {len(fills)}"

    orders = client.get("/api/v1/portfolio/orders", headers=trader["headers"]).json()
    assert len(orders) == 1


def test_def2_repeated_reconcile_does_not_duplicate_fills(client, trader, state_dir):
    """Reconciling the same engine state repeatedly must not add rows."""
    from app.db import SessionLocal
    from app.models import TradingAccount
    from app.services import trading as trading_svc
    from sqlalchemy import select

    client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00002"},
        headers=trader["headers"],
    )
    db = SessionLocal()
    try:
        account = db.scalar(
            select(TradingAccount).where(TradingAccount.user_id == trader["user"]["id"])
        )
        engine = trading_svc.load_engine(account)
        for _ in range(3):
            trading_svc.reconcile(db, account, engine)
        db.commit()
        fills = client.get("/api/v1/portfolio/fills", headers=trader["headers"]).json()
        assert len(fills) == 1, f"reconcile duplicated fills: {len(fills)}"
    finally:
        db.close()


# ---------------------------------------------------------------------------
# DEF-3: a timed-out run must not be left in status="running"
# ---------------------------------------------------------------------------


class _SlowMarket:
    async def price(self, symbol):
        await asyncio.sleep(10)
        return Decimal("100")

    async def closes(self, symbol, limit):
        await asyncio.sleep(10)
        return []


def _make_account(db, user_id="u1"):
    from app.models import TradingAccount, User
    from app.security import hash_password

    if db.get(User, user_id) is None:
        db.add(
            User(
                id=user_id,
                email=f"{user_id}@reg.local",
                display_name=user_id,
                password_hash=hash_password("reg-password-1"),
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


def test_def3_timed_out_run_is_finalised_not_left_running(db_engine, monkeypatch):
    from app.config import settings
    from app.db import SessionLocal
    from app.models import AgentRun
    from app.services.agent import AgentOrchestrator
    from sqlalchemy import select

    # A short cycle deadline so the test is fast.
    monkeypatch.setattr(settings, "agent_run_timeout_seconds", 0.3)
    monkeypatch.setattr(settings, "agent_market_read_timeout_seconds", 0.2)

    db = SessionLocal()
    try:
        acct = _make_account(db)
        orch = AgentOrchestrator(db)
        with pytest.raises(asyncio.TimeoutError):
            asyncio.run(
                orch.run_cycle(user_id="u1", account=acct, market=_SlowMarket(), trigger="manual")
            )
        runs = list(db.scalars(select(AgentRun)))
        assert runs, "a run row should exist"
        run = runs[0]
        assert run.status == "timeout", f"run left in status={run.status!r}"
        assert run.finished_at is not None, "timed-out run has no finished_at"
        assert run.error, "timed-out run has no error"
    finally:
        db.close()


def test_def3_reaper_closes_orphaned_runs(db_engine):
    from app.db import SessionLocal
    from app.models import AgentRun
    from app.services.agent import reap_stale_runs
    from sqlalchemy import select

    db = SessionLocal()
    try:
        acct = _make_account(db, "u2")
        stale = AgentRun(
            user_id="u2",
            account_id=acct.id,
            status="running",
            trigger="scheduled",
            started_at=datetime.now(timezone.utc) - timedelta(hours=2),
        )
        fresh = AgentRun(
            user_id="u2",
            account_id=acct.id,
            status="running",
            trigger="scheduled",
            started_at=datetime.now(timezone.utc),
        )
        db.add_all([stale, fresh])
        db.flush()

        reaped = reap_stale_runs(db, stale_after_seconds=300)
        assert [r.id for r in reaped] == [stale.id]
        assert stale.status == "timeout"
        assert stale.finished_at is not None
        assert stale.error
        # A run that is genuinely still in flight must be left alone.
        assert fresh.status == "running"
    finally:
        db.close()


def test_def3_reaper_is_idempotent(db_engine):
    from app.db import SessionLocal
    from app.models import AgentRun
    from app.services.agent import reap_stale_runs

    db = SessionLocal()
    try:
        acct = _make_account(db, "u3")
        db.add(
            AgentRun(
                user_id="u3",
                account_id=acct.id,
                status="running",
                trigger="scheduled",
                started_at=datetime.now(timezone.utc) - timedelta(hours=2),
            )
        )
        db.flush()
        assert len(reap_stale_runs(db, stale_after_seconds=300)) == 1
        assert reap_stale_runs(db, stale_after_seconds=300) == []
    finally:
        db.close()


# ---------------------------------------------------------------------------
# DEF-4: the audit chain must verify on an untouched database
# ---------------------------------------------------------------------------


def test_def4_audit_chain_verifies_on_clean_chain(client, admin, state_dir):
    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)
    r = client.get("/api/v1/audit/verify", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["checked"] >= 2, "audit rows were not written"
    assert body["valid"] is True, f"clean chain reported broken: {body}"
    assert body["broken_at"] is None


def test_def4_audit_chain_detects_tampering(client, admin, state_dir):
    from app.db import SessionLocal
    from app.models import AuditLog

    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)

    db = SessionLocal()
    try:
        row = db.query(AuditLog).order_by(AuditLog.seq.asc()).first()
        row.action = "tampered.action"
        db.commit()
    finally:
        db.close()

    body = client.get("/api/v1/audit/verify", headers=h).json()
    assert body["valid"] is False, "tampering was NOT detected"
    assert body["broken_at"] is not None


def test_def4_audit_chain_detects_deleted_row(client, admin, state_dir):
    from app.db import SessionLocal
    from app.models import AuditLog

    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)

    db = SessionLocal()
    try:
        row = db.query(AuditLog).order_by(AuditLog.seq.asc()).first()
        db.delete(row)
        db.commit()
    finally:
        db.close()

    body = client.get("/api/v1/audit/verify", headers=h).json()
    assert body["valid"] is False, "a deleted row was NOT detected"


def test_def4_canonical_ts_is_round_trip_stable():
    from app.audit import _canonical_ts

    aware = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc)
    naive = datetime(2026, 1, 1, 12, 0, 0, 123456)
    assert _canonical_ts(aware) == _canonical_ts(naive)
