import json
from decimal import Decimal

from open_trade_simulation import RestartSafeStore, Side, SimulationEngine
from open_trade_simulation.money import D


def test_snapshot_roundtrip(tmp_path):
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D("1000"), store=store)
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.persist()

    restored = SimulationEngine.restore(store)
    assert restored.portfolio.cash == e.portfolio.cash
    assert restored.portfolio.position("BTCUSDT").quantity == D("0.01")
    assert len(restored.fills) == 1
    assert restored.ledger.balance == e.portfolio.cash


def test_journal_replay_recovers_unflushed_fill(tmp_path):
    """A fill journalled but not snapshotted must survive a restart."""
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D("1000"), store=store)
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.persist()
    # Second fill happens, journal written, but the process dies before persist().
    e.submit_order(symbol="ETHUSDT", side=Side.BUY, quantity="0.1", reference_price="2000")

    restored = SimulationEngine.restore(store)
    assert restored.portfolio.position("ETHUSDT").quantity == D("0.1")
    assert len(restored.fills) == 2


def test_corrupt_snapshot_falls_back_to_journal(tmp_path):
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D("1000"), store=store)
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.persist()
    store.snapshot.path.write_text("{not valid json")
    restored = SimulationEngine.restore(store)
    # No snapshot -> fresh engine; journal replay still applies the fill.
    assert len(restored.fills) == 1


def test_torn_journal_line_is_skipped(tmp_path):
    store = RestartSafeStore(tmp_path, name="acct")
    e = SimulationEngine(initial_capital=D("1000"), store=store)
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.persist()
    with store.journal.path.open("a") as fh:
        fh.write('{"kind": "fill", "trunc')
    restored = SimulationEngine.restore(store)
    assert len(restored.fills) == 1


def test_snapshot_is_atomic(tmp_path):
    store = RestartSafeStore(tmp_path, name="acct")
    store.save({"a": 1})
    store.save({"a": 2})
    assert json.loads(store.snapshot.path.read_text())["a"] == 2
    assert not list(tmp_path.glob(".snapshot-*.tmp"))
