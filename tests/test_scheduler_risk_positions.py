"""The scheduled risk sweep must evaluate the real book, not an empty one.

``Scheduler._evaluate_risk`` loads each active account's engine, reads its
positions, prices them, and then calls ``RiskEngine.evaluate``. It used to pass
``positions=[]`` with the comment "engine positions are not ORM rows", which
made the concentration rule and the open-position-count rule evaluate an empty
book on every scheduled sweep.

The consequence is a check that cannot fail: ``position_concentration`` is only
emitted per position, so with no positions it is never emitted at all, and
``max_open_positions`` always observed ``0``. A user could hold a single
position worth 50% of equity against a 40% cap and the scheduled sweep would
record nothing.

These tests pin the call site, not the engine: the engine's own rules are
covered by ``test_risk_hardening.py``. Here we assert that the scheduler hands
the engine the positions it just loaded.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from app.services.risk import RiskEngine


class _FakePosition:
    """The subset of the simulation ``Position`` the risk engine reads."""

    def __init__(self, symbol: str, quantity: Decimal, last_mark: Decimal) -> None:
        self.symbol = symbol
        self.quantity = quantity
        self.last_mark = last_mark

    @property
    def is_open(self) -> bool:
        return self.quantity > Decimal("0")


class _FakePortfolio:
    def __init__(self, positions: list[_FakePosition]) -> None:
        self.positions = {p.symbol: p for p in positions}


class _FakeSnapshot:
    def __init__(self, equity: Decimal) -> None:
        self.equity = equity


class _FakeEngine:
    def __init__(self, positions: list[_FakePosition], equity: Decimal) -> None:
        self.portfolio = _FakePortfolio(positions)
        self._equity = equity

    def snapshot(self, prices: dict[str, Decimal]) -> _FakeSnapshot:
        return _FakeSnapshot(self._equity)


class _FakeAccount:
    def __init__(self, account_id: str = "acct-1") -> None:
        self.id = account_id


class _FakeSession:
    def __init__(self, accounts: list[object]) -> None:
        self._accounts = accounts

    def scalars(self, _stmt):  # noqa: ANN001 - test double
        return list(self._accounts)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


def _run_sweep(monkeypatch, engine: _FakeEngine) -> dict:
    """Run ``Scheduler._evaluate_risk`` against a stubbed account/engine.

    Returns the kwargs the scheduler passed to ``RiskEngine.evaluate``.
    """
    import app.scheduler as scheduler_mod

    captured: dict = {}

    class _CapturingEngine(RiskEngine):
        def evaluate(self, **kwargs):  # noqa: ANN003 - test double
            captured.update(kwargs)
            return super().evaluate(**kwargs)

    monkeypatch.setattr(scheduler_mod, "SessionLocal", lambda: _FakeSession([_FakeAccount()]))
    monkeypatch.setattr(scheduler_mod.trading_svc, "load_engine", lambda _account: engine)
    monkeypatch.setattr(scheduler_mod, "peak_and_day_start", lambda _db, _id: (None, None))
    monkeypatch.setattr(scheduler_mod, "record_checks", lambda _db, _id, _checks: 0)
    monkeypatch.setattr(scheduler_mod, "RiskEngine", _CapturingEngine)

    async def _no_prices(symbols):  # noqa: ANN001 - test double
        return {s: Decimal("10000") for s in symbols}

    sched = scheduler_mod.Scheduler()
    monkeypatch.setattr(sched, "_prices", _no_prices)
    asyncio.run(sched._evaluate_risk())
    return captured


def test_sweep_passes_the_loaded_positions_to_the_engine(monkeypatch):
    """The engine must receive the positions the scheduler just loaded."""
    positions = [
        _FakePosition("BTCUSDT", Decimal("0.5"), Decimal("10000")),
        _FakePosition("ETHUSDT", Decimal("2"), Decimal("1000")),
    ]
    engine = _FakeEngine(positions, equity=Decimal("10000"))

    captured = _run_sweep(monkeypatch, engine)

    assert captured["positions"] == positions, (
        "scheduler passed an empty/incorrect book to RiskEngine.evaluate"
    )


def test_sweep_detects_a_concentration_breach(monkeypatch):
    """A 50%-of-equity position against a 40% cap must be flagged.

    With the old ``positions=[]`` call the concentration rule was never even
    emitted, so this assertion could not hold.
    """
    positions = [_FakePosition("BTCUSDT", Decimal("0.5"), Decimal("10000"))]
    engine = _FakeEngine(positions, equity=Decimal("10000"))

    captured = _run_sweep(monkeypatch, engine)
    checks = RiskEngine(max_position_pct=Decimal("40")).evaluate(**captured)

    concentration = [c for c in checks if c.rule == "position_concentration"]
    assert concentration, "no concentration check emitted for a 50% position"
    assert concentration[0].passed is False
    assert concentration[0].observed == Decimal("50.00")


def test_sweep_counts_open_positions(monkeypatch):
    """The open-position count must reflect the real book."""
    positions = [
        _FakePosition("BTCUSDT", Decimal("0.1"), Decimal("10000")),
        _FakePosition("ETHUSDT", Decimal("1"), Decimal("1000")),
        _FakePosition("SOLUSDT", Decimal("5"), Decimal("100")),
    ]
    engine = _FakeEngine(positions, equity=Decimal("100000"))

    captured = _run_sweep(monkeypatch, engine)
    checks = RiskEngine(max_open_positions=2).evaluate(**captured)

    count = [c for c in checks if c.rule == "max_open_positions"]
    assert count, "no open-position check emitted"
    assert count[0].observed == Decimal("3")
    assert count[0].passed is False
