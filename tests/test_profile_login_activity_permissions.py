"""Login activity and session revocation must be reachable by their own user.

Regression guard for a real defect: ``routers/profile.py`` guards
``GET /profile/login-activity`` with ``require_permission("profile:read")`` and
``POST /profile/sessions/{id}/revoke`` with ``require_permission("profile:write")``
-- but no role in ``ROLE_PERMISSIONS`` granted either. Both routes therefore
answered 403 for every account, so the Profile & password page could never load
the login history and a session could never be revoked from the UI.

These tests fail on the old permission table and pass once the two self-scoped
permissions are granted to every role. They assert behaviour through the HTTP
layer, not just the table, so a future change that drops the grant is caught
where it actually matters.
"""

from __future__ import annotations

import pytest

from app.security import ROLE_PERMISSIONS, permissions_for


# -- the permission table itself --------------------------------------------

@pytest.mark.parametrize("role", ["viewer", "trader", "admin"])
def test_every_role_can_read_and_write_its_own_profile(role):
    """A self-scoped permission must be held by every role, or the page 403s."""
    perms = permissions_for(role)
    assert "profile:read" in perms, f"{role} cannot read its own profile/login activity"
    assert "profile:write" in perms, f"{role} cannot revoke its own sessions"


def test_no_route_requires_a_permission_no_role_holds():
    """Every permission the code requires must be granted to at least one role.

    This is the general form of the defect: a ``require_permission("x")`` whose
    ``x`` appears in no role is an unreachable route, and nothing at runtime
    says so -- it just 403s.
    """
    import re
    from pathlib import Path

    routers = Path(__file__).resolve().parents[1] / "apps" / "api" / "app" / "routers"
    required: set[str] = set()
    for path in routers.glob("*.py"):
        required.update(re.findall(r'require_permission\(\s*"([^"]+)"', path.read_text()))

    granted: set[str] = set()
    for perms in ROLE_PERMISSIONS.values():
        granted |= perms

    orphaned = sorted(required - granted)
    assert not orphaned, (
        "these permissions are required by a route but granted to no role, so the "
        f"route can only ever answer 403: {orphaned}"
    )


# -- through the HTTP layer --------------------------------------------------

def test_login_activity_is_reachable_by_a_trader(client, trader):
    r = client.get("/api/v1/profile/login-activity", headers=trader["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    # Shape the Profile & password page consumes.
    assert set(body) >= {"current", "sessions", "activity"}
    assert isinstance(body["activity"], list)


def test_login_activity_records_a_successful_sign_in(client, trader):
    """A sign-in must leave an entry, or the page has nothing to show."""
    r = client.get("/api/v1/profile/login-activity", headers=trader["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["activity"], "no login activity recorded for a signed-in user"


def test_a_failed_sign_in_is_recorded(client, trader):
    """A wrong password must be visible, so the owner can spot an attempt."""
    client.post(
        "/api/v1/auth/login",
        json={"email": "qa@example.com", "password": "definitely-not-the-password"},
    )
    r = client.get("/api/v1/profile/login-activity", headers=trader["headers"])
    assert r.status_code == 200, r.text
    outcomes = {a["outcome"] for a in r.json()["activity"]}
    # The stored outcome token is "failure" (see login_activity.record_login).
    assert "failure" in outcomes, f"no failed attempt recorded; outcomes={outcomes}"


def test_login_activity_requires_auth(client):
    assert client.get("/api/v1/profile/login-activity").status_code == 401


def test_revoke_one_session_is_reachable_by_a_trader(client, trader):
    """Revoking must reach the handler, not 403 before it.

    An unknown id is the cheapest way to prove the route is reachable: the
    handler answers honestly (revoked 0) instead of the permission layer
    refusing with 403.
    """
    r = client.post(
        "/api/v1/profile/sessions/act_does_not_exist/revoke", headers=trader["headers"]
    )
    assert r.status_code != 403, r.text
    assert r.status_code == 200, r.text
    assert r.json()["revoked"] == 0


def test_revoke_all_other_sessions(client, trader):
    r = client.post("/api/v1/profile/sessions/revoke-all", headers=trader["headers"])
    assert r.status_code == 200, r.text
    assert "revoked" in r.json()
