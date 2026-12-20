"""A replayed deposit must move ``initial_capital`` exactly like ``deposit()``.

``SimulationEngine.deposit`` is deliberately a two-sided operation: it raises
cash *and* raises ``initial_capital``, so a later contribution is not counted as
profit. ``_apply_event`` is the journal-replay half of the same state change and
must therefore apply both sides.

If it only moves cash, a restore that has no usable snapshot (missing or corrupt
- the case ``restore()`` is written to survive) rebuilds a balance of 1500
against an opening capital of 1000, and every return figure derived from that
base is overstated by the size of the deposit.
"""

from open_trade_simulation import RestartSafeStore, SimulationEngine
from open_trade_simulation.money import D


def _engine_with_deposit(tmp_path, capital: str = "1000", deposit: str = "500"):
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D(capital), store=store)
    e.deposit(D(deposit))
    e.persist()
    return store, e


def test_replayed_deposit_moves_initial_capital(tmp_path):
    """Replay from the journal alone must reproduce both cash and capital."""
    store, live = _engine_with_deposit(tmp_path)
    store.snapshot.path.unlink()  # documented recovery path: no usable snapshot

    restored = SimulationEngine.restore(store)

    assert restored.portfolio.cash == live.portfolio.cash == D("1500")
    assert restored.portfolio.initial_capital == live.portfolio.initial_capital == D("1500")


def test_replayed_deposit_leaves_the_ledger_reconciled(tmp_path):
    store, live = _engine_with_deposit(tmp_path)
    store.snapshot.path.unlink()

    restored = SimulationEngine.restore(store)

    # The ledger is the durable record; the restored book must agree with it.
    assert restored.ledger.balance == restored.portfolio.cash
    assert restored.portfolio.initial_capital == live.ledger.balance


def test_no_deposit_is_unaffected(tmp_path):
    """Without a deposit the replay path is unchanged (guard against regressions)."""
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D("1000"), store=store)
    e.persist()
    store.snapshot.path.unlink()

    restored = SimulationEngine.restore(store)

    assert restored.portfolio.cash == D("1000")
    assert restored.portfolio.initial_capital == D("1000")


def test_two_replayed_deposits_accumulate(tmp_path):
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D("1000"), store=store)
    e.deposit(D("250"))
    e.deposit(D("750"))
    e.persist()
    store.snapshot.path.unlink()

    restored = SimulationEngine.restore(store)

    assert restored.portfolio.cash == D("2000")
    assert restored.portfolio.initial_capital == D("2000")
    assert restored.ledger.balance == D("2000")
