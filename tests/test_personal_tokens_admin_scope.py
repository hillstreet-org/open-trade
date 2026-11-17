"""Personal / developer tokens: authentication, the admin scope, and the boundary.

The release adds an ``admin`` scope ("full admin control, all in") to personal
tokens. Two things must be true for that to be honest rather than cosmetic:

1. A personal token must actually authenticate API requests. Before this change
   the tokens were minted and stored but nothing consumed them — ``get_current_user``
   only accepted a JWT — so a scope could never have had any effect.
2. ``admin`` must grant every permission the account's role holds and *nothing
   beyond it*. In particular it must not reach live trading, withdrawals,
   transfers or keys, because the permission catalogue has no such entry.

These tests hold both.
"""

from __future__ import annotations

from pathlib import Path

from tests.conftest import auth_headers

API = "/api/v1"


def _mint(client, headers, **body) -> dict:
    payload = {"name": "test token", "kind": "personal", "scopes": ["market:read"]}
    payload.update(body)
    res = client.post(f"{API}/integrations/tokens", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


# ---------------------------------------------------------------------------
# The token actually authenticates
# ---------------------------------------------------------------------------


def test_personal_token_authenticates_a_request(client, admin):
    """A minted token works on the same header a session uses."""
    headers = admin["headers"]
    created = _mint(client, headers, scopes=["market:read"])

    anon = client.get(f"{API}/market-data/health")
    assert anon.status_code == 401

    with_token = client.get(
        f"{API}/market-data/health",
        headers={"Authorization": f"Bearer {created['token']}"},
    )
    assert with_token.status_code == 200, with_token.text


def test_plaintext_token_is_never_stored(client, admin):
    """Only a hash is kept, so the plaintext is unrecoverable."""
    headers = admin["headers"]
    created = _mint(client, headers)

    listed = client.get(f"{API}/integrations/tokens", headers=headers).json()
    row = next(t for t in listed if t["id"] == created["id"])
    assert "token" not in row
    assert created["token"].startswith(row["prefix"])


def test_revoked_token_stops_working(client, admin):
    """Revocation must be real, not a display flag."""
    headers = admin["headers"]
    created = _mint(client, headers, scopes=["market:read"])
    bearer = {"Authorization": f"Bearer {created['token']}"}

    assert client.get(f"{API}/market-data/health", headers=bearer).status_code == 200

    revoked = client.delete(f"{API}/integrations/tokens/{created['id']}", headers=headers)
    assert revoked.status_code == 204, revoked.text

    assert client.get(f"{API}/market-data/health", headers=bearer).status_code == 401


def test_unknown_token_is_refused(client, admin):
    assert admin["headers"]  # a real account exists; the token itself is bogus
    res = client.get(
        f"{API}/market-data/health",
        headers={"Authorization": "Bearer ot_per_not-a-real-token"},
    )
    assert res.status_code == 401


# ---------------------------------------------------------------------------
# Scopes are enforced
# ---------------------------------------------------------------------------


def test_a_narrow_token_cannot_exceed_its_scopes(client, admin):
    """A market-only token must not reach a route its scopes do not cover."""
    headers = admin["headers"]
    created = _mint(client, headers, scopes=["market:read"])
    bearer = {"Authorization": f"Bearer {created['token']}"}

    # market:read is held, so this works.
    assert client.get(f"{API}/market-data/health", headers=bearer).status_code == 200
    # integrations:read is not held, so this must be refused.
    assert client.get(f"{API}/integrations/tokens", headers=bearer).status_code == 403


def test_admin_scope_reaches_everything_the_account_can(client, admin):
    """`admin` is "all in": it reaches every route the session itself reaches."""
    headers = admin["headers"]
    created = _mint(client, headers, scopes=["admin"])
    bearer = {"Authorization": f"Bearer {created['token']}"}

    for path in (
        "/market-data/health",
        "/integrations/tokens",
        "/integrations/tokens/scopes",
        "/settings",
        "/profile/sessions",
    ):
        with_session = client.get(f"{API}{path}", headers=headers)
        with_token = client.get(f"{API}{path}", headers=bearer)
        assert with_session.status_code == 200, f"{path} failed for the session: {with_session.text}"
        assert with_token.status_code == 200, f"{path} failed for the admin token: {with_token.text}"


def test_admin_scope_cannot_exceed_the_role():
    """An admin token on a viewer account is still a viewer."""
    from app.security import ROLE_PERMISSIONS, effective_permissions

    class _User:
        role = "viewer"

    granted = effective_permissions(_User(), frozenset({"admin"}))
    assert granted == ROLE_PERMISSIONS["viewer"]
    # The narrowing is the point: admin never invents a permission.
    assert granted <= ROLE_PERMISSIONS["viewer"]


def test_scope_catalogue_has_no_live_trading_scope():
    """The guarantee is an absence: no scope exists for trading or funds."""
    from app.routers.mcp_tokens import SCOPE_IDS

    for scope in SCOPE_IDS:
        for forbidden in ("live", "withdraw", "transfer", "key", "real"):
            assert forbidden not in scope, f"scope '{scope}' looks like a live-money scope"


def test_no_role_permission_reaches_real_money():
    """Even the broadest role cannot place a live order or move funds."""
    from app.security import ROLE_PERMISSIONS

    for role, perms in ROLE_PERMISSIONS.items():
        for p in perms:
            for forbidden in ("live", "withdraw", "transfer", "key"):
                assert forbidden not in p, f"role '{role}' holds live-money permission '{p}'"


def test_admin_scope_is_advertised_with_what_it_grants(client, admin):
    """The API tells the UI exactly what full admin control would grant."""
    headers = admin["headers"]
    body = client.get(f"{API}/integrations/tokens/scopes", headers=headers).json()

    ids = {s["id"] for s in body["scopes"]}
    assert "admin" in ids
    assert body["account_permissions"], "the account's permissions are not reported"
    assert set(body["admin_grants"]) == set(body["account_permissions"])


# ---------------------------------------------------------------------------
# Sidebar / navigation contract
# ---------------------------------------------------------------------------


def _shell_source() -> str:
    root = Path(__file__).resolve().parents[1]
    return (root / "apps" / "web" / "components" / "shell.tsx").read_text()


def test_sidebar_has_no_workspace_group():
    """Workspace items live in the account menu, not the sidebar."""
    shell = _shell_source()
    assert 'group: "Workspace"' not in shell
    for href in (
        "/integrations",
        "/settings/ai-providers",
        "/settings/profile",
        'href: "/settings"',
    ):
        # None of these may be a sidebar nav entry any more.
        assert f'{{ href: "{href.strip(chr(34))}", label' not in shell


def test_account_menu_holds_the_workspace_items():
    """The same pages are reachable from the user menu instead."""
    root = Path(__file__).resolve().parents[1]
    menu = (root / "apps" / "web" / "components" / "account-menu.tsx").read_text()
    for href in ("/settings/profile", "/integrations", "/settings/ai-providers", "/settings"):
        assert f'href: "{href}"' in menu, f"{href} is not in the account menu"
    # Notifications opens the panel rather than navigating to a page.
    assert "onOpenNotifications" in menu
