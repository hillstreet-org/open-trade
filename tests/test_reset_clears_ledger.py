"""A portfolio reset must start the account over, not just its positions.

``POST /portfolio/reset`` used to delete only the ``positions`` rows. The
previous run's orders, fills and ledger lines stayed in the database, and
because the ledger is append-only and ``persist_ledger`` skips any entry whose
``seq`` is not above the highest one already stored, the fresh opening deposit
was silently dropped. The account then reported the old run's cash movements
against a reset balance.

These tests pin the contract: after a reset the account has exactly one ledger
line (the opening deposit), no fills, no orders and no positions, and the
ledger balance agrees with the account's cash.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Fill as FillRow
from app.models import LedgerEntry as LedgerRow
from app.models import Order as OrderRow
from app.models import Position as PositionRow
from app.models import TradingAccount
from conftest import auth_headers, register


@pytest.fixture()
def funded(client, state_dir):
    """A trader with enough capital for a real order to clear the risk gate.

    The default registration funds 500 PHP (~8.55 USDT), which is far below the
    notional of even a 0.01 BTC order, so the pre-trade gate would reject it.
    """
    email, password = "reset-qa@example.com", "correct-horse-9"
    data = register(client, email, password, initial_capital_php="1000000")
    return {
        "token": data["access_token"],
        "user": data["user"],
        "headers": auth_headers(data["access_token"]),
        "email": email,
        "password": password,
    }


def _rows(model, account_id: str) -> list:
    db = SessionLocal()
    try:
        return list(db.scalars(select(model).where(model.account_id == account_id)))
    finally:
        db.close()


def _account_id_for(user_id: str) -> str:
    db = SessionLocal()
    try:
        account = db.scalar(
            select(TradingAccount).where(TradingAccount.user_id == user_id)
        )
        assert account is not None, "registration did not create a trading account"
        return account.id
    finally:
        db.close()


def test_reset_clears_orders_fills_and_ledger(client, funded):
    """After a trade and a reset, only the opening deposit remains."""
    headers = funded["headers"]

    buy = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.01"},
        headers=headers,
    )
    assert buy.status_code == 201, buy.text

    account_id = _account_id_for(funded["user"]["id"])
    assert _rows(OrderRow, account_id), "the buy produced no order row"
    assert _rows(FillRow, account_id), "the buy produced no fill row"
    assert len(_rows(LedgerRow, account_id)) > 1, "the buy produced no ledger lines"

    reset = client.post("/api/v1/portfolio/reset", headers=headers)
    assert reset.status_code == 200, reset.text

    assert _rows(OrderRow, account_id) == [], "orders survived the reset"
    assert _rows(FillRow, account_id) == [], "fills survived the reset"
    assert _rows(PositionRow, account_id) == [], "positions survived the reset"

    ledger = _rows(LedgerRow, account_id)
    assert len(ledger) == 1, f"expected only the opening deposit, got {len(ledger)} lines"
    assert ledger[0].entry_type == "deposit"
    assert ledger[0].seq == 1


def test_reset_ledger_balance_matches_account_cash(client, funded):
    """The surviving ledger line must agree with the reset cash balance."""
    headers = funded["headers"]

    buy = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.01"},
        headers=headers,
    )
    assert buy.status_code == 201, buy.text

    reset = client.post("/api/v1/portfolio/reset", headers=headers)
    assert reset.status_code == 200, reset.text
    body = reset.json()

    account_id = _account_id_for(funded["user"]["id"])
    ledger = _rows(LedgerRow, account_id)
    assert len(ledger) == 1
    assert Decimal(ledger[0].balance_after) == Decimal(body["cash"])
    assert Decimal(body["cash"]) == Decimal(body["initial_capital"])
    assert Decimal(body["realized_pnl"]) == Decimal("0")
    assert body["positions"] == []


def test_reset_is_repeatable(client, funded):
    """A second reset must not collide on the ledger's (account_id, seq) key."""
    headers = funded["headers"]

    for _ in range(2):
        buy = client.post(
            "/api/v1/portfolio/orders",
            json={"symbol": "ETHUSDT", "side": "buy", "quantity": "0.1"},
            headers=headers,
        )
        assert buy.status_code == 201, buy.text
        reset = client.post("/api/v1/portfolio/reset", headers=headers)
        assert reset.status_code == 200, reset.text

    account_id = _account_id_for(funded["user"]["id"])
    ledger = _rows(LedgerRow, account_id)
    assert len(ledger) == 1
    assert ledger[0].seq == 1
