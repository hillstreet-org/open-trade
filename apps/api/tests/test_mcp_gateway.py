"""End-to-end tests for the MCP gateway and the OAuth handshake.

These are the tests that would have caught the two defects this change fixes:

* a registered inbound MCP server had no endpoint, so ``tools/list`` and
  ``tools/call`` could not be reached at all;
* a connector could be put into ``pending_oauth`` but never taken out of it,
  because no authorize/callback route existed.

They run against the real FastAPI app with the same SQLite fixture the rest of
the suite uses, so they exercise routing, auth and the gateway together.
"""

from __future__ import annotations

import pytest

from app.services import mcp_gateway


# ---------------------------------------------------------------------------
# The gateway itself - no HTTP, no database
# ---------------------------------------------------------------------------


def test_catalogue_is_non_empty_and_every_tool_is_safe():
    tools = mcp_gateway.tool_catalogue()
    assert tools, "the inbound server must expose at least one tool"
    for t in tools:
        assert t["name"]
        assert t["description"]
        assert t["inputSchema"]["type"] == "object"
        # The paper-only guarantee, asserted at the edge.
        assert t["annotations"]["effect"] in {"read", "paper"}


def test_no_tool_can_be_registered_with_a_live_effect():
    with pytest.raises(ValueError):
        mcp_gateway._assert_safe(
            mcp_gateway.InboundTool(
                name="harmless",
                description="x",
                input_schema={"type": "object"},
                effect="live",
                permission="market:read",
                handler=lambda *a, **k: None,
            )
        )


def test_no_tool_can_be_registered_with_a_live_trading_name():
    with pytest.raises(ValueError):
        mcp_gateway._assert_safe(
            mcp_gateway.InboundTool(
                name="place_order",
                description="x",
                input_schema={"type": "object"},
                effect="read",
                permission="market:read",
                handler=lambda *a, **k: None,
            )
        )


@pytest.mark.asyncio
async def test_initialize_reports_protocol_and_paper_only():
    resp = await mcp_gateway.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        db=None,
        user=None,
        granted=set(),
        server_name="test",
    )
    assert resp["result"]["protocolVersion"] == mcp_gateway.PROTOCOL_VERSION
    assert "paper" in resp["result"]["instructions"].lower()


@pytest.mark.asyncio
async def test_tools_list_returns_the_catalogue():
    resp = await mcp_gateway.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        db=None,
        user=None,
        granted=set(),
        server_name="test",
    )
    names = {t["name"] for t in resp["result"]["tools"]}
    assert {"get_price", "get_portfolio", "get_health"} <= names


@pytest.mark.asyncio
async def test_unknown_tool_is_a_jsonrpc_error_not_a_crash():
    resp = await mcp_gateway.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "does_not_exist", "arguments": {}},
        },
        db=None,
        user=None,
        granted={"market:read"},
        server_name="test",
    )
    assert resp["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_a_token_without_the_permission_is_refused():
    """A read-only token must not be able to run a paper cycle."""
    resp = await mcp_gateway.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "run_paper_cycle", "arguments": {}},
        },
        db=None,
        user=None,
        granted={"market:read", "portfolio:read"},
        server_name="test",
    )
    assert resp["error"]["code"] == -32003
    assert resp["error"]["data"]["required"] == "agent:write"


@pytest.mark.asyncio
async def test_unknown_method_is_method_not_found():
    resp = await mcp_gateway.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 5, "method": "resources/list", "params": {}},
        db=None,
        user=None,
        granted=set(),
        server_name="test",
    )
    assert resp["error"]["code"] == -32601


# ---------------------------------------------------------------------------
# Routing - the endpoint exists and is auth-gated
# ---------------------------------------------------------------------------


def test_mcp_endpoint_is_registered():
    from app.main import app

    paths = app.openapi()["paths"]
    assert "/api/v1/mcp/{slug}" in paths
    assert "post" in paths["/api/v1/mcp/{slug}"]


def test_mcp_endpoint_requires_a_token(client):
    resp = client.post("/api/v1/mcp/anything", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert resp.status_code == 401


def test_mcp_endpoint_rejects_a_dashboard_jwt(client):
    """A session JWT is not an agent token; this surface must refuse it.

    The token is minted directly rather than through the register fixture, so
    this test does not depend on the database fixture.
    """
    from app.models import User
    from app.security import create_access_token

    user = User(
        id="usr_test",
        email="jwt-only@example.com",
        display_name="JWT",
        password_hash="x",
        role="admin",
        is_active=True,
    )
    token, _ = create_access_token(user)
    resp = client.post(
        "/api/v1/mcp/anything",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# The OAuth handshake - the pending_oauth dead end
# ---------------------------------------------------------------------------


def test_oauth_routes_are_registered():
    from app.main import app

    paths = app.openapi()["paths"]
    assert "/api/v1/integrations/{provider}/authorize" in paths
    assert "/api/v1/integrations/{provider}/callback" in paths
    assert "/api/v1/integrations/{integration_id}/sync" in paths
    assert "/api/v1/integrations/{integration_id}/probe" in paths


def test_composio_does_not_use_the_retired_generic_oauth_flow(monkeypatch):
    """The defect: pending_oauth with no way forward.

    Composio's v1 ``/auth/authorize`` is retired (it answers 410), so Composio
    must not be routed through the generic OAuth branch at all. A caller that
    still asks for it gets a clear 409 pointing at the v3 connect endpoint,
    rather than a URL that cannot work or a KeyError traceback.
    """
    from fastapi import HTTPException

    from app.config import settings
    from app.routers import integrations as integ

    monkeypatch.setattr(settings, "composio_api_key", "test-key")
    assert integ._configured("composio") is True

    class _Req:
        base_url = "https://api.example.com/"

    with pytest.raises(HTTPException) as exc:
        integ._authorize_url(_Req(), "composio", "state-123")
    assert exc.value.status_code == 409
    assert "/integrations/composio/connect" in exc.value.detail


def test_generic_oauth_provider_still_returns_a_usable_authorize_url(monkeypatch):
    """A provider that *does* use the generic flow must still get a real URL."""
    from app.config import settings
    from app.routers import integrations as integ

    monkeypatch.setattr(settings, "open_connect_client_id", "client-abc")

    class _Req:
        base_url = "https://api.example.com/"

    url = integ._authorize_url(_Req(), "open_connect", "state-123")
    assert url.startswith("https://connect.open-trade.dev/oauth/authorize?")
    assert "state=state-123" in url
    assert "redirect_uri=" in url
    assert "client_id=client-abc" in url


def test_unconfigured_provider_is_reported_not_faked(monkeypatch):
    from app.config import settings
    from app.routers import integrations as integ

    monkeypatch.setattr(settings, "composio_api_key", None)
    assert integ._configured("composio") is False
    # Binance public data needs no credential, so it is always connectable.
    assert integ._configured("binance_public") is True
