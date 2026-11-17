"""Every ledger entry must point at the order that actually caused it.

The simulation engine mints its own order ids (``ord-<hex>``) while the ORM
mints ``ord_<hex>``. ``persist_ledger`` used to copy the engine's id straight
into ``ledger_entries.reference``, so *every* trade produced a dangling
pointer: the cash movement could not be joined back to its order, and an
auditor could not answer "why did the balance change?".

These tests pin the join on both sides of the boundary.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import LedgerEntry as LedgerRow
from app.models import Order as OrderRow
from app.models import TradingAccount
from app.services import trading
from open_trade_simulation.engine import SimulationEngine


def _engine_with_one_buy() -> SimulationEngine:
    engine = SimulationEngine(initial_capital=Decimal("1000"))
    engine.submit_order(
        symbol="BTCUSDT",
        side="buy",
        quantity=Decimal("0.01"),
        reference_price=Decimal("60000"),
        client_order_id="ot-test-buy-1",
    )
    return engine


@pytest.fixture()
def account(db_engine):
    """A persisted trading account to hang orders and ledger rows off."""
    from app.models import User
    from app.security import hash_password

    db = SessionLocal()
    try:
        user = User(
            id="usr_ledger_test",
            email="ledger-test@example.com",
            password_hash=hash_password("ledger-test-password-1"),
            role="trader",
            is_active=True,
        )
        db.add(user)
        db.flush()
        acct = TradingAccount(
            user_id=user.id,
            name="Paper Account",
            base_currency="USDT",
            display_currency="PHP",
            initial_capital_php=Decimal("500"),
            initial_capital=Decimal("8.55"),
            funding_fx_rate=Decimal("58.5"),
            cash=Decimal("8.55"),
            is_active=True,
            simulated=True,
        )
        db.add(acct)
        db.commit()
        db.refresh(acct)
        yield acct
    finally:
        db.close()


def test_engine_order_ids_are_not_orm_ids():
    """Guard the premise: the two id schemes really do differ.

    If this ever stops being true the translation becomes a no-op, and the
    test that follows would pass for the wrong reason.
    """
    engine = _engine_with_one_buy()
    engine_id = next(iter(engine.orders))
    assert engine_id.startswith("ord-"), engine_id
    assert not engine_id.startswith("ord_"), engine_id


def test_ledger_reference_resolves_to_a_real_order_row(account):
    """The ledger's reference must be a primary key in ``orders``."""
    engine = _engine_with_one_buy()
    db = SessionLocal()
    try:
        for order in engine.orders.values():
            trading.persist_order(db, account, order, source="auto")
        trading.persist_ledger(db, account, engine)
        db.commit()

        entries = list(
            db.scalars(
                select(LedgerRow).where(
                    LedgerRow.account_id == account.id,
                    LedgerRow.entry_type == "trade_buy",
                )
            )
        )
        assert entries, "the buy produced no ledger entry"

        for entry in entries:
            assert entry.reference, "a trade ledger entry must carry a reference"
            order = db.scalar(select(OrderRow).where(OrderRow.id == entry.reference))
            assert order is not None, (
                f"ledger reference {entry.reference!r} does not exist in orders -- "
                "the cash movement has no traceable cause"
            )
            assert order.account_id == account.id
            assert order.symbol == entry.symbol
    finally:
        db.close()


def test_ledger_reference_is_not_the_raw_engine_id(account):
    """Explicitly reject the old behaviour: the engine id must not leak through."""
    engine = _engine_with_one_buy()
    db = SessionLocal()
    try:
        for order in engine.orders.values():
            trading.persist_order(db, account, order, source="auto")
        trading.persist_ledger(db, account, engine)
        db.commit()

        engine_ids = set(engine.orders)
        refs = {
            e.reference
            for e in db.scalars(select(LedgerRow).where(LedgerRow.account_id == account.id))
            if e.reference
        }
        leaked = refs & engine_ids
        assert not leaked, f"engine order ids leaked into ledger references: {leaked}"
    finally:
        db.close()


def test_non_order_references_pass_through_unchanged(account):
    """A deposit has no order behind it; its reference must not be rewritten."""
    engine = SimulationEngine(initial_capital=Decimal("500"))
    db = SessionLocal()
    try:
        trading.persist_ledger(db, account, engine)
        db.commit()

        deposits = list(
            db.scalars(
                select(LedgerRow).where(
                    LedgerRow.account_id == account.id,
                    LedgerRow.entry_type == "deposit",
                )
            )
        )
        assert deposits
        for entry in deposits:
            assert entry.reference is None
    finally:
        db.close()
