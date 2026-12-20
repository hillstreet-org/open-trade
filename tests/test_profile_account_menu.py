"""Account menu: profile edits, avatar handling and password change.

These cover the security-relevant behaviour, not just the happy path:
* one account can never edit another (there is no id in the request at all),
* an email change is unique and clears verification,
* a password change requires the current password and revokes other sessions,
* the avatar validator refuses non-https and oversized payloads.
"""

from __future__ import annotations

import pytest


def _register(client, email: str = "qa@example.com", password: str = "correct-horse-9", **kw):
    payload = {"email": email, "password": password, **kw}
    r = client.post("/api/v1/auth/register", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_profile_returns_own_account(client, trader):
    r = client.get("/api/v1/profile", headers=trader["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["email"] == "qa@example.com"
    assert body["id"] == trader["user"]["id"]
    assert "permissions" in body
    assert body["avatar_url"] is None


def test_profile_requires_auth(client):
    assert client.get("/api/v1/profile").status_code == 401


def test_update_display_name(client, trader):
    r = client.patch(
        "/api/v1/profile", headers=trader["headers"], json={"display_name": "  Kai  "}
    )
    assert r.status_code == 200, r.text
    assert r.json()["display_name"] == "Kai"
    # Persisted, not just echoed.
    assert client.get("/api/v1/profile", headers=trader["headers"]).json()["display_name"] == "Kai"


def test_blank_display_name_rejected(client, trader):
    r = client.patch("/api/v1/profile", headers=trader["headers"], json={"display_name": "   "})
    assert r.status_code == 422


def test_email_change_is_unique(client, trader):
    _register(client, email="other@example.com")
    r = client.patch(
        "/api/v1/profile", headers=trader["headers"], json={"email": "other@example.com"}
    )
    assert r.status_code == 409


def test_email_change_clears_verification(client, trader):
    from app.db import SessionLocal
    from app.models import User
    from datetime import datetime, timezone

    db = SessionLocal()
    try:
        u = db.get(User, trader["user"]["id"])
        u.email_verified_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()

    r = client.patch(
        "/api/v1/profile", headers=trader["headers"], json={"email": "New@Example.com"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "new@example.com"

    db = SessionLocal()
    try:
        assert db.get(User, trader["user"]["id"]).email_verified_at is None
    finally:
        db.close()


def test_avatar_accepts_https_and_data_uri(client, trader):
    for value in ("https://cdn.example.com/a.png", "data:image/png;base64,iVBORw0KGgo="):
        r = client.patch("/api/v1/profile", headers=trader["headers"], json={"avatar_url": value})
        assert r.status_code == 200, r.text
        assert r.json()["avatar_url"] == value


def test_avatar_rejects_http_and_oversize(client, trader):
    assert (
        client.patch(
            "/api/v1/profile", headers=trader["headers"], json={"avatar_url": "http://x/a.png"}
        ).status_code
        == 422
    )
    huge = "data:image/png;base64," + "A" * 400_001
    assert (
        client.patch(
            "/api/v1/profile", headers=trader["headers"], json={"avatar_url": huge}
        ).status_code
        == 422
    )


def test_avatar_can_be_cleared(client, trader):
    client.patch(
        "/api/v1/profile",
        headers=trader["headers"],
        json={"avatar_url": "https://cdn.example.com/a.png"},
    )
    r = client.patch("/api/v1/profile", headers=trader["headers"], json={"avatar_url": None})
    assert r.status_code == 200
    assert r.json()["avatar_url"] is None


def test_password_change_requires_current_password(client, trader):
    r = client.post(
        "/api/v1/profile/password",
        headers=trader["headers"],
        json={"current_password": "wrong-password", "new_password": "a-brand-new-secret-1"},
    )
    assert r.status_code == 400
    # Old password still works.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "qa@example.com", "password": "correct-horse-9"},
        ).status_code
        == 200
    )


def test_password_change_rejects_reuse(client, trader):
    r = client.post(
        "/api/v1/profile/password",
        headers=trader["headers"],
        json={"current_password": "correct-horse-9", "new_password": "correct-horse-9"},
    )
    assert r.status_code == 400


def test_password_change_rejects_short(client, trader):
    r = client.post(
        "/api/v1/profile/password",
        headers=trader["headers"],
        json={"current_password": "correct-horse-9", "new_password": "short"},
    )
    assert r.status_code == 422


def test_password_change_works_and_revokes_sessions(client, trader):
    from app.db import SessionLocal
    from app.models import RefreshToken
    from sqlalchemy import select

    # A second session, as if signed in on another device.
    second = client.post(
        "/api/v1/auth/login", json={"email": "qa@example.com", "password": "correct-horse-9"}
    ).json()

    db = SessionLocal()
    try:
        before_ids = {
            r.id
            for r in db.scalars(
                select(RefreshToken).where(RefreshToken.user_id == trader["user"]["id"])
            ).all()
        }
    finally:
        db.close()
    assert len(before_ids) >= 2, "expected at least two live sessions before the change"

    r = client.post(
        "/api/v1/profile/password",
        headers=trader["headers"],
        json={"current_password": "correct-horse-9", "new_password": "a-brand-new-secret-1"},
    )
    assert r.status_code == 204, r.text

    # New password signs in, old one does not.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "qa@example.com", "password": "a-brand-new-secret-1"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "qa@example.com", "password": "correct-horse-9"},
        ).status_code
        == 401
    )

    # Every refresh token that existed before the change is revoked, including
    # the other device's. (The successful re-login above legitimately minted a
    # new one, so compare against the ids captured beforehand.)
    db = SessionLocal()
    try:
        rows = db.scalars(
            select(RefreshToken).where(RefreshToken.user_id == trader["user"]["id"])
        ).all()
        assert rows, "expected refresh tokens to exist"
        pre_change = [r for r in rows if r.id in before_ids]
        assert pre_change, "expected the pre-change tokens to still be present"
        assert all(r.revoked_at is not None for r in pre_change)
    finally:
        db.close()

    # The other device's refresh token can no longer mint an access token.
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}
        ).status_code
        == 401
    )


def test_profile_cannot_target_another_user(client, trader):
    """There is no user id in the request, so a second account is untouched."""
    other = _register(client, email="second@example.com")
    client.patch("/api/v1/profile", headers=trader["headers"], json={"display_name": "Mine"})
    r = client.get("/api/v1/profile", headers=_auth_headers(other["access_token"]))
    assert r.json()["display_name"] != "Mine"


def test_profile_update_is_audited(client, trader):
    from app.db import SessionLocal
    from app.models import AuditLog
    from sqlalchemy import select

    client.patch("/api/v1/profile", headers=trader["headers"], json={"display_name": "Audited"})
    db = SessionLocal()
    try:
        actions = [
            a.action
            for a in db.scalars(
                select(AuditLog).where(AuditLog.user_id == trader["user"]["id"])
            ).all()
        ]
    finally:
        db.close()
    assert "profile.update" in actions


def test_avatar_never_logged_in_audit_detail(client, trader):
    from app.db import SessionLocal
    from app.models import AuditLog
    from sqlalchemy import select
    import json

    secretish = "data:image/png;base64,AAAABBBBCCCC"
    client.patch("/api/v1/profile", headers=trader["headers"], json={"avatar_url": secretish})
    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AuditLog).where(AuditLog.action == "profile.update")
        ).all()
        blob = json.dumps([r.detail for r in rows])
    finally:
        db.close()
    assert "AAAABBBBCCCC" not in blob
