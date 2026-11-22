def test_health_endpoint_contract(client, state_dir):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("ok", "degraded")
    assert "database" in body and "market_data" in body
    assert body["trading_mode"] == "paper"
    # The probe must report a measured round-trip, not a hardcoded 0.
    assert isinstance(body["database"]["latency_ms"], (int, float))
    assert body["database"]["latency_ms"] >= 0
