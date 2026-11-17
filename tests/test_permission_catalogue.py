"""Every permission a route demands must exist in some role.

``/profile/login-activity`` required ``profile:read`` and
``/profile/sessions/{id}/revoke`` required ``profile:write``, but neither
string appeared in ``ROLE_PERMISSIONS``. ``require_permission`` therefore
denied *every* caller -- including admin -- so the login-activity page and
single-session revocation were dead on arrival, returning 403 to the account
owner who was supposed to use them.

A permission that no role holds is always a bug: either the route is
unreachable, or the role map is missing an entry. This test walks the real
routers and fails on any such orphan, so the next one is caught at CI time
instead of by a user hitting a 403.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.security import ROLE_PERMISSIONS

ROUTERS = Path(__file__).resolve().parents[1] / "apps" / "api" / "app" / "routers"

# require_permission("x") / require_permission('x')
_CALL = re.compile(r"require_permission\(\s*[\"']([a-z_]+:[a-z_]+)[\"']")


def _declared_permissions() -> set[str]:
    out: set[str] = set()
    for role in ROLE_PERMISSIONS.values():
        out |= role
    return out


def _required_permissions() -> dict[str, set[str]]:
    """Map each permission to the files that demand it."""
    found: dict[str, set[str]] = {}
    for path in sorted(ROUTERS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for perm in _CALL.findall(text):
            found.setdefault(perm, set()).add(path.name)
    return found


def test_routers_actually_declare_permissions():
    """Guard the premise: the scan must find real call sites.

    If the regex stops matching (a refactor to a different helper), the orphan
    test below would pass vacuously.
    """
    required = _required_permissions()
    assert required, "no require_permission(...) call sites were found"
    assert "market:read" in required, sorted(required)


def test_no_route_requires_a_permission_no_role_holds():
    """The regression: an orphan permission makes a route unreachable."""
    declared = _declared_permissions()
    orphans = {
        perm: sorted(files)
        for perm, files in _required_permissions().items()
        if perm not in declared
    }
    assert not orphans, (
        "these permissions are required by a route but held by no role, so the "
        f"route can never be reached: {orphans}"
    )


@pytest.mark.parametrize("role", ["viewer", "trader", "admin"])
def test_every_role_can_read_its_own_profile(role):
    """Login activity and session listing are self-service, not privileged.

    Every signed-in account must be able to see its own sign-in history --
    that is the whole point of the page.
    """
    assert "profile:read" in ROLE_PERMISSIONS[role], role


@pytest.mark.parametrize("role", ["trader", "admin"])
def test_roles_that_can_trade_can_also_revoke_their_own_sessions(role):
    """Revoking one of your own sessions is not an admin action."""
    assert "profile:write" in ROLE_PERMISSIONS[role], role


def test_viewer_cannot_revoke_sessions():
    """A read-only account must not be able to end sessions."""
    assert "profile:write" not in ROLE_PERMISSIONS["viewer"]
