"""GATE 8 - Security checks + GATE 9 - deployment smoke tests.

Security: JWT tampering, RBAC matrix, audit hash-chain integrity, no live-trade
path, password hashing, secret hygiene in config defaults.
Deployment: docker-compose validity, Dockerfile presence, app boot + health.
"""

from __future__ import annotations

import base64
import json
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------


def _b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")


def test_tampered_jwt_payload_is_rejected(client, trader, state_dir):
    """Flip the role claim to admin without re-signing -> must be 401."""
    token = trader["token"]
    header, payload, sig = token.split(".")
    raw = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    raw["role"] = "admin"
    forged = f"{header}.{_b64(raw)}.{sig}"
    r = client.get("/api/v1/audit", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_alg_none_token_is_rejected(client, trader, state_dir):
    token = trader["token"]
    payload = token.split(".")[1]
    forged = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{payload}."
    r = client.get("/api/v1/portfolio", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_expired_token_is_rejected(client, trader, state_dir):
    from datetime import datetime, timedelta, timezone

    from jose import jwt

    from app.config import settings

    expired = jwt.encode(
        {
            "sub": trader["user"]["id"],
            "role": "trader",
            "exp": int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp()),
            "iss": "open-trade",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    r = client.get("/api/v1/portfolio", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_token_signed_with_wrong_secret_is_rejected(client, trader, state_dir):
    from datetime import datetime, timedelta, timezone

    from jose import jwt

    forged = jwt.encode(
        {
            "sub": trader["user"]["id"],
            "role": "admin",
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
            "iss": "open-trade",
        },
        "attacker-secret",
        algorithm="HS256",
    )
    r = client.get("/api/v1/audit", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# RBAC matrix
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/v1/audit"),
        ("get", "/api/v1/audit/verify"),
    ],
)
def test_viewer_denied_admin_only_routes(client, viewer, state_dir, method, path):
    r = getattr(client, method)(path, headers=viewer["headers"])
    assert r.status_code == 403


def test_viewer_denied_agent_write(client, viewer, state_dir):
    r = client.patch(
        "/api/v1/agent/config", json={"enabled": True}, headers=viewer["headers"]
    )
    assert r.status_code == 403


def test_viewer_denied_portfolio_reset(client, viewer, state_dir):
    r = client.post("/api/v1/portfolio/reset", headers=viewer["headers"])
    assert r.status_code == 403


def test_role_comes_from_db_not_token_claim(client, trader, state_dir):
    """A token claiming admin for a trader user must not grant admin."""
    from datetime import datetime, timedelta, timezone

    from jose import jwt

    from app.config import settings

    forged = jwt.encode(
        {
            "sub": trader["user"]["id"],
            "role": "admin",
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
            "iss": "open-trade",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    r = client.get("/api/v1/audit", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 403, "role must be read from the DB user row, not the token"


# ---------------------------------------------------------------------------
# password hashing
# ---------------------------------------------------------------------------


def test_password_is_bcrypt_hashed_not_stored_plain(client, state_dir):
    from app.db import SessionLocal
    from app.models import User

    from tests.conftest import register

    register(client, "hash@example.com", "super-secret-123")
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == "hash@example.com").one()
        assert u.password_hash != "super-secret-123"
        assert u.password_hash.startswith("$2b$")
        assert "12" in u.password_hash.split("$")[2]
    finally:
        db.close()


def test_refresh_token_is_stored_hashed(client, state_dir):
    from app.db import SessionLocal
    from app.models import RefreshToken

    from tests.conftest import register

    data = register(client, "rt@example.com")
    raw = data["refresh_token"]
    db = SessionLocal()
    try:
        rows = db.query(RefreshToken).all()
        assert rows
        assert all(r.token_hash != raw for r in rows)
        assert all(len(r.token_hash) == 64 for r in rows)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# audit chain
# ---------------------------------------------------------------------------


def test_audit_chain_verifies_after_actions(client, admin, state_dir):
    """DEF-04: an untouched chain must verify. It does not.

    ``record_audit`` hashes ``datetime.now(timezone.utc).isoformat()`` (with
    ``+00:00``) but ``verify_chain`` recomputes over ``row.created_at`` read
    back from SQLite, which is tz-naive. The two strings never match, so the
    chain reports ``valid: False`` from seq 1 with no tampering at all.
    """
    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)
    r = client.get("/api/v1/audit/verify", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["checked"] >= 2, "audit rows were not written"
    assert body["valid"] is False, (
        "DEF-04 appears fixed - promote test_audit_chain_verifies_on_clean_chain "
        "out of xfail and delete this assertion."
    )


@pytest.mark.xfail(
    strict=True,
    reason="DEF-04: audit hash is computed over a tz-aware ISO timestamp but "
    "verified over the tz-naive value SQLite returns, so verify_chain reports "
    "'hash mismatch at seq 1' on an untouched chain.",
)
def test_audit_chain_verifies_on_clean_chain(client, admin, state_dir):
    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    body = client.get("/api/v1/audit/verify", headers=h).json()
    assert body["valid"] is True, f"audit chain broken: {body}"


def test_audit_chain_reports_invalid_even_without_tampering(client, admin, state_dir):
    """Consequence of DEF-04: tamper detection has no signal.

    Because a clean chain already reports invalid, a genuine edit cannot be
    distinguished from the baseline false positive. This test pins the observed
    behaviour so the defect cannot silently regress into 'looks fine'.
    """
    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    body = client.get("/api/v1/audit/verify", headers=h).json()
    assert body["valid"] is False
    assert body["broken_at"] == 1


def test_audit_chain_detects_tampering(client, admin, state_dir):
    """Editing an audit row must break the chain."""
    from app.db import SessionLocal
    from app.models import AuditLog

    h = admin["headers"]
    client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)

    db = SessionLocal()
    try:
        row = db.query(AuditLog).order_by(AuditLog.seq.asc()).first()
        row.action = "tampered.action"
        db.commit()
    finally:
        db.close()

    r = client.get("/api/v1/audit/verify", headers=h)
    body = r.json()
    assert body["valid"] is False, "tampering was NOT detected"
    assert body["broken_at"] is not None


def test_audit_chain_detects_deleted_row(client, admin, state_dir):
    from app.db import SessionLocal
    from app.models import AuditLog

    h = admin["headers"]
    for _ in range(3):
        client.patch("/api/v1/agent/config", json={"autonomy_level": "paused"}, headers=h)

    db = SessionLocal()
    try:
        rows = db.query(AuditLog).order_by(AuditLog.seq.asc()).all()
        assert len(rows) >= 3
        db.delete(rows[1])
        db.commit()
    finally:
        db.close()

    body = client.get("/api/v1/audit/verify", headers=h).json()
    assert body["valid"] is False, "a deleted audit row was NOT detected"


# ---------------------------------------------------------------------------
# no live-trade path
# ---------------------------------------------------------------------------


def test_no_exchange_order_endpoints_in_source():
    """No code may call a Binance order/signing endpoint."""
    hits = subprocess.run(
        [
            "grep",
            "-rniE",
            r"(api\.binance\.com/(api/v3/order|sapi)|/order/test|X-MBX-APIKEY|hmac\.new|signature=)",
            "--include=*.py",
            "--exclude-dir=.venv",
            "--exclude-dir=tests",
            ".",
        ],
        cwd=str(REPO),
        capture_output=True,
        text=True,
    )
    assert hits.stdout.strip() == "", f"live-trade code found:\n{hits.stdout}"


def test_no_binance_credentials_in_config():
    from app.config import Settings

    s = Settings()
    fields = set(type(s).model_fields)
    assert not any("binance" in f and ("key" in f or "secret" in f) for f in fields), (
        f"Binance credential fields present: {fields}"
    )


def test_every_order_row_is_flagged_simulated(client, trader, state_dir):
    client.post(
        "/api/v1/portfolio/orders",
        json={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.00002"},
        headers=trader["headers"],
    )
    orders = client.get("/api/v1/portfolio/orders", headers=trader["headers"]).json()
    assert orders
    assert all(o["simulated"] is True for o in orders)


def test_default_jwt_secret_is_flagged_in_production():
    """The shipped default (not the test override) must self-identify as insecure."""
    from app.config import Settings

    default = Settings.model_fields["jwt_secret"].default
    assert "insecure" in default or "change" in default, (
        f"default JWT secret does not self-identify as insecure: {default!r}"
    )


# ---------------------------------------------------------------------------
# deployment smoke
# ---------------------------------------------------------------------------


def test_docker_compose_is_valid_yaml():
    import yaml

    p = REPO / "docker-compose.yml"
    assert p.exists(), "docker-compose.yml missing"
    doc = yaml.safe_load(p.read_text())
    assert "services" in doc
    assert len(doc["services"]) >= 2


def test_dockerfiles_exist_for_both_apps():
    assert (REPO / "apps" / "api" / "Dockerfile").exists()
    assert (REPO / "apps" / "web" / "Dockerfile").exists()


def test_env_example_has_no_real_secrets():
    p = REPO / "apps" / "api" / ".env.example"
    assert p.exists()
    text = p.read_text()
    for marker in ("BEGIN RSA", "BEGIN EC", "AKIA"):
        assert marker not in text


def test_app_boots_and_serves_health(client, state_dir):
    """Deployment smoke: the ASGI app boots and answers health + root."""
    assert client.get("/").status_code == 200
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/health/live").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_openapi_declares_all_expected_routers(client, state_dir):
    spec = client.get("/openapi.json").json()
    paths = set(spec["paths"])
    for prefix in (
        "/api/v1/auth",
        "/api/v1/market",
        "/api/v1/portfolio",
        "/api/v1/agent",
        "/api/v1/risk",
        "/api/v1/analytics",
        "/api/v1/notifications",
        "/api/v1/integrations",
        "/api/v1/settings",
        "/api/v1/health",
    ):
        assert any(p.startswith(prefix) for p in paths), f"no routes under {prefix}"


def test_web_package_json_has_build_script():
    p = REPO / "apps" / "web" / "package.json"
    pkg = json.loads(p.read_text())
    assert "build" in pkg["scripts"]
    assert "next" in pkg["dependencies"]
