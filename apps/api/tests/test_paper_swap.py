from __future__ import annotations


def _buy_btc(client, headers, quantity="0.00004") -> None:
    response = client.post(
        "/api/v1/portfolio/orders",
        headers=headers,
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": quantity},
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "filled"


def test_btc_usdt_two_way_paper_swap(client, trader, fake_market):
    headers = trader["headers"]
    _buy_btc(client, headers, "0.00004")

    btc_to_usdt = client.post(
        "/api/v1/portfolio/swap",
        headers=headers,
        json={"from_asset": "BTC", "to_asset": "USDT", "quantity": "0.00001"},
    )
    assert btc_to_usdt.status_code == 201, btc_to_usdt.text
    assert len(btc_to_usdt.json()) == 1
    assert btc_to_usdt.json()[0]["symbol"] == "BTCUSDT"
    assert btc_to_usdt.json()[0]["side"] == "sell"

    usdt_to_btc = client.post(
        "/api/v1/portfolio/swap",
        headers=headers,
        json={"from_asset": "USDT", "to_asset": "BTC", "quantity": "1"},
    )
    assert usdt_to_btc.status_code == 201, usdt_to_btc.text
    assert len(usdt_to_btc.json()) == 1
    assert usdt_to_btc.json()[0]["symbol"] == "BTCUSDT"
    assert usdt_to_btc.json()[0]["side"] == "buy"


def test_btc_to_other_coin_and_back_two_leg_paper_swap(client, trader, fake_market):
    headers = trader["headers"]
    fake_market.prices.update({"BNBUSDT": 500.0, "XRPUSDT": 2.0, "DOGEUSDT": 0.2})
    _buy_btc(client, headers, "0.00004")

    btc_to_bnb = client.post(
        "/api/v1/portfolio/swap",
        headers=headers,
        json={"from_asset": "BTC", "to_asset": "BNB", "quantity": "0.00001"},
    )
    assert btc_to_bnb.status_code == 201, btc_to_bnb.text
    assert [o["symbol"] for o in btc_to_bnb.json()] == ["BTCUSDT", "BNBUSDT"]
    assert [o["side"] for o in btc_to_bnb.json()] == ["sell", "buy"]

    bnb_to_btc = client.post(
        "/api/v1/portfolio/swap",
        headers=headers,
        json={"from_asset": "BNB", "to_asset": "BTC", "quantity": "0.001"},
    )
    assert bnb_to_btc.status_code == 201, bnb_to_btc.text
    assert [o["symbol"] for o in bnb_to_btc.json()] == ["BNBUSDT", "BTCUSDT"]
    assert [o["side"] for o in bnb_to_btc.json()] == ["sell", "buy"]


def test_rejected_swap_does_not_partial_fill(client, trader, fake_market):
    headers = trader["headers"]
    before = client.get("/api/v1/portfolio", headers=headers).json()
    rejected = client.post(
        "/api/v1/portfolio/swap",
        headers=headers,
        json={"from_asset": "BTC", "to_asset": "ETH", "quantity": "999"},
    )
    assert rejected.status_code == 422
    after = client.get("/api/v1/portfolio", headers=headers).json()
    assert after["cash"] == before["cash"]
    assert not [p for p in after["positions"] if p["symbol"] == "ETHUSDT" and p["quantity"] != "0"]
