"""Regression: a trade closed after a portfolio reset must still be persisted.

``persist_trades`` used to decide what to insert by comparing the number of
``trade_records`` rows already stored against the length of ``engine.trades``:

    existing_count = len(list(db.scalars(select(TradeRow.id).where(...))))
    for trade in engine.trades[existing_count:]:

``POST /portfolio/reset`` calls ``engine.reset()``, which clears
``engine.trades`` but leaves the ``trade_records`` rows in the database. The
next session therefore starts with ``len(engine.trades) == 0`` while
``existing_count`` is still the previous session's count, so the slice is
empty and every trade of the new session is silently dropped.

These tests drive the real HTTP endpoints, so they fail on the count-based
implementation and pass once the dedupe is keyed on the trade id.
"""

from __future__ import annotations

from sqlalchemy import func, select


def _trade_count() -> int:
    from app.db import SessionLocal
    from app.models import TradeRecord

    db = SessionLocal()
    try:
        return db.scalar(select(func.count()).select_from(TradeRecord)) or 0
    finally:
        db.close()


def _fund(client, headers, capital: str = "100000") -> None:
    """Give the account enough equity that a small BTC order passes the risk gate."""
    from decimal import Decimal

    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import TradingAccount

    db = SessionLocal()
    try:
        acct = db.scalar(select(TradingAccount).where(TradingAccount.is_active.is_(True)))
        acct.initial_capital = Decimal(capital)
        db.commit()
    finally:
        db.close()
    reset = client.post("/api/v1/portfolio/reset", headers=headers)
    assert reset.status_code == 200, reset.text


def _round_trip(client, headers) -> None:
    """Buy then sell one unit, closing a round trip and producing one trade."""
    buy = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.001", "order_type": "market"},
        headers=headers,
    )
    assert buy.status_code == 201, buy.text
    sell = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "sell", "quantity": "0.001", "order_type": "market"},
        headers=headers,
    )
    assert sell.status_code == 201, sell.text


def test_trade_after_reset_is_persisted(client, trader):
    headers = trader["headers"]
    _fund(client, headers)

    _round_trip(client, headers)
    assert _trade_count() == 1, "the first round trip should be persisted"

    reset = client.post("/api/v1/portfolio/reset", headers=headers)
    assert reset.status_code == 200, reset.text

    _round_trip(client, headers)
    assert _trade_count() == 2, (
        "a trade closed after a reset was dropped: persist_trades sliced "
        "engine.trades by the stored row count, which reset() does not clear"
    )


def test_persist_trades_is_idempotent(client, trader):
    """Reconciling the same engine state twice must not duplicate rows."""
    headers = trader["headers"]
    _fund(client, headers)

    _round_trip(client, headers)
    assert _trade_count() == 1

    # A second reconcile over unchanged engine state (e.g. a portfolio read
    # that re-syncs) must not insert the same trade again.
    again = client.get("/api/v1/portfolio", headers=headers)
    assert again.status_code == 200, again.text
    assert _trade_count() == 1
