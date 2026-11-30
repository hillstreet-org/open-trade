"""Regression: a journal replay must not let the engine reuse sequence numbers.

Before the fix, ``_apply_event`` replayed events without advancing ``_seq``.
After a snapshot-less restore the counter sat at 0 while the journal held
seq 1..N, so the next ``_journal`` wrote seq 1 again. The following restore
then replayed that event a second time: duplicate fills and double-counted
cash. These tests pin the counter to the journal.
"""

from decimal import Decimal

from open_trade_simulation import RestartSafeStore, Side, SimulationEngine


def _store(tmp_path):
    return RestartSafeStore(tmp_path / "accounts", name="acct1")


def _drop_snapshot(tmp_path):
    for p in (tmp_path / "accounts").rglob("*"):
        if p.is_file() and "snapshot" in p.name:
            p.unlink()


def test_replay_advances_seq_to_journal_tail(tmp_path):
    store = _store(tmp_path)
    e = SimulationEngine(initial_capital=Decimal("1000"), store=store, account_id="acct1")
    e.persist()
    e.submit_order(
        symbol="BTCUSDT", side=Side.BUY, quantity=Decimal("1"), reference_price=Decimal("100")
    )
    e.persist()
    assert e._seq == 2

    _drop_snapshot(tmp_path)
    restored = SimulationEngine.restore(_store(tmp_path), account_id="acct1")

    assert restored._seq == 2, "replay must leave _seq at the journal tail"
    assert len(restored.fills) == 1


def test_new_event_after_replay_is_not_replayed_twice(tmp_path):
    store = _store(tmp_path)
    e = SimulationEngine(initial_capital=Decimal("1000"), store=store, account_id="acct1")
    e.persist()
    e.submit_order(
        symbol="BTCUSDT", side=Side.BUY, quantity=Decimal("1"), reference_price=Decimal("100")
    )
    e.persist()

    _drop_snapshot(tmp_path)
    restored = SimulationEngine.restore(_store(tmp_path), account_id="acct1")
    restored.submit_order(
        symbol="BTCUSDT", side=Side.SELL, quantity=Decimal("1"), reference_price=Decimal("110")
    )
    restored.persist()

    # A third restore must see exactly the two real fills, not a duplicate.
    again = SimulationEngine.restore(_store(tmp_path), account_id="acct1")
    assert len(again.fills) == 2
    assert len(again.trades) == 1
    # 1000 - (100 + 0.10 fee + slippage) + (110 - fee - slippage)
    assert again.portfolio.cash == Decimal("1009.75")
