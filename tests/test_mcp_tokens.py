"""Custom MCP servers and personal tokens.

The security properties are the point of these tests: a token is stored only as
a hash, a token cannot be minted with a scope that does not exist, and no scope
in the catalogue can place a live order or move funds.
"""

from __future__ import annotations

import hashlib

from app.db import SessionLocal
from app.models import PersonalToken


def test_scope_catalogue_excludes_trading_and_funds(client, trader):
    r = client.get("/api/v1/integrations/tokens/scopes", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    ids = {s["id"] for s in body["scopes"]}
    # Nothing that could place a live order or move money.
    for forbidden in ("trade:write", "withdraw", "transfer", "live:trade", "keys:read"):
        assert forbidden not in ids
    assert "market:read" in ids
    # And the API says so explicitly.
    assert any("withdraw" in e for e in body["excluded"])


def test_create_token_returns_plaintext_once_and_stores_only_a_hash(client, trader):
    r = client.post(
        "/api/v1/integrations/tokens",
        headers=trader["headers"],
        json={"name": "my-agent", "kind": "developer", "scopes": ["market:read"]},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    plaintext = body["token"]
    assert plaintext.startswith("ot_dev_")
    assert "cannot be shown again" in body["warning"]

    # The plaintext must not be recoverable from the database.
    with SessionLocal() as db:
        row = db.get(PersonalToken, body["id"])
        assert row is not None
        assert row.token_hash == hashlib.sha256(plaintext.encode()).hexdigest()
        assert plaintext not in (row.token_hash, row.prefix)

    # And the list endpoint never returns it.
    listed = client.get("/api/v1/integrations/tokens", headers=trader["headers"]).json()
    assert all("token" not in t for t in listed)


def test_unknown_scope_is_refused_not_silently_dropped(client, trader):
    r = client.post(
        "/api/v1/integrations/tokens",
        headers=trader["headers"],
        json={"name": "bad", "scopes": ["market:read", "trade:live"]},
    )
    assert r.status_code == 422
    assert "trade:live" in r.json()["detail"]


def test_token_requires_a_scope(client, trader):
    r = client.post(
        "/api/v1/integrations/tokens",
        headers=trader["headers"],
        json={"name": "empty", "scopes": []},
    )
    assert r.status_code == 422


def test_revoked_token_is_marked_inactive(client, trader):
    created = client.post(
        "/api/v1/integrations/tokens",
        headers=trader["headers"],
        json={"name": "temp", "scopes": ["market:read"]},
    ).json()
    assert client.delete(
        f"/api/v1/integrations/tokens/{created['id']}", headers=trader["headers"]
    ).status_code == 204
    listed = client.get("/api/v1/integrations/tokens", headers=trader["headers"]).json()
    row = next(t for t in listed if t["id"] == created["id"])
    assert row["revoked"] is True
    assert row["active"] is False


def test_mcp_server_roundtrip_and_duplicate_slug(client, trader):
    payload = {
        "slug": "my-agent",
        "display_name": "My agent",
        "direction": "inbound",
        "transport": "http",
        "tools": ["get_price"],
    }
    r = client.post("/api/v1/integrations/mcp", headers=trader["headers"], json=payload)
    assert r.status_code == 201, r.text

    # A duplicate slug is a conflict, not a silent overwrite.
    again = client.post("/api/v1/integrations/mcp", headers=trader["headers"], json=payload)
    assert again.status_code == 409

    listed = client.get("/api/v1/integrations/mcp", headers=trader["headers"]).json()
    assert any(s["slug"] == "my-agent" for s in listed)
    # The credential is reported as a boolean, never echoed.
    assert all("auth_secret_ref" not in s for s in listed)


def test_outbound_mcp_requires_an_endpoint(client, trader):
    r = client.post(
        "/api/v1/integrations/mcp",
        headers=trader["headers"],
        json={"slug": "remote", "direction": "outbound"},
    )
    assert r.status_code == 422
    assert "endpoint_url" in r.json()["detail"]


def test_mcp_slug_is_validated(client, trader):
    r = client.post(
        "/api/v1/integrations/mcp",
        headers=trader["headers"],
        json={"slug": "Not A Slug!", "direction": "inbound"},
    )
    assert r.status_code == 422


def test_mcp_templates_are_available(client, trader):
    r = client.get("/api/v1/integrations/mcp/templates", headers=trader["headers"])
    assert r.status_code == 200
    ids = {t["id"] for t in r.json()}
    assert {"chatgpt_plugin", "claude_agent", "hermes_agent"} <= ids


def test_tokens_are_tenant_scoped(client, trader, state_dir):
    from tests.conftest import auth_headers, register

    other = register(client, email="mcp-other@example.com")
    created = client.post(
        "/api/v1/integrations/tokens",
        headers=trader["headers"],
        json={"name": "mine", "scopes": ["market:read"]},
    ).json()

    # Another user cannot see it, and cannot revoke it.
    listed = client.get(
        "/api/v1/integrations/tokens", headers=auth_headers(other["access_token"])
    ).json()
    assert all(t["id"] != created["id"] for t in listed)
    assert (
        client.delete(
            f"/api/v1/integrations/tokens/{created['id']}",
            headers=auth_headers(other["access_token"]),
        ).status_code
        == 404
    )
