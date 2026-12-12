from __future__ import annotations

from app.routers import agent_layer


def test_sync_openrouter_free_provider_creates_secret_ref_only(client, trader, monkeypatch):
    monkeypatch.setattr(
        agent_layer,
        "fetch_openrouter_free_models",
        lambda: ["vendor/a:free", "vendor/b:free", "vendor/c:free"],
    )
    response = client.post("/api/v1/agent-layer/providers/openrouter-free/sync", headers=trader["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["display_name"] == "OpenRouter Free"
    assert body["base_url"] == "https://openrouter.ai/api/v1"
    assert body["api_key_secret_ref"] == "OPENROUTER_API_KEY"
    assert body["model_list"] == ["vendor/a:free", "vendor/b:free", "vendor/c:free"]
    assert body["enabled"] is True
    rendered = response.text
    assert "sk-or-" not in rendered
    assert "api_key_ciphertext" not in body

    # Re-sync refreshes model_list rather than creating a duplicate provider.
    monkeypatch.setattr(agent_layer, "fetch_openrouter_free_models", lambda: ["vendor/c:free"])
    again = client.post("/api/v1/agent-layer/providers/openrouter-free/sync", headers=trader["headers"])
    assert again.status_code == 200, again.text
    assert again.json()["id"] == body["id"]
    assert again.json()["model_list"] == ["vendor/c:free"]
