"""Regression tests for cancelling a pending order.

The API's ``DELETE /portfolio/orders/{id}`` only ever holds the client-supplied
``client_order_id`` (the idempotency key), never the engine's internal order id.
``SimulationEngine.cancel_order`` used to look the argument up in
``self.orders`` alone, so a cancel addressed by client_order_id returned
``None`` and the order silently stayed ``pending`` while the endpoint answered
200. These tests pin both halves of the contract.
"""

from decimal import Decimal

import pytest

from open_trade_simulation import FeeModel, Side, SimulationEngine, SlippageModel
from open_trade_simulation.money import D


def _engine() -> SimulationEngine:
    return SimulationEngine(
        initial_capital=D("1000"),
        fee_model=FeeModel(taker_bps=D("0")),
        slippage_model=SlippageModel(base_bps=D("0")),
    )


def _pending_limit_order(engine: SimulationEngine, client_order_id: str):
    """A buy limit far below the reference price, so it cannot cross and rests."""
    return engine.submit_order(
        symbol="BTCUSDT",
        side=Side.BUY,
        quantity=D("0.01"),
        order_type="limit",
        limit_price=D("100"),
        reference_price=D("200"),
        client_order_id=client_order_id,
    )


def test_cancel_by_client_order_id_cancels_the_order():
    """The id the API passes must actually cancel the order."""
    engine = _engine()
    order = _pending_limit_order(engine, "cid-cancel-1")
    assert order.status.value == "pending"

    cancelled = engine.cancel_order("cid-cancel-1")

    assert cancelled is not None, "cancel by client_order_id returned None"
    assert cancelled.id == order.id
    assert order.status.value == "cancelled"


def test_cancel_by_engine_id_still_works():
    """The original engine-id addressing must keep working."""
    engine = _engine()
    order = _pending_limit_order(engine, "cid-cancel-2")

    cancelled = engine.cancel_order(order.id)

    assert cancelled is not None
    assert order.status.value == "cancelled"


def test_cancel_unknown_id_returns_none():
    engine = _engine()
    _pending_limit_order(engine, "cid-cancel-3")

    assert engine.cancel_order("does-not-exist") is None


def test_cancel_does_not_reopen_a_filled_order():
    """Cancelling a filled order is a no-op, not a status regression."""
    engine = _engine()
    order = engine.submit_order(
        symbol="BTCUSDT",
        side=Side.BUY,
        quantity=D("0.01"),
        order_type="market",
        reference_price=D("200"),
        client_order_id="cid-cancel-4",
    )
    assert order.status.value == "filled"

    engine.cancel_order("cid-cancel-4")

    assert order.status.value == "filled"


# ---------------------------------------------------------------------------
# API level: the endpoint must report the cancelled status, not a stale one.
# ---------------------------------------------------------------------------


def test_delete_order_endpoint_cancels_a_resting_limit_order(client, trader, state_dir):
    """DELETE /portfolio/orders/{id} must leave the order cancelled in the DB."""
    r = client.post(
        "/api/v1/portfolio/orders",
        json={
            "symbol": "BTCUSDT",
            "side": "buy",
            "quantity": "0.00005",
            "order_type": "limit",
            # Far below the fake market's 65000, so it rests as pending.
            "limit_price": "1000",
        },
        headers=trader["headers"],
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "pending", order

    cancelled = client.delete(
        f"/api/v1/portfolio/orders/{order['id']}", headers=trader["headers"]
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled", cancelled.json()

    # And it must be persisted, not just echoed back.
    listed = client.get("/api/v1/portfolio/orders", headers=trader["headers"])
    assert listed.status_code == 200
    by_id = {o["id"]: o for o in listed.json()}
    assert by_id[order["id"]]["status"] == "cancelled"
