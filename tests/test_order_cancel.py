"""Regression tests: cancelling a pending order must actually cancel it.

Covers the defect where ``DELETE /portfolio/orders/{id}`` returned 200 but the
order stayed ``pending``: the router passed the DB row's ``client_order_id``
(``ot-...``) into ``SimulationEngine.cancel_order``, which only looked orders up
by engine id (``ord-...``), so the lookup silently missed.
"""

from __future__ import annotations

from decimal import Decimal


def _pending_order(client, trader, *, client_order_id: str | None = None) -> dict:
    # ETH is 3200 in the fake feed; a buy limit at 2000 does not cross -> PENDING.
    payload = {
        "symbol": "ETHUSDT",
        "side": "buy",
        "quantity": "0.001",
        "order_type": "limit",
        "limit_price": "2000",
    }
    if client_order_id is not None:
        payload["client_order_id"] = client_order_id
    r = client.post("/api/v1/portfolio/orders", json=payload, headers=trader["headers"])
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "pending", order
    return order


def test_cancel_pending_order_by_api(client, trader):
    order = _pending_order(client, trader)

    c = client.delete(f"/api/v1/portfolio/orders/{order['id']}", headers=trader["headers"])
    assert c.status_code == 200, c.text
    assert c.json()["status"] == "cancelled", c.json()

    # And it is still cancelled when read back from the DB.
    listed = client.get("/api/v1/portfolio/orders", headers=trader["headers"]).json()
    match = [o for o in listed if o["id"] == order["id"]]
    assert match and match[0]["status"] == "cancelled", match


def test_cancel_is_idempotent(client, trader):
    order = _pending_order(client, trader)
    first = client.delete(f"/api/v1/portfolio/orders/{order['id']}", headers=trader["headers"])
    assert first.status_code == 200 and first.json()["status"] == "cancelled"
    second = client.delete(f"/api/v1/portfolio/orders/{order['id']}", headers=trader["headers"])
    assert second.status_code == 200 and second.json()["status"] == "cancelled"


def test_cancel_unknown_order_is_404(client, trader):
    r = client.delete("/api/v1/portfolio/orders/ord_does_not_exist", headers=trader["headers"])
    assert r.status_code == 404, r.text


def test_engine_cancel_accepts_client_order_id():
    """The engine resolves either id form, and journals the cancel."""
    from open_trade_simulation import Side
    from open_trade_simulation.engine import SimulationEngine
    from open_trade_simulation.models import OrderStatus

    engine = SimulationEngine(initial_capital=Decimal("1000"))
    order = engine.submit_order(
        symbol="ETHUSDT",
        side=Side.BUY,
        quantity="0.001",
        order_type="limit",
        reference_price="3200",
        limit_price="2000",
        client_order_id="ot-test-cancel-1",
    )
    assert order.status is OrderStatus.PENDING

    # By client id (what the API layer has).
    assert engine.cancel_order("ot-test-cancel-1") is order
    assert order.status is OrderStatus.CANCELLED

    # By engine id still works.
    order2 = engine.submit_order(
        symbol="ETHUSDT",
        side=Side.BUY,
        quantity="0.001",
        order_type="limit",
        reference_price="3200",
        limit_price="2000",
        client_order_id="ot-test-cancel-2",
    )
    assert engine.cancel_order(order2.id) is order2
    assert order2.status is OrderStatus.CANCELLED

    # Unknown id is None, not a silent success.
    assert engine.cancel_order("ot-nope") is None


def test_cancel_survives_restart(tmp_path):
    """A cancelled order must not come back as pending after a restart."""
    from open_trade_simulation import Side
    from open_trade_simulation.engine import SimulationEngine
    from open_trade_simulation.models import OrderStatus
    from open_trade_simulation.persistence import RestartSafeStore

    store = RestartSafeStore(tmp_path / "state")
    engine = SimulationEngine(initial_capital=Decimal("1000"), store=store)
    order = engine.submit_order(
        symbol="ETHUSDT",
        side=Side.BUY,
        quantity="0.001",
        order_type="limit",
        reference_price="3200",
        limit_price="2000",
        client_order_id="ot-restart-1",
    )
    engine.cancel_order("ot-restart-1")
    engine.persist()

    restored = SimulationEngine.restore(store)
    again = restored.orders[order.id]
    assert again.status is OrderStatus.CANCELLED, again.status
