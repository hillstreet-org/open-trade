"""Self-service account menu: profile, avatar and password change.

Everything here acts on the **authenticated caller's own row only**. There is no
path that takes a user id from the request, so one account can never edit
another. Password changes reuse the same bcrypt hashing and refresh-token
machinery as login, and revoke every other session so a stolen token dies with
the old password.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..models import RefreshToken, User
from ..services import login_activity
from ..schemas import PasswordChange, ProfileUpdate, UserWithPermissions
from ..security import (
    CurrentUser,
    client_ip,
    hash_password,
    permissions_for,
    require_permission,
    verify_password,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/profile", tags=["profile"])


def _out(user: User) -> UserWithPermissions:
    return UserWithPermissions(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
        avatar_url=user.avatar_url,
        permissions=sorted(permissions_for(user.role)),
    )


@router.get("", response_model=UserWithPermissions)
def get_profile(user: CurrentUser) -> UserWithPermissions:
    """The caller's own profile. Same shape as ``/auth/me``."""
    return _out(user)


@router.patch("", response_model=UserWithPermissions)
def update_profile(
    payload: ProfileUpdate,
    request: Request,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> UserWithPermissions:
    """Update display name, email and avatar.

    An email change is checked for uniqueness case-insensitively and clears
    ``email_verified_at``: the new address has not been proven yet, and leaving
    the old verification timestamp would claim it had.
    """
    changed: dict[str, str] = {}

    if payload.display_name is not None:
        name = payload.display_name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="display name cannot be blank")
        if name != user.display_name:
            user.display_name = name
            changed["display_name"] = name

    if payload.email is not None:
        email = str(payload.email).lower()
        if email != user.email:
            taken = db.scalar(select(User).where(User.email == email, User.id != user.id))
            if taken is not None:
                raise HTTPException(status_code=409, detail="that email is already in use")
            user.email = email
            user.email_verified_at = None
            changed["email"] = email

    if payload.avatar_url is not None or "avatar_url" in payload.model_fields_set:
        user.avatar_url = payload.avatar_url
        changed["avatar_url"] = "set" if payload.avatar_url else "cleared"

    if changed:
        record_audit(
            db,
            action="profile.update",
            user_id=user.id,
            actor=user.email,
            resource_type="user",
            resource_id=user.id,
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            # Never log the avatar payload itself, only that it changed.
            detail={"fields": sorted(changed)},
        )
        db.flush()

    return _out(user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def change_password(
    payload: PasswordChange,
    request: Request,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> None:
    """Change the caller's password and revoke every other session.

    The current password is required even though the caller already holds a
    valid access token: a borrowed session must not be able to lock the real
    owner out. All refresh tokens are revoked, so other devices must sign in
    again with the new password.
    """
    if not verify_password(payload.current_password, user.password_hash):
        record_audit(
            db,
            action="profile.password_change",
            user_id=user.id,
            actor=user.email,
            resource_type="user",
            resource_id=user.id,
            outcome="failure",
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            detail={"reason": "current password incorrect"},
        )
        db.flush()
        raise HTTPException(status_code=400, detail="current password is incorrect")

    if verify_password(payload.new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="new password must differ from the current one")

    user.password_hash = hash_password(payload.new_password)
    revoked = db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    ).rowcount

    record_audit(
        db,
        action="profile.password_change",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        ip_address=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        detail={"sessions_revoked": int(revoked or 0)},
    )
    db.flush()


@router.get("/sessions")
def list_sessions(user: CurrentUser, db: Session = Depends(get_db)) -> list[dict]:
    """Active refresh-token sessions for this account.

    Only non-secret metadata is returned: an id, when it was created and when it
    expires. The token hash is never exposed, so a session list cannot be used
    to hijack one.
    """
    rows = db.scalars(
        select(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .order_by(RefreshToken.created_at.desc())
        .limit(50)
    )
    now = datetime.now(timezone.utc)
    out = []
    for row in rows:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        out.append(
            {
                "id": row.id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "expires_at": expires.isoformat(),
                "active": expires > now,
            }
        )
    return out


@router.post("/sessions/revoke-all")
def revoke_all_sessions(
    request: Request,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict:
    """Sign out every other device. The caller's own access token stays valid
    until it expires; its refresh token is revoked like the rest."""
    revoked = db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    ).rowcount
    record_audit(
        db,
        action="profile.sessions_revoked",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        ip_address=client_ip(request),
        detail={"sessions_revoked": int(revoked or 0)},
    )
    db.flush()
    return {"revoked": int(revoked or 0)}


@router.get("/login-activity")
def login_activity_list(
    user=Depends(require_permission("profile:read")), db: Session = Depends(get_db)
) -> dict:
    """Login history: date and time, device, browser, location, IP, and whether
    the session is the current one. Failed attempts are included so the owner
    can see someone trying passwords."""
    rows = login_activity.activity_for(db, user.id, limit=60)
    return {
        "current": next(
            (
                {
                    "id": a.id,
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                    "device": a.device,
                    "browser": a.browser,
                    "location": a.location,
                    "ip_address": a.ip_address,
                }
                for a in rows
                if a.is_current and a.outcome == "success"
            ),
            None,
        ),
        "sessions": login_activity.active_sessions(db, user.id),
        "activity": [
            {
                "id": a.id,
                "created_at": a.created_at.isoformat() if a.created_at else None,
                "outcome": a.outcome,
                "device": a.device,
                "browser": a.browser,
                "location": a.location,
                "ip_address": a.ip_address,
                "is_current": a.is_current,
                "detail": a.detail,
            }
            for a in rows
        ],
    }


@router.post("/sessions/{activity_id}/revoke")
def revoke_one_session(
    activity_id: str,
    request: Request,
    user=Depends(require_permission("profile:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Revoke a single session by revoking the refresh token behind it.

    Revoking the refresh token is what makes this real: the client can no longer
    refresh, so the session ends when its access token expires. Returns how many
    it revoked so the caller can tell "revoked" from "already gone"."""
    revoked = login_activity.revoke_session(db, user.id, activity_id)
    record_audit(
        db,
        action="profile.session_revoked",
        user_id=user.id,
        actor=user.email,
        resource_type="login_activity",
        resource_id=activity_id,
        ip_address=client_ip(request),
        detail={"refresh_tokens_revoked": revoked},
    )
    db.flush()
    if revoked == 0:
        # Not an error the user caused; report it honestly rather than 500.
        return {"revoked": 0, "detail": "that session was already inactive"}
    return {"revoked": revoked}
