"""TOTP two-factor authentication and recovery codes.

Design
------
* **RFC 6238 TOTP**, 6 digits, 30-second step, SHA-1 (what every authenticator
  app implements). A code is accepted one step either side of now so a slightly
  wrong device clock does not lock a legitimate user out.
* **The secret is encrypted at rest** (``crypto.encrypt_secret``) and referenced
  by name in ``users.totp_secret_ref``. It is returned exactly once, at
  enrollment, so the user can scan it; it is never readable again.
* **Recovery codes are hashed** with SHA-256 and single-use. Ten are issued at
  enrollment; the plaintext list is shown once.
* **Replay protection.** A TOTP code that has already been accepted for a user
  is refused for the rest of its time step, so a sniffed code cannot be reused.
* **Mandatory for admin.** ``mfa_required`` is set for the admin role and the
  login flow refuses to issue a session until enrollment is complete.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .crypto import decrypt_secret, encrypt_secret
from .models import User, UserRecoveryCode

# Characters chosen to avoid 0/O and 1/I/L confusion when a code is read aloud
# or copied by hand.
_RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


# -- TOTP core --------------------------------------------------------------


def generate_totp_secret() -> str:
    """A fresh 160-bit secret, base32-encoded (the format authenticator apps want)."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret_b32: str, counter: int, digits: int) -> str:
    padding = "=" * (-len(secret_b32) % 8)
    key = base64.b32decode(secret_b32.upper() + padding)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10**digits)).zfill(digits)


def totp_at(secret_b32: str, at: datetime | None = None) -> str:
    """The code valid at ``at`` (default: now). Used by tests and by the CLI."""
    moment = at or datetime.now(timezone.utc)
    counter = int(moment.timestamp()) // settings.totp_interval_seconds
    return _hotp(secret_b32, counter, settings.totp_digits)


def verify_totp(secret_b32: str, code: str, at: datetime | None = None) -> bool:
    """Constant-time check of ``code`` against the accepted time window."""
    return _match_totp_step(secret_b32, code, at) is not None


def _match_totp_step(secret_b32: str, code: str, at: datetime | None = None) -> int | None:
    """The time-step ``code`` matches, or ``None``.

    Returns the counter rather than a bool so the caller can record which step
    was consumed and refuse a replay of the same code.
    """
    candidate = (code or "").strip().replace(" ", "")
    if not candidate.isdigit() or len(candidate) != settings.totp_digits:
        return None
    moment = at or datetime.now(timezone.utc)
    counter = int(moment.timestamp()) // settings.totp_interval_seconds
    window = max(0, settings.totp_valid_window)
    for offset in range(-window, window + 1):
        expected = _hotp(secret_b32, counter + offset, settings.totp_digits)
        if hmac.compare_digest(expected, candidate):
            return counter + offset
    return None


def totp_step(at: datetime | None = None) -> int:
    """The current time-step counter, used to refuse a replayed code."""
    moment = at or datetime.now(timezone.utc)
    return int(moment.timestamp()) // settings.totp_interval_seconds


def provisioning_uri(secret_b32: str, account_email: str) -> str:
    """``otpauth://`` URI for the QR code an authenticator app scans."""
    from urllib.parse import quote

    label = quote(f"{settings.totp_issuer}:{account_email}", safe="")
    return (
        f"otpauth://totp/{label}"
        f"?secret={secret_b32}"
        f"&issuer={quote(settings.totp_issuer, safe='')}"
        f"&algorithm=SHA1&digits={settings.totp_digits}"
        f"&period={settings.totp_interval_seconds}"
    )


# -- enrollment -------------------------------------------------------------


def begin_enrollment(db: Session, user: User) -> tuple[str, str]:
    """Create (or replace) a pending TOTP secret.

    Returns ``(secret, provisioning_uri)``. The secret is stored encrypted but
    ``totp_enrolled_at`` stays NULL until a code is verified, so a half-finished
    enrollment never counts as MFA being on.
    """
    secret = generate_totp_secret()
    ref = f"TOTP_SECRET_{secrets.token_hex(4).upper()}"
    user.totp_secret_ref = ref
    user.totp_secret_ciphertext = encrypt_secret(secret)
    user.totp_enrolled_at = None
    # A fresh secret invalidates any step recorded against the old one.
    user.totp_last_step = None
    db.flush()
    return secret, provisioning_uri(secret, user.email)


def _hash_recovery_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().replace("-", "").encode()).hexdigest()


def _new_recovery_code() -> str:
    raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def issue_recovery_codes(db: Session, user: User, count: int | None = None) -> list[str]:
    """Replace every existing recovery code with a fresh set. Returns plaintext once."""
    total = count or settings.recovery_code_count
    for row in db.scalars(select(UserRecoveryCode).where(UserRecoveryCode.user_id == user.id)):
        db.delete(row)
    db.flush()

    codes: list[str] = []
    for _ in range(total):
        code = _new_recovery_code()
        codes.append(code)
        db.add(UserRecoveryCode(user_id=user.id, code_hash=_hash_recovery_code(code)))
    db.flush()
    return codes


def complete_enrollment(db: Session, user: User, code: str) -> list[str]:
    """Verify the first code, mark MFA on, and return the recovery codes.

    Raises ``ValueError`` when no enrollment is pending or the code is wrong.
    """
    if not user.totp_secret_ciphertext:
        raise ValueError("no TOTP enrollment is in progress")
    secret = decrypt_secret(user.totp_secret_ciphertext)
    if not verify_totp(secret, code):
        raise ValueError("that code is not valid; check your authenticator clock")
    user.totp_enrolled_at = datetime.now(timezone.utc)
    user.mfa_required = True
    db.flush()
    return issue_recovery_codes(db, user)


# -- verification -----------------------------------------------------------


def verify_second_factor(db: Session, user: User, code: str) -> tuple[bool, str]:
    """Accept either a TOTP code or an unused recovery code.

    Returns ``(ok, method)`` where method is ``totp``, ``recovery`` or ``none``.
    A recovery code is consumed on success. A TOTP code is single-use too: the
    time-step it matched is recorded on the user, and any code whose step is not
    strictly newer than the last accepted one is refused. That is what stops a
    sniffed code from being replayed for the rest of its 30-second window (and,
    with the +/-1 window, for the neighbouring steps as well).
    """
    candidate = (code or "").strip()
    if not candidate:
        return False, "none"

    if user.totp_secret_ciphertext:
        try:
            secret = decrypt_secret(user.totp_secret_ciphertext)
        except Exception:  # noqa: BLE001 - a broken secret must not 500 the login
            secret = ""
        if secret:
            step = _match_totp_step(secret, candidate)
            if step is not None:
                last = user.totp_last_step
                if last is not None and step <= last:
                    # This code (or an older one) was already used. Refuse it
                    # rather than let a captured code be replayed.
                    return False, "replay"
                user.totp_last_step = step
                db.flush()
                return True, "totp"

    digest = _hash_recovery_code(candidate)
    row = db.scalar(
        select(UserRecoveryCode).where(
            UserRecoveryCode.user_id == user.id,
            UserRecoveryCode.code_hash == digest,
            UserRecoveryCode.used_at.is_(None),
        )
    )
    if row is not None:
        row.used_at = datetime.now(timezone.utc)
        db.flush()
        return True, "recovery"

    return False, "none"


def remaining_recovery_codes(db: Session, user: User) -> int:
    rows = db.scalars(
        select(UserRecoveryCode).where(
            UserRecoveryCode.user_id == user.id, UserRecoveryCode.used_at.is_(None)
        )
    )
    return len(list(rows))


def disable_mfa(db: Session, user: User) -> None:
    """Turn MFA off. Refused for a role that requires it (see the router)."""
    user.totp_secret_ciphertext = None
    user.totp_secret_ref = None
    user.totp_enrolled_at = None
    user.mfa_required = False
    user.totp_last_step = None
    for row in db.scalars(select(UserRecoveryCode).where(UserRecoveryCode.user_id == user.id)):
        db.delete(row)
    db.flush()


# -- short-lived MFA challenge token ---------------------------------------


def issue_mfa_challenge(user: User) -> str:
    """A 5-minute token proving "password was correct, MFA still pending".

    It is a signed JWT with a distinct audience so it can never be used as an
    access token, and it carries no permission claims.
    """
    from jose import jwt

    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "aud": "open-trade-mfa",
        "purpose": "mfa_challenge",
        "jti": secrets.token_hex(8),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def read_mfa_challenge(token: str) -> str:
    """Return the user id inside a challenge token, or raise ``ValueError``."""
    from jose import JWTError, jwt

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            audience="open-trade-mfa",
        )
    except JWTError as exc:
        raise ValueError("invalid or expired MFA challenge") from exc
    if payload.get("purpose") != "mfa_challenge":
        raise ValueError("not an MFA challenge token")
    return str(payload.get("sub"))


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def unix_now() -> int:
    return int(time.time())
