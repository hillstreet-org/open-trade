"""MFA enrollment must be reachable by the accounts that are forced into it.

Two defects, both found by trying to sign in to a real admin account:

1. **Hard lockout.** ``login`` refuses to issue a session to an MFA-mandatory
   account that has not enrolled -- correctly, since a password alone is not
   enough for an admin. But ``/mfa/enroll`` required a normal session, so the
   only credential such a user could obtain (the short-lived challenge token)
   was accepted by no enrollment route. The dashboard sent them to
   ``/settings/profile``, where every call answered 401. There was no way out
   through the UI at all.

2. **Invisible MFA sessions.** ``/mfa/verify`` issued a refresh token without
   recording a login-activity row, so an MFA session never appeared in the
   owner's session list and could not be revoked.
"""

from __future__ import annotations

import pyotp
import pytest

from app.mfa import issue_mfa_challenge

PASSWORD = "lockout-admin-pass-1"


@pytest.fixture()
def unenrolled_admin(client, state_dir):
    """An admin who must use MFA but has not enrolled yet."""
    from app.db import SessionLocal
    from app.models import User
    from app.security import hash_password

    db = SessionLocal()
    try:
        u = User(
            email="lockout-admin@example.com",
            display_name="Lockout Admin",
            password_hash=hash_password(PASSWORD),
            role="admin",
            mfa_required=True,
            # mfa_enrolled is derived from totp_enrolled_at + the secret, so
            # leaving both unset is what "not enrolled" means.
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return {"id": u.id, "email": u.email}
    finally:
        db.close()


def _login(client):
    return client.post(
        "/api/v1/auth/login",
        json={"email": "lockout-admin@example.com", "password": PASSWORD},
    )


def test_login_returns_challenge_not_session_for_unenrolled_admin(client, unenrolled_admin):
    """The premise: no session is issued, only a challenge token."""
    res = _login(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("mfa_required") is True
    assert body.get("enrollment_required") is True
    assert "access_token" not in body, "an unenrolled admin must not get a session"
    assert body.get("mfa_token")


def test_enrollment_is_reachable_with_the_challenge_token(client, unenrolled_admin):
    """The fix: the challenge token can bootstrap enrollment.

    Before the fix this answered 401 and the account was permanently locked out.
    """
    token = issue_mfa_challenge(_user(unenrolled_admin))
    res = client.post("/api/v1/mfa/enroll", headers={"X-MFA-Challenge": token})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["secret"]
    assert body["provisioning_uri"].startswith("otpauth://")


def test_full_enrollment_then_login_succeeds(client, unenrolled_admin):
    """End to end: enroll with the challenge token, then sign in with a code."""
    token = issue_mfa_challenge(_user(unenrolled_admin))

    enroll = client.post("/api/v1/mfa/enroll", headers={"X-MFA-Challenge": token})
    assert enroll.status_code == 200, enroll.text
    secret = enroll.json()["secret"]

    confirm = client.post(
        "/api/v1/mfa/enroll/confirm",
        headers={"X-MFA-Challenge": token},
        json={"code": pyotp.TOTP(secret).now()},
    )
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["enrolled"] is True
    assert len(confirm.json()["recovery_codes"]) == 10

    login = _login(client)
    assert login.status_code == 200, login.text
    challenge = login.json()["mfa_token"]

    verify = client.post(
        f"/api/v1/mfa/verify?mfa_token={challenge}",
        json={"code": pyotp.TOTP(secret).now()},
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()["access_token"]


def test_enroll_without_any_credential_is_refused(client, unenrolled_admin):
    """The bootstrap must not be open to anonymous callers."""
    res = client.post("/api/v1/mfa/enroll")
    assert res.status_code == 401


def test_challenge_token_is_not_accepted_as_a_session(client, unenrolled_admin):
    """A challenge token must not work as a bearer access token."""
    token = issue_mfa_challenge(_user(unenrolled_admin))
    res = client.get(
        "/api/v1/profile/login-activity",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 401, "a challenge token must never authenticate a session"


def test_mfa_login_records_a_revocable_session(client, unenrolled_admin):
    """An MFA session must appear in login activity, so it can be revoked."""
    token = issue_mfa_challenge(_user(unenrolled_admin))
    enroll = client.post("/api/v1/mfa/enroll", headers={"X-MFA-Challenge": token})
    secret = enroll.json()["secret"]
    client.post(
        "/api/v1/mfa/enroll/confirm",
        headers={"X-MFA-Challenge": token},
        json={"code": pyotp.TOTP(secret).now()},
    )

    challenge = _login(client).json()["mfa_token"]
    verify = client.post(
        f"/api/v1/mfa/verify?mfa_token={challenge}",
        json={"code": pyotp.TOTP(secret).now()},
    )
    assert verify.status_code == 200, verify.text
    access = verify.json()["access_token"]

    activity = client.get(
        "/api/v1/profile/login-activity",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert activity.status_code == 200, activity.text
    payload = activity.json()
    rows = payload["activity"]
    assert rows, "the MFA login left no login-activity row"
    assert any(r.get("outcome") == "success" for r in rows)
    # The session must also be listed as revocable, not just present in history.
    assert payload["sessions"], "the MFA session is not listed as an active session"
    assert payload["current"] is not None, "the MFA session is not marked current"


def _user(ref):
    """Re-load the ORM user for the challenge helper."""
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        return db.get(User, ref["id"])
    finally:
        db.close()
