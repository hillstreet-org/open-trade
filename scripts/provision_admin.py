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
import os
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


def provision(email: str, role: str = "admin",
              handover_path: str = "admin_handover.txt") -> int:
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

        # The handover contains a live TOTP secret, ten recovery codes and a
        # single-use invite token. Writing that to stdout would put it in the
        # CI log, the shell history and any log shipper. Write it to a
        # mode-0600 file instead and print only the path.
        handover = Path(handover_path)
        handover.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(handover, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("OPEN TRADE — ADMIN PROVISIONING (one-time credential handover)\n")
            fh.write("=" * 72 + "\n")
            fh.write(f"account          : {user.email}\n")
            fh.write(f"user id          : {user.id}\n")
            fh.write(f"role             : {user.role}\n")
            fh.write(f"created          : {'yes' if created else 'existing account updated'}\n")
            fh.write("password         : NONE SET — redeem the invite token below\n")
            fh.write(f"mfa required     : {user.mfa_required}\n")
            fh.write(f"totp secret ref  : {ref}\n\n")
            fh.write("-- TOTP enrollment (load into an authenticator app) --\n")
            fh.write(f"secret           : {secret}\n")
            fh.write(f"otpauth uri      : {provisioning_uri(secret, user.email)}\n\n")
            fh.write("-- Recovery codes (each works once) --\n")
            for code in recovery_codes:
                fh.write(f"  {code}\n")
            fh.write("\n-- Invite token (single use, expires "
                     f"{invite.expires_at.isoformat()}) --\n")
            fh.write(f"token            : {raw_token}\n\n")
            fh.write("Redeem with:  POST /api/v1/auth/invites/redeem\n")
            fh.write('              {"token": "<token>", "password": "<chosen by the user>"}\n\n')
            fh.write("No plaintext password exists in the database, in this script or in\n")
            fh.write("any config file. Only hashes and ciphertext were stored.\n")
            fh.write("=" * 72 + "\n")

        print(f"Credential handover written to {handover} (mode 0600).")
        print("Move it to a secret store and delete it once the admin has enrolled.")
        return 0
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", default="tanauancharles1@gmail.com")
    parser.add_argument("--role", default="admin", choices=["admin", "trader", "analyst", "viewer"])
    parser.add_argument(
        "--handover",
        default="admin_handover.txt",
        help="Where to write the one-time credential handover (mode 0600).",
    )
    args = parser.parse_args()
    return provision(args.email, args.role, args.handover)


if __name__ == "__main__":
    raise SystemExit(main())
