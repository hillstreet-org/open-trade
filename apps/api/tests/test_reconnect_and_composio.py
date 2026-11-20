"""Reconnect / re-login and Composio sync behaviour.

These tests pin down the three outcomes a reconnect can have, because the whole
point of the feature is that an *expired* credential and an *unreachable*
provider are not the same thing:

* valid key      -> connected, provider re-enabled
* rejected key   -> needs_key, provider left disabled (never silently "fixed")
* provider down  -> unreachable, credential untouched

They also pin the Composio honesty rule: with no API key configured the sync
answers 409 instead of pretending the user has no apps.
"""

from __future__ import annotations

import pytest

from app.services import ai_providers as svc
from app.services import composio


def _make_provider(client, headers, provider="openrouter"):
    r = client.post(
        "/api/v1/ai-providers",
        headers=headers,
        json={
            "provider": provider,
            "display_name": "Test",
            "api_key": "sk-test-key-123",
            "model_list": ["m"],
        },
    )
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_reconnect_valid_key_enables_provider(client, trader, monkeypatch):
    provider = _make_provider(client, trader["headers"])

    async def ok(*_args, **_kwargs):
        return svc.TestResult(
            ok=True, status_code=200, model_count=1, models=["m"], error=None, latency_ms=5
        )

    monkeypatch.setattr(svc, "test_connection", ok)

    r = client.post(f"/api/v1/ai-providers/{provider['id']}/reconnect", headers=trader["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "connected"
    assert body["ok"] is True
    assert body["provider"]["enabled"] is True


def test_reconnect_rejected_key_needs_key_and_stays_disabled(client, trader, monkeypatch):
    provider = _make_provider(client, trader["headers"])

    async def rejected(*_args, **_kwargs):
        return svc.TestResult(
            ok=False, status_code=401, model_count=0, models=[], error="unauthorized", latency_ms=5
        )

    monkeypatch.setattr(svc, "test_connection", rejected)

    r = client.post(f"/api/v1/ai-providers/{provider['id']}/reconnect", headers=trader["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "needs_key"
    assert body["ok"] is False
    # A rejected key must not leave the provider looking healthy.
    assert body["provider"]["enabled"] is False


def test_reconnect_unreachable_does_not_disable_provider(client, trader, monkeypatch):
    provider = _make_provider(client, trader["headers"])

    # First make it enabled, as if it had worked before.
    async def ok(*_args, **_kwargs):
        return svc.TestResult(
            ok=True, status_code=200, model_count=1, models=["m"], error=None, latency_ms=5
        )

    monkeypatch.setattr(svc, "test_connection", ok)
    client.post(f"/api/v1/ai-providers/{provider['id']}/reconnect", headers=trader["headers"])

    # Now the provider stops answering. That is an outage, not a bad credential.
    async def down(*_args, **_kwargs):
        return svc.TestResult(
            ok=False, status_code=None, model_count=0, models=[], error="timeout", latency_ms=0
        )

    monkeypatch.setattr(svc, "test_connection", down)

    r = client.post(f"/api/v1/ai-providers/{provider['id']}/reconnect", headers=trader["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "unreachable"
    # The credential was fine; do not punish it for a network blip.
    assert body["provider"]["enabled"] is True


def test_reconnect_without_key_needs_key(client, trader):
    r = client.post(
        "/api/v1/ai-providers",
        headers=trader["headers"],
        json={
            "provider": "openai_compatible",
            "display_name": "No key",
            "api_key": "sk-test-key-123",
            "model_list": ["m"],
        },
    )
    assert r.status_code in (200, 201), r.text
    provider = r.json()
    # Drop the key the create call stored, without touching any other row.
    client.post(f"/api/v1/ai-providers/{provider['id']}/revoke", headers=trader["headers"])

    resp = client.post(f"/api/v1/ai-providers/{provider['id']}/reconnect", headers=trader["headers"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "needs_key"


def test_reconnect_unknown_provider_404(client, trader):
    r = client.post("/api/v1/ai-providers/nope/reconnect", headers=trader["headers"])
    assert r.status_code == 404


def test_composio_sync_without_key_is_409_not_empty(client, trader, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "composio_api_key", None)

    r = client.post("/api/v1/integrations/composio/sync", headers=trader["headers"])
    assert r.status_code == 409, r.text
    # The reason must name the actual problem.
    assert "COMPOSIO_API_KEY" in r.json()["detail"]


def test_composio_sync_imports_connected_apps(client, trader, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "composio_api_key", "test-key")

    async def fake_connected():
        return [
            composio.ConnectedApp(
                id="ca_1", app_slug="gmail", app_name="Gmail", status="connected", account_label="a@b.c"
            )
        ]

    monkeypatch.setattr(composio, "list_connected_apps", fake_connected)

    r = client.post("/api/v1/integrations/composio/sync", headers=trader["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {"created": 1, "updated": 0, "total": 1}

    # Idempotent: the second sync updates rather than duplicating.
    r2 = client.post("/api/v1/integrations/composio/sync", headers=trader["headers"])
    assert r2.status_code == 200, r2.text
    assert r2.json() == {"created": 0, "updated": 1, "total": 1}

    # Only Composio's account id is stored, never a token.
    r3 = client.get("/api/v1/integrations", headers=trader["headers"])
    assert r3.status_code == 200, r3.text
    rows = [i for i in r3.json() if i["provider"] == "gmail"]
    assert len(rows) == 1
    assert rows[0]["status"] == "connected"


def test_composio_sync_marks_non_connected_app_not_enabled(client, trader, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "composio_api_key", "test-key")

    async def fake_connected():
        return [
            composio.ConnectedApp(
                id="ca_2", app_slug="slack", app_name="Slack", status="expired", account_label=None
            )
        ]

    monkeypatch.setattr(composio, "list_connected_apps", fake_connected)

    r = client.post("/api/v1/integrations/composio/sync", headers=trader["headers"])
    assert r.status_code == 200, r.text

    r3 = client.get("/api/v1/integrations", headers=trader["headers"])
    rows = [i for i in r3.json() if i["provider"] == "slack"]
    assert len(rows) == 1
    # An expired account must not be reported as connected.
    assert rows[0]["status"] == "expired"
    assert rows[0]["enabled"] is False
    assert rows[0]["last_error"]
