"""TOTP two-factor authentication endpoints.

``GET  /mfa/status``            enrollment state and remaining recovery codes
``POST /mfa/enroll``            start enrollment; returns the secret + otpauth URI once
``POST /mfa/enroll/confirm``    verify the first code, turn MFA on, return recovery codes
``POST /mfa/verify``            complete a login that returned an MFA challenge
``POST /mfa/recovery-codes``    re-issue the recovery code set (requires a valid code)
``POST /mfa/disable``           turn MFA off (refused for roles that require it)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import settings
from ..db import get_db
from ..mfa import (
    begin_enrollment,
    complete_enrollment,
    disable_mfa,
    issue_recovery_codes,
    read_mfa_challenge,
    remaining_recovery_codes,
    verify_second_factor,
)
from ..models import User
from ..schemas import (
    MFADisableIn,
    MFAEnrollConfirmOut,
    MFAEnrollOut,
    MFAStatusOut,
    MFAVerifyIn,
    TokenResponse,
    UserOut,
)
from ..security import CurrentUser, client_ip, create_access_token, issue_refresh_token
from ..services import login_activity

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/mfa", tags=["mfa"])

# Roles for which MFA is not optional. An admin can read every user's data and
# change provider credentials, so a password alone is not enough.
MFA_MANDATORY_ROLES = {"admin"}


def mfa_required_for(role: str) -> bool:
    return role in MFA_MANDATORY_ROLES


def get_enrollment_user(
    mfa_token: Annotated[str | None, Header(alias="X-MFA-Challenge")] = None,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> User:
    """The user enrolling a second factor -- before they hold a session.

    ``/mfa/enroll`` and ``/mfa/enroll/confirm`` used to require a normal
    authenticated session. That made enrollment unreachable for exactly the
    accounts that need it most: ``login`` refuses to issue a session to an
    MFA-mandatory account that has not enrolled, so the only credential such a
    user can obtain is the short-lived challenge token. The dashboard sent them
    to ``/settings/profile``, where every call answered 401 -- a hard lockout
    with no way out through the UI.

    This accepts **either** a normal bearer token (the already-enrolled case,
    re-enrolling after a disable) **or** the ``X-MFA-Challenge`` token that
    ``login`` returns. The challenge token carries no permission claims and a
    distinct audience, so it cannot be used as an access token, and it is
    honoured on these two routes only.
    """
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        user = _user_from_access_token(token, db)
        if user is not None:
            return user

    if mfa_token:
        try:
            user_id = read_mfa_challenge(mfa_token)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="user not found or inactive")
        return user

    raise HTTPException(
        status_code=401,
        detail="enrollment requires a session or an MFA challenge token",
    )


def _user_from_access_token(token: str, db: Session) -> User | None:
    """Resolve a bearer token to an active user, or ``None`` if it is not one."""
    from jose import JWTError, jwt

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except JWTError:
        return None
    if payload.get("aud") == "open-trade-mfa":
        # A challenge token is not a session.
        return None
    user_id = payload.get("sub")
    if not user_id:
        return None
    user = db.get(User, str(user_id))
    if user is None or not user.is_active:
        return None
    return user


EnrollmentUser = Annotated[User, Depends(get_enrollment_user)]


@router.get("/status", response_model=MFAStatusOut)
def status_(user: CurrentUser, db: Session = Depends(get_db)) -> MFAStatusOut:
    return MFAStatusOut(
        enrolled=user.mfa_enrolled,
        required=mfa_required_for(user.role) or user.mfa_required,
        enrolled_at=user.totp_enrolled_at,
        recovery_codes_remaining=remaining_recovery_codes(db, user),
        role=user.role,
    )


@router.post("/enroll", response_model=MFAEnrollOut)
def enroll(user: EnrollmentUser, db: Session = Depends(get_db)) -> MFAEnrollOut:
    if user.mfa_enrolled:
        raise HTTPException(
            status_code=409,
            detail="MFA is already enabled; disable it first to re-enroll",
        )
    secret, uri = begin_enrollment(db, user)
    record_audit(
        db,
        action="mfa.enroll_start",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        detail={"secret_ref": user.totp_secret_ref},
    )
    db.flush()
    return MFAEnrollOut(
        secret=secret,
        provisioning_uri=uri,
        issuer=settings.totp_issuer,
        digits=settings.totp_digits,
        period_seconds=settings.totp_interval_seconds,
    )


@router.post("/enroll/confirm", response_model=MFAEnrollConfirmOut)
def enroll_confirm(
    payload: MFAVerifyIn, user: EnrollmentUser, db: Session = Depends(get_db)
) -> MFAEnrollConfirmOut:
    try:
        codes = complete_enrollment(db, user, payload.code)
    except ValueError as exc:
        record_audit(
            db,
            action="mfa.enroll_confirm",
            user_id=user.id,
            actor=user.email,
            outcome="failure",
            detail={"reason": str(exc)},
        )
        db.flush()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit(
        db,
        action="mfa.enroll_complete",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        detail={"recovery_codes_issued": len(codes)},
    )
    db.flush()
    return MFAEnrollConfirmOut(
        enrolled=True,
        recovery_codes=codes,
        message=(
            "Two-factor authentication is on. Store these recovery codes somewhere "
            "safe — each works once and they will not be shown again."
        ),
    )


@router.post("/verify", response_model=TokenResponse)
def verify_login(
    payload: MFAVerifyIn,
    mfa_token: str,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Exchange an MFA challenge token plus a code for a real session."""
    try:
        user_id = read_mfa_challenge(mfa_token)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user not found or inactive")

    ok, method = verify_second_factor(db, user, payload.code)
    record_audit(
        db,
        action="auth.mfa_verify",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        outcome="success" if ok else "failure",
        detail={"method": method},
    )
    if not ok:
        db.flush()
        raise HTTPException(status_code=401, detail="invalid two-factor code")

    user.last_login_at = datetime.now(timezone.utc)
    access, expires = create_access_token(user)
    refresh = issue_refresh_token(db, user)

    # An MFA login creates a real session, so it must appear in login activity
    # and be revocable like any other. It previously issued the refresh token
    # without recording it: the session existed but was invisible to the
    # owner's session list, so it could never be revoked from the UI.
    ctx = login_activity.RequestContext(
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    row = login_activity.record_login(
        db,
        user_id=user.id,
        email=user.email,
        ctx=ctx,
        outcome="success",
        refresh_token=refresh,
        detail=f"second factor: {method}",
    )
    login_activity.mark_current(db, user.id, row.session_fingerprint)

    db.flush()
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires,
        user=UserOut.model_validate(user),
    )


@router.post("/recovery-codes", response_model=MFAEnrollConfirmOut)
def regenerate_recovery_codes(
    payload: MFAVerifyIn, user: CurrentUser, db: Session = Depends(get_db)
) -> MFAEnrollConfirmOut:
    if not user.mfa_enrolled:
        raise HTTPException(status_code=409, detail="MFA is not enabled")
    ok, _ = verify_second_factor(db, user, payload.code)
    if not ok:
        raise HTTPException(status_code=401, detail="invalid two-factor code")
    codes = issue_recovery_codes(db, user)
    record_audit(
        db,
        action="mfa.recovery_codes_issued",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        detail={"count": len(codes)},
    )
    db.flush()
    return MFAEnrollConfirmOut(
        enrolled=True,
        recovery_codes=codes,
        message="New recovery codes issued. The previous set no longer works.",
    )


@router.post("/disable", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def disable(
    payload: MFADisableIn, user: CurrentUser, db: Session = Depends(get_db)
) -> None:
    if mfa_required_for(user.role):
        raise HTTPException(
            status_code=403,
            detail=(
                f"MFA is mandatory for the '{user.role}' role and cannot be disabled. "
                "Re-enroll instead if you have lost your device."
            ),
        )
    if not user.mfa_enrolled:
        raise HTTPException(status_code=409, detail="MFA is not enabled")
    ok, _ = verify_second_factor(db, user, payload.code)
    if not ok:
        raise HTTPException(status_code=401, detail="invalid two-factor code")
    disable_mfa(db, user)
    record_audit(
        db,
        action="mfa.disable",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
    )
    db.flush()
