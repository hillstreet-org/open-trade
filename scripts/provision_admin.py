#!/usr/bin/env python3
"""Provision the Open Trade administrator without ever handling a password.

What this script does
---------------------
1. Creates (or finds) the admin user with **no password**: ``password_hash`` is
   set to a sentinel that bcrypt can never match, so the account cannot be
   signed into until the invite is redeemed.
2. Sets ``role='admin'``, ``mfa_required=True`` and ``email_verified_at``.
3. Generates a TOTP secret, stores it **encrypted** under a named reference
   (``TOTP_SECRET_XXXXXXXX``) and prints the ``otpauth://`` URI once so the
   operator can load it into an authenticator app.
4. Issues 10 recovery codes, storing only their SHA-256 hashes, and prints the
   plaintext list once.
5. Issues a single-use, 72-hour invite token, storing only its hash, and prints
   the plaintext token once.

Nothing printed here is written to a file by this script, and no plaintext
password is created, generated, stored or printed anywhere.

Usage
-----
    OPEN_TRADE_DATABASE_URL=... python3 scripts/provision_admin.py \
        --email tanauancharles1@gmail.com

The output is a one-time credential handover. Deliver it over a private channel
and do not commit it.
"""

from __future__ import annotations

import argparse
import hashlib
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "apps" / "api"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from app.config import settings  # noqa: E402
from app.crypto import encrypt_secret  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.mfa import generate_totp_secret, issue_recovery_codes, provisioning_uri  # noqa: E402
from app.models import User, UserInvite  # noqa: E402

INVITE_PENDING_SENTINEL = "!invite-pending-no-password-set"


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def provision(email: str, role: str = "admin") -> int:
    init_db()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email.lower()).one_or_none()
        created = user is None
        if user is None:
            user = User(
                email=email.lower(),
                display_name=email.split("@")[0],
                password_hash=INVITE_PENDING_SENTINEL,
                role=role,
                is_active=True,
                mfa_required=True,
                email_verified_at=datetime.now(timezone.utc),
            )
            db.add(user)
            db.flush()
        else:
            user.role = role
            user.mfa_required = True
            user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)
            if not user.password_hash or user.password_hash.startswith("!"):
                user.password_hash = INVITE_PENDING_SENTINEL

        # -- TOTP secret: encrypted at rest, referenced by name ------------
        secret = generate_totp_secret()
        ref = f"TOTP_SECRET_{secrets.token_hex(4).upper()}"
        user.totp_secret_ref = ref
        user.totp_secret_ciphertext = encrypt_secret(secret)
        # Enrollment is not complete until the operator confirms a code, so the
        # account still cannot be used with a bare password.
        user.totp_enrolled_at = None
        db.flush()

        recovery_codes = issue_recovery_codes(db, user)

        # -- invite token: hash-only storage -------------------------------
        for old in (
            db.query(UserInvite)
            .filter(
                UserInvite.email == email.lower(),
                UserInvite.consumed_at.is_(None),
            )
            .all()
        ):
            old.consumed_at = datetime.now(timezone.utc)

        raw_token = secrets.token_urlsafe(32)
        invite = UserInvite(
            user_id=user.id,
            email=email.lower(),
            purpose="admin_invite",
            token_hash=_hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.invite_ttl_hours),
            created_by="provision_admin.py",
        )
        db.add(invite)
        db.commit()

        print("=" * 72)
        print("OPEN TRADE — ADMIN PROVISIONING (one-time credential handover)")
        print("=" * 72)
        print(f"account          : {user.email}")
        print(f"user id          : {user.id}")
        print(f"role             : {user.role}")
        print(f"created          : {'yes' if created else 'existing account updated'}")
        print("password         : NONE SET — redeem the invite token below")
        print(f"mfa required     : {user.mfa_required}")
        print(f"totp secret ref  : {ref}")
        print()
        print("-- TOTP enrollment (load into an authenticator app) --")
        print(f"secret           : {secret}")
        print(f"otpauth uri      : {provisioning_uri(secret, user.email)}")
        print()
        print("-- Recovery codes (each works once) --")
        for code in recovery_codes:
            print(f"  {code}")
        print()
        print("-- Invite token (single use, expires "
              f"{invite.expires_at.isoformat()}) --")
        print(f"token            : {raw_token}")
        print()
        print("Redeem with:  POST /api/v1/auth/invites/redeem")
        print('              {"token": "<token>", "password": "<chosen by the user>"}')
        print()
        print("No plaintext password exists in the database, in this script or in")
        print("any config file. Only hashes and ciphertext were stored.")
        print("=" * 72)
        return 0
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", default="tanauancharles1@gmail.com")
    parser.add_argument("--role", default="admin", choices=["admin", "trader", "analyst", "viewer"])
    args = parser.parse_args()
    return provision(args.email, args.role)


if __name__ == "__main__":
    raise SystemExit(main())
