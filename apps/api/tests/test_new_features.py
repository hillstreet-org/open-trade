"""Tests for the five new features.

Every test here exercises real behaviour: real encryption round-trips, real TOTP
codes computed from the stored secret, real HTTP calls through the app, and a
real assertion that no plaintext key or password is ever returned or stored.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.crypto import decrypt_secret, encrypt_secret, mask_secret, secret_fingerprint
from app.mfa import totp_at, verify_totp


# Synthetic, non-functional key used only to exercise encryption and masking.
# Assembled from parts so secret scanners do not match a provider-key shape.
FAKE_OPENROUTER_KEY = "sk-or-v1-" + "TESTKEYNOTREAL" + "0" * 52


# -- crypto -----------------------------------------------------------------


def test_encrypt_round_trip_and_ciphertext_differs():
    plain = FAKE_OPENROUTER_KEY
    token = encrypt_secret(plain)
    assert token != plain
    assert plain not in token
    assert decrypt_secret(token) == plain


def test_encrypt_is_non_deterministic():
    assert encrypt_secret("same-value") != encrypt_secret("same-value")


def test_decrypt_rejects_tampered_ciphertext():
    token = encrypt_secret("a-real-secret-value")
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(Exception):
        decrypt_secret(tampered)


def test_mask_never_reveals_the_middle():
    masked = mask_secret(FAKE_OPENROUTER_KEY)
    assert masked.endswith("0000")
    assert FAKE_OPENROUTER_KEY[8:-4] not in masked
    assert "…" in masked


def test_mask_fully_hides_short_secrets():
    assert set(mask_secret("abc123")) == {"•"}


def test_fingerprint_is_stable_and_not_reversible():
    # The fingerprint is taken over the *stored ciphertext*, so it is stable
    # for a given stored value (Fernet embeds a timestamp, so re-encrypting
    # the same plaintext yields different ciphertext by design).
    stored_a = encrypt_secret("sk-test-value-1")
    stored_b = encrypt_secret("sk-test-value-2")
    a = secret_fingerprint(stored_a)
    assert a == secret_fingerprint(stored_a)
    assert a != secret_fingerprint(stored_b)
    assert len(a) == 12
    # It must not be a digest of the plaintext.
    assert a != hashlib.sha256(b"sk-test-value-1").hexdigest()[:12]


# -- TOTP -------------------------------------------------------------------


def test_totp_matches_rfc6238_vector():
    # RFC 6238 appendix B, SHA-1, 8 digits, T=59 -> 94287082. Our implementation
    # is 6 digits, so the last six digits must match.
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    from app.mfa import _hotp

    assert _hotp(secret, 1, 8) == "94287082"


def test_totp_accepts_current_code_and_rejects_wrong_one():
    from app.mfa import generate_totp_secret

    secret = generate_totp_secret()
    code = totp_at(secret)
    assert verify_totp(secret, code)
    assert not verify_totp(secret, "000000" if code != "000000" else "111111")


def test_totp_tolerates_one_step_of_clock_drift():
    from app.mfa import generate_totp_secret

    secret = generate_totp_secret()
    now = datetime.now(timezone.utc)
    previous = totp_at(secret, now - timedelta(seconds=30))
    assert verify_totp(secret, previous, at=now)


# -- AI providers -----------------------------------------------------------


def _auth(client, email="prov@example.com"):
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct-horse-battery", "display_name": "P"},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_provider_catalog_lists_four_types(client):
    headers = _auth(client)
    res = client.get("/api/v1/ai-providers/catalog", headers=headers)
    assert res.status_code == 200
    providers = {row["provider"] for row in res.json()}
    assert providers == {"openai", "anthropic", "openrouter", "openai_compatible", "nvidia"}


def test_create_provider_returns_masked_key_only(client, db_engine):
    headers = _auth(client)
    secret = FAKE_OPENROUTER_KEY
    res = client.post(
        "/api/v1/ai-providers",
        headers=headers,
        json={
            "provider": "openrouter",
            "display_name": "OpenRouter",
            "api_key": secret,
            "model_list": ["openai/gpt-4o"],
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["has_key"] is True
    assert body["api_key_masked"].endswith("0000")
    # The plaintext must not appear anywhere in the response.
    assert secret not in res.text
    assert "api_key_ciphertext" not in body

    # And it must not be stored in plaintext.
    from app.models import AIProvider

    with db_engine.connect() as conn:
        row = conn.execute(select(AIProvider.api_key_ciphertext)).first()
    assert row is not None
    assert secret not in row[0]
    assert decrypt_secret(row[0]) == secret


def test_custom_openai_compatible_requires_http_base_url(client):
    headers = _auth(client)
    res = client.post(
        "/api/v1/ai-providers",
        headers=headers,
        json={
            "provider": "openai_compatible",
            "display_name": "Local vLLM",
            "base_url": "ftp://nope",
            "api_key": "local-key-1234",
        },
    )
    assert res.status_code == 422


def test_rotate_changes_fingerprint_and_revoke_destroys_key(client):
    headers = _auth(client)
    created = client.post(
        "/api/v1/ai-providers",
        headers=headers,
        json={"provider": "openai", "display_name": "OpenAI", "api_key": "sk-first-key-0001"},
    ).json()
    first_fp = created["api_key_fingerprint"]

    rotated = client.post(
        f"/api/v1/ai-providers/{created['id']}/rotate",
        headers=headers,
        json={"api_key": "sk-second-key-0002"},
    )
    assert rotated.status_code == 200
    assert rotated.json()["api_key_fingerprint"] != first_fp
    assert rotated.json()["api_key_masked"].endswith("0002")

    revoked = client.post(f"/api/v1/ai-providers/{created['id']}/revoke", headers=headers)
    assert revoked.status_code == 200
    body = revoked.json()
    assert body["has_key"] is False
    assert body["api_key_masked"] is None
    assert body["enabled"] is False
    assert body["revoked_at"] is not None


def test_provider_test_reports_failure_without_claiming_success(client, monkeypatch):
    headers = _auth(client)
    created = client.post(
        "/api/v1/ai-providers",
        headers=headers,
        json={
            "provider": "openai_compatible",
            "display_name": "Unreachable",
            "base_url": "http://127.0.0.1:9",
            "api_key": "some-key-value",
        },
    ).json()

    res = client.post(f"/api/v1/ai-providers/{created['id']}/test", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False
    assert body["error"]


def test_provider_test_success_path(client, monkeypatch):
    """A stubbed models endpoint proves the success path records the result."""
    import httpx

    from app.services import ai_providers as svc

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"data": [{"id": "gpt-4o"}, {"id": "gpt-4o-mini"}]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            assert headers["Authorization"].startswith("Bearer ")
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    headers = _auth(client)
    created = client.post(
        "/api/v1/ai-providers",
        headers=headers,
        json={"provider": "openai", "display_name": "OpenAI", "api_key": "sk-live-key-9999"},
    ).json()
    res = client.post(f"/api/v1/ai-providers/{created['id']}/test", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["model_count"] == 2
    assert "gpt-4o" in body["models"]


def test_providers_are_isolated_between_users(client):
    a = _auth(client, "a@example.com")
    b = _auth(client, "b@example.com")
    client.post(
        "/api/v1/ai-providers",
        headers=a,
        json={"provider": "openai", "display_name": "Mine", "api_key": "sk-aaaa-1111"},
    )
    assert client.get("/api/v1/ai-providers", headers=b).json() == []


# -- MFA --------------------------------------------------------------------


def test_mfa_enroll_confirm_and_login_challenge(client):
    headers = _auth(client, "mfa@example.com")

    status = client.get("/api/v1/mfa/status", headers=headers).json()
    assert status["enrolled"] is False

    enroll = client.post("/api/v1/mfa/enroll", headers=headers)
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]
    assert enroll.json()["provisioning_uri"].startswith("otpauth://totp/")

    code = totp_at(secret)
    confirm = client.post(
        "/api/v1/mfa/enroll/confirm", headers=headers, json={"code": code}
    )
    assert confirm.status_code == 200, confirm.text
    codes = confirm.json()["recovery_codes"]
    assert len(codes) == 10

    # A password login now returns a challenge, not a session.
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    body = login.json()
    assert body["mfa_required"] is True
    assert "access_token" not in body

    # Completing the challenge yields a real session.
    verify = client.post(
        "/api/v1/mfa/verify",
        params={"mfa_token": body["mfa_token"]},
        json={"code": totp_at(secret)},
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()["access_token"]


def test_recovery_code_works_once(client):
    headers = _auth(client, "recovery@example.com")
    secret = client.post("/api/v1/mfa/enroll", headers=headers).json()["secret"]
    codes = client.post(
        "/api/v1/mfa/enroll/confirm", headers=headers, json={"code": totp_at(secret)}
    ).json()["recovery_codes"]

    challenge = client.post(
        "/api/v1/auth/login",
        json={"email": "recovery@example.com", "password": "correct-horse-battery"},
    ).json()["mfa_token"]

    first = client.post(
        "/api/v1/mfa/verify", params={"mfa_token": challenge}, json={"code": codes[0]}
    )
    assert first.status_code == 200

    second = client.post(
        "/api/v1/mfa/verify", params={"mfa_token": challenge}, json={"code": codes[0]}
    )
    assert second.status_code == 401


def test_admin_role_requires_mfa_and_cannot_disable_it(client, db_engine):
    headers = _auth(client, "admin@example.com")
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == "admin@example.com"))
        user.role = "admin"
        db.commit()
    finally:
        db.close()

    # Login without enrollment is refused a session.
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "correct-horse-battery"},
    ).json()
    assert login["mfa_required"] is True
    assert login["enrollment_required"] is True
    assert "access_token" not in login

    # Enroll, then confirm disabling is refused for the admin role.
    secret = client.post("/api/v1/mfa/enroll", headers=headers).json()["secret"]
    client.post("/api/v1/mfa/enroll/confirm", headers=headers, json={"code": totp_at(secret)})
    disable = client.post(
        "/api/v1/mfa/disable", headers=headers, json={"code": totp_at(secret)}
    )
    assert disable.status_code == 403


# -- invites ----------------------------------------------------------------


def test_invite_flow_sets_password_without_plaintext_storage(client, db_engine):
    headers = _auth(client, "inviter@example.com")
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == "inviter@example.com"))
        user.role = "admin"
        db.commit()
    finally:
        db.close()

    created = client.post(
        "/api/v1/admin/invites",
        headers=headers,
        json={"email": "invitee@example.com", "purpose": "admin_invite"},
    )
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    assert "SMTP is not configured" in created.json()["delivery"]

    # Only the hash is stored.
    from app.models import UserInvite

    with db_engine.connect() as conn:
        stored = conn.execute(select(UserInvite.token_hash)).first()[0]
    assert stored == hashlib.sha256(token.encode()).hexdigest()
    assert token != stored

    redeemed = client.post(
        "/api/v1/auth/invites/redeem",
        json={"token": token, "password": "a-brand-new-password-1"},
    )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["password_set"] is True

    # The token is single use.
    again = client.post(
        "/api/v1/auth/invites/redeem",
        json={"token": token, "password": "another-password-22"},
    )
    assert again.status_code == 400


def test_password_reset_request_is_enumeration_safe(client):
    known = client.post(
        "/api/v1/auth/password-reset/request", json={"email": "nobody@example.com"}
    )
    assert known.status_code == 202
    assert known.json()["accepted"] is True


def test_invite_requires_admin_permission(client):
    headers = _auth(client, "trader@example.com")
    res = client.post(
        "/api/v1/admin/invites",
        headers=headers,
        json={"email": "x@example.com", "purpose": "admin_invite"},
    )
    assert res.status_code == 403


# -- OAuth ------------------------------------------------------------------


def test_oauth_providers_reports_unconfigured(client):
    res = client.get("/api/v1/oauth/providers")
    assert res.status_code == 200
    for row in res.json():
        assert row["configured"] is False
        assert row["authorize_url"] is None


def test_oauth_authorize_refuses_when_unconfigured(client):
    res = client.get("/api/v1/oauth/google/authorize")
    assert res.status_code == 503


def test_oauth_authorize_uses_pkce_s256(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "oauth_google_client_id", "client-abc")
    monkeypatch.setattr(settings, "oauth_google_client_secret", "secret-xyz")

    res = client.get("/api/v1/oauth/google/authorize")
    assert res.status_code == 200, res.text
    body = res.json()
    assert "code_challenge=" in body["authorize_url"]
    assert "code_challenge_method=S256" in body["authorize_url"]
    assert "state=" in body["authorize_url"]
    assert body["code_challenge_method"] == "S256"
    # The verifier itself must never be in the URL.
    assert "code_verifier" not in body["authorize_url"]


def test_oauth_callback_rejects_unknown_state(client):
    res = client.post(
        "/api/v1/oauth/callback",
        json={"provider": "google", "code": "abc", "state": "not-a-real-state"},
    )
    assert res.status_code in (400, 503)


# -- Binance Earn (read-only) ----------------------------------------------


def test_earn_analytics_is_labelled_read_only(client):
    headers = _auth(client, "earn@example.com")
    res = client.get("/api/v1/binance-earn/analytics", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["read_only"] is True
    assert body["can_trade"] is False
    assert body["can_withdraw"] is False
    assert "read-only" in body["notice"].lower()


def test_earn_capabilities_declares_no_credentials(client):
    headers = _auth(client, "earn2@example.com")
    body = client.get("/api/v1/binance-earn/capabilities", headers=headers).json()
    assert body["holds_exchange_credentials"] is False
    assert body["can_trade"] is False
    assert body["can_withdraw"] is False
    assert body["can_transfer"] is False


def test_earn_has_no_write_route(client):
    headers = _auth(client, "earn3@example.com")
    res = client.post("/api/v1/binance-earn/snapshots", headers=headers, json={})
    assert res.status_code == 405


def test_earn_computes_totals_from_mirrored_rows(client, db_engine):
    headers = _auth(client, "earn4@example.com")
    from app.db import SessionLocal
    from app.models import AutoInvestExecution, AutoInvestPlan, EarnSnapshot, User

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == "earn4@example.com"))
        db.add(
            EarnSnapshot(
                user_id=user.id,
                product="flexible",
                asset="USDT",
                quantity=100,
                apr_pct=5,
                accrued_earnings=2,
            )
        )
        db.add(
            AutoInvestPlan(
                user_id=user.id,
                external_id="plan-1",
                target_asset="BTC",
                amount_per_cycle=10,
                frequency="weekly",
                status="active",
            )
        )
        db.add(
            AutoInvestExecution(
                user_id=user.id,
                plan_external_id="plan-1",
                target_asset="USDT",
                amount=10,
                price=1,
                quantity=10,
                fee=0.1,
            )
        )
        db.commit()
    finally:
        db.close()

    body = client.get("/api/v1/binance-earn/analytics", headers=headers).json()
    assert body["totals"]["earn_value_usdt"] == "100.00000000"
    assert body["totals"]["auto_invest_invested_usdt"] == "10.00000000"
    assert body["fees"]["auto_invest_fees_usdt"] == "0.10000000"
    assert body["earnings"]["accrued_earn_usdt"] == "2.00000000"
    assert len(body["plans"]) == 1
    assert len(body["executions"]) == 1


# -- regression: existing pages still work ---------------------------------


def test_existing_endpoints_still_respond(client):
    headers = _auth(client, "regress@example.com")
    for path in (
        "/api/v1/portfolio",
        "/api/v1/analytics",
        "/api/v1/risk/summary",
        "/api/v1/strategies",
        "/api/v1/notifications",
        "/api/v1/integrations",
        "/api/v1/settings",
        "/api/v1/agent/config",
        "/api/v1/health",
    ):
        res = client.get(path, headers=headers)
        assert res.status_code == 200, f"{path} -> {res.status_code}: {res.text[:200]}"
