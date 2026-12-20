"""Gate 3: API contract.

These tests pin the *shape* of the public API: the fields a client may rely on,
the status codes, and the money-as-string rule. They are deliberately strict,
because a silent shape change is what breaks a dashboard without any error.
"""

from __future__ import annotations

from decimal import Decimal

import pytest


# ---------------------------------------------------------------------------
# auth contract
# ---------------------------------------------------------------------------


def test_register_returns_token_and_funded_account(client, state_dir):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "contract@example.com",
            "password": "correct-horse-battery-staple",
            "display_name": "Contract",
            "initial_capital_php": "500",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["token_type"] == "bearer"

    headers = {"Authorization": f"Bearer {body['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "contract@example.com"

    portfolio = client.get("/api/v1/portfolio", headers=headers)
    assert portfolio.status_code == 200
    assert Decimal(portfolio.json()["initial_capital_php"]) == Decimal("500")


def test_duplicate_registration_is_rejected(client, state_dir):
    payload = {"email": "dupe@example.com", "password": "correct-horse-battery-staple"}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    assert client.post("/api/v1/auth/register", json=payload).status_code == 409


def test_login_returns_a_token(client, trader, state_dir):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": trader["email"], "password": trader["password"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]


def test_login_with_a_wrong_password_is_401(client, trader, state_dir):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": trader["email"], "password": "not-the-password"},
    )
    assert r.status_code == 401


def test_protected_route_without_a_token_is_401(client, state_dir):
    assert client.get("/api/v1/portfolio").status_code == 401


# ---------------------------------------------------------------------------
# portfolio contract
# ---------------------------------------------------------------------------


def test_portfolio_shape_and_trading_mode(client, trader, state_dir):
    r = client.get("/api/v1/portfolio", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    for key in (
        "account_id",
        "cash",
        "equity",
        "equity_php",
        "initial_capital",
        "initial_capital_php",
        "fx_rate",
        "fx_observed_at",
        "positions",
    ):
        assert key in body, f"missing {key}"
    # 500 PHP at 58.50 => 8.55 USDT
    assert Decimal(body["initial_capital"]) == Decimal("8.55")
    assert Decimal(body["initial_capital_php"]) == Decimal("500")
    assert body["fx_observed_at"] is not None


def test_trading_mode_header_present_on_every_response(client, trader, state_dir):
    r = client.get("/api/v1/portfolio", headers=trader["headers"])
    assert r.headers.get("X-Open-Trade-Trading-Mode") == "paper"


def test_health_endpoint_contract(client, state_dir):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("ok", "degraded")
    assert "database" in body and "market_data" in body
    assert body["trading_mode"] == "paper"
    # The probe must report a measured round-trip, not a hardcoded 0.
    # A range check alone cannot tell a measurement from a constant, because 0
    # is itself a valid latency. The old hardcoded `latency_ms = 0` was an
    # int; the measured value comes from `round(..., 2)`, which is always a
    # float. Requiring a float is what makes this assertion able to fail.
    latency = body["database"]["latency_ms"]
    assert isinstance(latency, float), f"latency_ms must be a measured float, got {latency!r}"
    assert latency >= 0


def test_health_latency_is_measured_not_hardcoded(client, state_dir, monkeypatch):
    """Drive the clock and require the probe to report exactly that delta.

    This is the assertion that actually pins the fix: a hardcoded value cannot
    follow a clock we control, so it fails here while a real measurement
    passes. The stub replaces only the ``time`` reference inside the health
    module, so nothing else in the request path is affected.
    """
    import app.routers.health as health_mod

    class _Clock:
        def __init__(self) -> None:
            self._t = 100.0

        def perf_counter(self) -> float:
            self._t += 0.25
            return self._t

        def monotonic(self) -> float:
            return 0.0

    monkeypatch.setattr(health_mod, "time", _Clock())
    body = client.get("/api/v1/health").json()
    # Two perf_counter() calls, 0.25 s apart -> 250.0 ms.
    assert body["database"]["latency_ms"] == 250.0


def test_liveness_and_readiness(client, state_dir):
    assert client.get("/api/v1/health/live").json()["status"] == "alive"
    assert client.get("/api/v1/health/ready").json()["status"] == "ready"


# ---------------------------------------------------------------------------
# order contract + paper accounting
# ---------------------------------------------------------------------------


def test_market_buy_fills_and_debits_cash(client, trader, state_dir):
    before = Decimal(client.get("/api/v1/portfolio", headers=trader["headers"]).json()["cash"])
    r = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00005"},
        headers=trader["headers"],
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "filled"
    assert order["trading_mode"] == "paper"
    after = Decimal(client.get("/api/v1/portfolio", headers=trader["headers"]).json()["cash"])
    assert after < before


def test_insufficient_virtual_balance_is_rejected(client, trader, state_dir):
    """Buy far more than the 8.55 USDT account can afford."""
    r = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "1"},
        headers=trader["headers"],
    )
    # Risk engine rejects on notional before the engine sees it.
    assert r.status_code == 422
    assert r.json()["detail"]


def test_order_requires_a_known_symbol(client, trader, state_dir):
    r = client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "NOTACOIN", "side": "buy", "quantity": "1"},
        headers=trader["headers"],
    )
    assert r.status_code in (422, 503)


def test_orders_and_fills_are_listed(client, trader, state_dir):
    client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00005"},
        headers=trader["headers"],
    )
    orders = client.get("/api/v1/portfolio/orders", headers=trader["headers"])
    assert orders.status_code == 200
    assert len(orders.json()) >= 1
    fills = client.get("/api/v1/portfolio/fills", headers=trader["headers"])
    assert fills.status_code == 200
    assert len(fills.json()) >= 1


def test_ledger_is_append_only_and_ordered(client, trader, state_dir):
    client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00005"},
        headers=trader["headers"],
    )
    r = client.get("/api/v1/portfolio/ledger", headers=trader["headers"])
    assert r.status_code == 200
    rows = r.json()
    assert rows
    seqs = [row["seq"] for row in rows]
    assert seqs == sorted(seqs, reverse=True)


def test_cost_preview_does_not_move_cash(client, trader, state_dir):
    before = Decimal(client.get("/api/v1/portfolio", headers=trader["headers"]).json()["cash"])
    r = client.post(
        "/api/v1/portfolio/cost-preview",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00005"},
        headers=trader["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "fee" in body and "total_cost" in body
    after = Decimal(client.get("/api/v1/portfolio", headers=trader["headers"]).json()["cash"])
    assert after == before


# ---------------------------------------------------------------------------
# market contract
# ---------------------------------------------------------------------------


def test_market_overview_shape(client, trader, state_dir):
    r = client.get("/api/v1/market/overview", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    # The overview payload names the list ``tickers`` (MarketOverviewOut).
    assert "tickers" in body
    assert isinstance(body["tickers"], list)


def test_candles_are_ordered_and_bounded(client, trader, state_dir):
    r = client.get(
        "/api/v1/market/candles?symbol=BTCUSDT&interval=1h&limit=10",
        headers=trader["headers"],
    )
    assert r.status_code == 200
    candles = r.json()
    assert 0 < len(candles) <= 10
    times = [c["open_time"] for c in candles]
    assert times == sorted(times)


def test_unknown_interval_is_rejected(client, trader, state_dir):
    r = client.get(
        "/api/v1/market/candles?symbol=BTCUSDT&interval=7q&limit=10",
        headers=trader["headers"],
    )
    # An unsupported interval is a bad request, not a schema violation: the
    # route validates it against SUPPORTED_INTERVALS and answers 400.
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# money is always a string
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/api/v1/portfolio", "/api/v1/portfolio/orders", "/api/v1/portfolio/fills"],
)
def test_money_fields_are_strings(client, trader, state_dir, path):
    r = client.get(path, headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    rows = body if isinstance(body, list) else [body]
    for row in rows:
        for key in ("cash", "equity", "quantity", "average_cost", "price", "fee"):
            if key in row and row[key] is not None:
                assert isinstance(row[key], str), f"{path}.{key} is not a string"


def test_marketplace_swaps_usdt_to_btc_and_back(client, trader, state_dir):
    headers = trader["headers"]
    portfolio_url = "/api/v1/portfolio"
    initial = client.get(portfolio_url, headers=headers).json()
    buy = {"symbol": "BTCUSDT", "side": "buy", "quote_budget": "2.00"}

    quote = client.post(f"{portfolio_url}/cost-preview", json=buy, headers=headers)
    assert quote.status_code == 200, quote.text
    assert Decimal(quote.json()["quantity"]) > 0
    assert Decimal(quote.json()["notional"]) + Decimal(quote.json()["fee"]) <= Decimal("2")
    assert client.get(portfolio_url, headers=headers).json()["cash"] == initial["cash"]

    bought = client.post(f"{portfolio_url}/orders", json=buy, headers=headers)
    assert bought.status_code == 201, bought.text
    assert bought.json()["status"] == "filled", bought.json()
    holding = client.get(portfolio_url, headers=headers).json()
    assert holding["positions"][0]["symbol"] == "BTCUSDT"
    assert Decimal("0") < Decimal(initial["cash"]) - Decimal(holding["cash"]) <= Decimal("2")

    sell = {"symbol": "BTCUSDT", "side": "sell", "quantity": holding["positions"][0]["quantity"]}
    sold = client.post(f"{portfolio_url}/orders", json=sell, headers=headers)
    assert sold.status_code == 201, sold.text
    assert sold.json()["status"] == "filled", sold.json()
    final = client.get(portfolio_url, headers=headers).json()
    assert final["positions"] == []
    assert Decimal(final["cash"]) > Decimal(holding["cash"])

    invalid = client.post(
        f"{portfolio_url}/orders", json={**buy, "quote_budget": "999999.00"}, headers=headers
    )
    assert invalid.status_code == 422
    assert client.get(portfolio_url, headers=headers).json()["cash"] == final["cash"]
