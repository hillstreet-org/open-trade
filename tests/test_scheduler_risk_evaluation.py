"""The scheduled risk pass must evaluate the *real* book.

Regression test for a silent gap in ``Scheduler._evaluate_risk``.

The scheduler loaded the account's engine, built ``positions`` from it, and then
called ``RiskEngine.evaluate(positions=[])``. Two of the five rules read the
position list (``position_concentration`` and ``cash_buffer``), so on the
scheduled path they could never fire: a book that was 100% in one symbol raised
no ``RiskEvent`` at all, while the same book viewed through ``GET /risk/summary``
(which passes the positions) did. The dashboard therefore showed a clean risk
history for an account that was in breach.

These tests drive the scheduler method itself rather than the engine, because
the defect lived in the wiring between the two.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import RiskEvent, TradingAccount
from app.scheduler import Scheduler
from app.services import trading as trading_svc


def _run(coro):
    """Run a scheduler coroutine without needing a running event loop."""
    return asyncio.run(coro)


def _account(db, user_id: str) -> TradingAccount:
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user_id, TradingAccount.is_active.is_(True)
        )
    )
    assert account is not None, "the trader fixture must create an active account"
    return account


def _buy_most_of_the_book(account: TradingAccount, symbol: str = "BTCUSDT") -> None:
    """Put nearly all of the account's equity into one symbol.

    The default position cap is 40% of equity, so a single position worth ~99%
    of the book is unambiguously over the limit.
    """
    engine = trading_svc.load_engine(account)
    price = Decimal("65000")
    equity = engine.snapshot({symbol: price}).equity
    # Leave a sliver of cash so the order is affordable after fees/slippage.
    quantity = (equity * Decimal("0.99")) / price
    engine.submit_order(
        symbol=symbol,
        side="buy",
        quantity=quantity,
        order_type="market",
        reference_price=price,
    )
    engine.persist()


def test_scheduled_risk_pass_records_a_concentration_breach(client, trader, state_dir):
    """A concentrated book must raise a position_concentration RiskEvent."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        account = _account(db, trader["user"]["id"])
        _buy_most_of_the_book(account)

        _run(Scheduler()._evaluate_risk())

        rules = set(
            db.scalars(
                select(RiskEvent.rule).where(RiskEvent.account_id == account.id)
            ).all()
        )
    finally:
        db.close()

    assert "position_concentration" in rules, (
        "the scheduled risk pass skipped the position-based rules; "
        f"recorded rules were {sorted(rules)}"
    )


def test_scheduled_risk_pass_records_a_cash_buffer_warning(client, trader, state_dir):
    """A fully invested book must raise the cash_buffer warning."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        account = _account(db, trader["user"]["id"])
        _buy_most_of_the_book(account)

        _run(Scheduler()._evaluate_risk())

        rules = set(
            db.scalars(
                select(RiskEvent.rule).where(RiskEvent.account_id == account.id)
            ).all()
        )
    finally:
        db.close()

    assert "cash_buffer" in rules, (
        "the scheduled risk pass skipped the cash-buffer rule; "
        f"recorded rules were {sorted(rules)}"
    )


def test_scheduled_risk_pass_stays_quiet_for_a_flat_account(client, trader, state_dir):
    """A brand-new, all-cash account must not raise a breach.

    This is the other half of the contract: the fix must not turn every
    scheduled tick into a stream of false positives.
    """
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        account = _account(db, trader["user"]["id"])

        _run(Scheduler()._evaluate_risk())

        events = list(
            db.scalars(
                select(RiskEvent).where(RiskEvent.account_id == account.id)
            ).all()
        )
    finally:
        db.close()

    assert events == [], f"a flat account should raise no risk events, got {events}"
