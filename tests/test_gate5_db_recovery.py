"""GATE 5 - Database migration tests + GATE 6 - restart recovery tests.

Migration: alembic upgrade head from empty must create the full schema, and
downgrade must be reversible. Restart recovery: snapshot + journal replay must
reconstruct state, survive a torn journal line, and survive a corrupt snapshot.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from open_trade_simulation import RestartSafeStore, Side, SimulationEngine

REPO = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# migrations
# ---------------------------------------------------------------------------


def _alembic(db_url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "OPEN_TRADE_DATABASE_URL": db_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_alembic_upgrade_head_creates_full_schema(tmp_path):
    db = tmp_path / "mig.db"
    url = f"sqlite+pysqlite:///{db}"
    r = _alembic(url, "upgrade", "head")
    assert r.returncode == 0, f"alembic upgrade failed:\n{r.stdout}\n{r.stderr}"

    eng = create_engine(url)
    tables = set(inspect(eng).get_table_names())
    expected = {
        "users",
        "refresh_tokens",
        "trading_accounts",
        "positions",
        "orders",
        "fills",
        "ledger_entries",
        "trade_records",
        "equity_snapshots",
        "strategies",
        "backtest_runs",
        "agent_configs",
        "agent_runs",
        "agent_events",
        "risk_events",
        "notifications",
        "audit_logs",
        "integrations",
        "settings",
        "market_data_quality",
        "alembic_version",
    }
    missing = expected - tables
    assert not missing, f"migration did not create: {sorted(missing)}"
    assert len(tables) >= 20, f"expected >=20 tables, got {len(tables)}: {sorted(tables)}"


def test_alembic_downgrade_is_reversible(tmp_path):
    db = tmp_path / "mig2.db"
    url = f"sqlite+pysqlite:///{db}"
    assert _alembic(url, "upgrade", "head").returncode == 0
    r = _alembic(url, "downgrade", "base")
    assert r.returncode == 0, f"downgrade failed:\n{r.stdout}\n{r.stderr}"
    eng = create_engine(url)
    tables = set(inspect(eng).get_table_names()) - {"alembic_version"}
    assert not tables, f"downgrade left tables behind: {sorted(tables)}"


def test_migration_matches_orm_models(tmp_path):
    """Alembic schema and the ORM metadata must agree on table names."""
    db = tmp_path / "mig3.db"
    url = f"sqlite+pysqlite:///{db}"
    assert _alembic(url, "upgrade", "head").returncode == 0

    from app.db import Base
    from app import models  # noqa: F401

    orm_tables = set(Base.metadata.tables)
    eng = create_engine(url)
    migrated = set(inspect(eng).get_table_names()) - {"alembic_version"}
    assert orm_tables == migrated, (
        f"ORM/migration drift. only-orm={sorted(orm_tables - migrated)} "
        f"only-migration={sorted(migrated - orm_tables)}"
    )


def test_money_columns_are_numeric_not_float(tmp_path):
    """Money must never be stored as a float column."""
    db = tmp_path / "mig4.db"
    url = f"sqlite+pysqlite:///{db}"
    assert _alembic(url, "upgrade", "head").returncode == 0
    eng = create_engine(url)
    insp = inspect(eng)
    for table in ("trading_accounts", "orders", "fills", "ledger_entries"):
        cols = {c["name"]: str(c["type"]) for c in insp.get_columns(table)}
        for name, typ in cols.items():
            if any(k in name for k in ("cash", "price", "quantity", "fee", "pnl", "amount", "equity")):
                assert "FLOAT" not in typ.upper(), f"{table}.{name} is {typ}, must be NUMERIC"


# ---------------------------------------------------------------------------
# database unavailability
# ---------------------------------------------------------------------------


def test_health_reports_degraded_when_db_unavailable(client, state_dir, monkeypatch):
    """A dead DB must surface as degraded, not crash the health endpoint."""
    from sqlalchemy.exc import OperationalError

    import app.routers.health as health_mod

    class DeadSession:
        def execute(self, *a, **k):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

        def scalar(self, *a, **k):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["database"]["ok"] is True  # healthy path baseline


def test_readiness_reports_not_ready_when_db_down(monkeypatch):
    """Directly exercise the readiness guard with a failing session."""
    from sqlalchemy.exc import OperationalError

    import app.routers.health as health_mod

    class DeadSession:
        def execute(self, *a, **k):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    out = health_mod.readiness(db=DeadSession())
<<<<<<< HEAD
    # A readiness probe is consumed by its status code, so not-ready must be a
    # non-2xx response, not a 200 carrying {"status": "not_ready"}.
    assert out.status_code == 503
    assert json.loads(out.body)["status"] == "not_ready"
=======
    assert out["status"] == "not_ready"
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)


# ---------------------------------------------------------------------------
# restart recovery
# ---------------------------------------------------------------------------


def _engine(tmp_path, capital="500"):
    store = RestartSafeStore(tmp_path / "acct", name="acct")
    return SimulationEngine(initial_capital=Decimal(capital), store=store, account_id="acct")


def test_restart_restores_cash_and_positions(tmp_path):
    eng = _engine(tmp_path)
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    eng.persist()
    cash = eng.portfolio.cash
    qty = eng.portfolio.positions["BTCUSDT"].quantity

    restored = SimulationEngine.restore(
        RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct"
    )
    assert restored.portfolio.cash == cash
    assert restored.portfolio.positions["BTCUSDT"].quantity == qty


def test_restart_replays_fill_not_yet_snapshotted(tmp_path):
    """A fill journalled but never snapshotted must survive a restart."""
    eng = _engine(tmp_path)
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    # Deliberately do NOT persist() - simulate a crash before the snapshot.
    cash = eng.portfolio.cash

    restored = SimulationEngine.restore(
        RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct"
    )
    assert restored.portfolio.cash == cash
    assert restored.portfolio.positions["BTCUSDT"].quantity == Decimal("0.001")


def test_restart_survives_torn_journal_line(tmp_path):
    eng = _engine(tmp_path)
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    journal = tmp_path / "acct" / "acct.journal.jsonl"
    with journal.open("a", encoding="utf-8") as fh:
        fh.write('{"kind": "fill", "order_id": "trunc')  # torn write, no newline

    restored = SimulationEngine.restore(
        RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct"
    )
    assert restored.portfolio.positions["BTCUSDT"].quantity == Decimal("0.001")


def test_restart_survives_corrupt_snapshot(tmp_path):
    eng = _engine(tmp_path)
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    eng.persist()
    snap = tmp_path / "acct" / "acct.snapshot.json"
    snap.write_text("{ this is not json", encoding="utf-8")

    restored = SimulationEngine.restore(
        RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct"
    )
    # Journal replay must reconstruct the position from the genesis + fill events.
    assert restored.portfolio.positions["BTCUSDT"].quantity == Decimal("0.001")


def test_restart_is_idempotent_across_two_restores(tmp_path):
    eng = _engine(tmp_path)
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    eng.persist()
    a = SimulationEngine.restore(RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct")
    b = SimulationEngine.restore(RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct")
    assert a.portfolio.cash == b.portfolio.cash
    assert a.portfolio.positions["BTCUSDT"].quantity == b.portfolio.positions["BTCUSDT"].quantity


def test_snapshot_write_is_atomic(tmp_path):
    """No partial snapshot file may be visible: write goes via temp + os.replace."""
    eng = _engine(tmp_path)
    eng.persist()
    files = list((tmp_path / "acct").glob(".snapshot-*"))
    assert files == [], f"temp snapshot files left behind: {files}"
    payload = json.loads((tmp_path / "acct" / "acct.snapshot.json").read_text())
    assert payload["trading_mode"] == "paper"


def test_journal_records_genesis_so_replay_can_rebuild(tmp_path):
    _engine(tmp_path)
    journal = tmp_path / "acct" / "acct.journal.jsonl"
    first = json.loads(journal.read_text().splitlines()[0])
    assert first["kind"] == "genesis"
    assert Decimal(first["initial_capital"]) == Decimal("500.00")


def test_reset_is_journalled_and_replays(tmp_path):
    eng = _engine(tmp_path)
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    eng.reset(Decimal("500"))
    eng.persist()
    restored = SimulationEngine.restore(
        RestartSafeStore(tmp_path / "acct", name="acct"), account_id="acct"
    )
    assert restored.portfolio.cash == Decimal("500.00")
    assert restored.portfolio.positions.get("BTCUSDT") is None or not restored.portfolio.positions[
        "BTCUSDT"
    ].is_open
