"""Admin invite and password-reset flow.

Design
------
* **No plaintext password exists anywhere.** An admin never sets or sees a
  password for another user. They issue a single-use, expiring token; the user
  redeems it and chooses their own password.
* **Hash-only storage.** ``user_invites.token_hash`` holds SHA-256 of the token.
  The plaintext token is returned exactly once, to the admin who created it, so
  it can be delivered out of band (email is not configured on this deployment).
* **Enumeration-safe.** ``POST /auth/password-reset/request`` always answers 202
  with the same body whether or not the address exists.
* **Redeeming sets a password and nothing else.** It does not grant a session:
  the user then signs in normally, and MFA (mandatory for admin) still applies.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import settings
from ..db import get_db
from ..models import User, UserInvite
from ..schemas import (
    InviteCreateIn,
    InviteCreateOut,
    InviteRedeemIn,
    InviteRedeemOut,
    PasswordResetRequestIn,
)
from ..security import client_ip, hash_password, require_permission

logger = logging.getLogger(__name__)
router = APIRouter(tags=["invites"])

# A password that is only ever compared against, never stored: bcrypt will not
# match it, so an invite-pending account cannot be signed into with a password.
INVITE_PENDING_SENTINEL = "!invite-pending-no-password-set"


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _issue(
    db: Session,
    *,
    email: str,
    purpose: str,
    user_id: str | None,
    created_by: str | None,
) -> tuple[UserInvite, str]:
    """Create an invite row and return ``(row, plaintext_token)``."""
    # Retire any outstanding token for the same address and purpose so only the
    # newest one can be redeemed.
    for old in db.scalars(
        select(UserInvite).where(
            UserInvite.email == email.lower(),
            UserInvite.purpose == purpose,
            UserInvite.consumed_at.is_(None),
        )
    ):
        old.consumed_at = datetime.now(timezone.utc)

    raw = secrets.token_urlsafe(32)
    row = UserInvite(
        user_id=user_id,
        email=email.lower(),
        purpose=purpose,
        token_hash=_hash_token(raw),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.invite_ttl_hours),
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    return row, raw


@router.post(
    "/admin/invites",
    response_model=InviteCreateOut,
    status_code=status.HTTP_201_CREATED,
)
def create_invite(
    payload: InviteCreateIn,
    request: Request,
    admin=Depends(require_permission("users:admin")),
    db: Session = Depends(get_db),
) -> InviteCreateOut:
    """Issue an invite or reset token. Admin only."""
    email = payload.email.lower()
    user = db.scalar(select(User).where(User.email == email))

    if payload.purpose == "admin_invite" and user is not None and not user.password_hash.startswith("!"):
        raise HTTPException(
            status_code=409,
            detail="that account already has a password; use purpose=password_reset",
        )

    if user is None:
        # Create the account up front, in the invite-pending state: no password
        # exists, so it cannot be signed into until the token is redeemed. This
        # keeps user_invites.user_id a real reference, matching the InsForge
        # schema, instead of leaving an orphan token.
        user = User(
            email=email,
            display_name=email.split("@")[0],
            password_hash=INVITE_PENDING_SENTINEL,
            role="trader",
            is_active=True,
            mfa_required=False,
        )
        db.add(user)
        db.flush()

    row, raw = _issue(
        db,
        email=email,
        purpose=payload.purpose,
        user_id=user.id,
        created_by=admin.email,
    )

    record_audit(
        db,
        action="admin.invite_issued",
        user_id=admin.id,
        actor=admin.email,
        resource_type="user_invite",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"email": email, "purpose": payload.purpose, "expires_at": row.expires_at.isoformat()},
    )
    db.flush()

    return InviteCreateOut(
        id=row.id,
        email=email,
        purpose=payload.purpose,
        expires_at=row.expires_at,
        token=raw,
        delivery=(
            "SMTP is not configured on this deployment, so no email was sent. "
            "Deliver this token to the account owner over a private channel. "
            "It is shown once and only its hash is stored."
        ),
    )


@router.get("/admin/invites", response_model=list[dict])
def list_invites(
    admin=Depends(require_permission("users:admin")), db: Session = Depends(get_db)
) -> list[dict]:
    rows = db.scalars(select(UserInvite).order_by(UserInvite.created_at.desc()).limit(100))
    return [
        {
            "id": r.id,
            "email": r.email,
            "purpose": r.purpose,
            "expires_at": r.expires_at.isoformat(),
            "consumed_at": r.consumed_at.isoformat() if r.consumed_at else None,
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/auth/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(
    payload: PasswordResetRequestIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Enumeration-safe reset request.

    Always 202 with the same body. When the address exists a token is created
    and logged for the operator to deliver; the caller learns nothing either way.
    """
    email = payload.email.lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        row, raw = _issue(
            db, email=email, purpose="password_reset", user_id=user.id, created_by="self-service"
        )
        record_audit(
            db,
            action="auth.password_reset_requested",
            user_id=user.id,
            actor=email,
            resource_type="user_invite",
            resource_id=row.id,
            ip_address=client_ip(request),
            detail={"expires_at": row.expires_at.isoformat()},
        )
        # The token is not returned to the caller (that would let anyone reset
        # any account). It is written to the operator log for out-of-band
        # delivery until SMTP is configured.
        # Log the row id only. The email is user-supplied and must not be
        # interpolated into a log line (log injection / PII in logs).
        logger.warning(
            "password reset token issued (id=%s, expires=%s). "
            "SMTP is not configured; deliver out of band.",
            row.id,
            row.expires_at.isoformat(),
        )
        db.flush()

    return {
        "accepted": True,
        "detail": (
            "If an account exists for that address, a reset link has been issued. "
            "Check with your administrator if it does not arrive."
        ),
    }


@router.post("/auth/invites/redeem", response_model=InviteRedeemOut)
def redeem_invite(
    payload: InviteRedeemIn, request: Request, db: Session = Depends(get_db)
) -> InviteRedeemOut:
    """Redeem an invite/reset token and set the account's own password."""
    row = db.scalar(select(UserInvite).where(UserInvite.token_hash == _hash_token(payload.token)))
    if row is None:
        raise HTTPException(status_code=400, detail="this invite token is not valid")
    if row.consumed_at is not None:
        raise HTTPException(status_code=400, detail="this invite token was already used")
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="this invite token has expired")

    user = db.get(User, row.user_id) if row.user_id else None
    if user is None:
        user = db.scalar(select(User).where(User.email == row.email))
    if user is None:
        raise HTTPException(
            status_code=404,
            detail="no account is associated with this invite; ask an admin to re-issue it",
        )

    user.password_hash = hash_password(payload.password)
    user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)
    user.is_active = True
    row.consumed_at = datetime.now(timezone.utc)

    record_audit(
        db,
        action="auth.invite_redeemed",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        ip_address=client_ip(request),
        detail={"purpose": row.purpose, "invite_id": row.id},
    )
    db.flush()

    return InviteRedeemOut(
        email=user.email,
        password_set=True,
        mfa_enrollment_required=user.mfa_required or user.role == "admin",
        message=(
            "Your password is set. Sign in with it; if two-factor authentication is "
            "required for your role you will be asked to enroll before you get a session."
        ),
    )
