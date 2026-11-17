"""Authentication routes: register, login, refresh, me, logout."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import settings
from ..db import get_db
from ..mfa import issue_mfa_challenge
from ..models import AgentConfig, Notification, TradingAccount, User
from ..routers.mfa import mfa_required_for
from ..schemas import (
    LoginRequest,
    MFARequiredOut,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
    UserWithPermissions,
)
from ..services import login_activity
from ..security import (
    CurrentUser,
    client_ip,
    consume_refresh_token,
    create_access_token,
    hash_password,
    issue_refresh_token,
    permissions_for,
    verify_password,
)
from ..services import fx_converter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(
    db: Session,
    user: User,
    request: Request | None = None,
    *,
    record: bool = True,
) -> TokenResponse:
    access, expires = create_access_token(user)
    refresh = issue_refresh_token(db, user)

    if record:
        # A session only exists once a refresh token is issued, so this is the
        # correct place to record the login and flag it as the current one.
        ctx = login_activity.RequestContext(
            ip=client_ip(request) if request is not None else None,
            user_agent=request.headers.get("user-agent") if request is not None else None,
        )
        row = login_activity.record_login(
            db,
            user_id=user.id,
            email=user.email,
            ctx=ctx,
            outcome="success",
            refresh_token=refresh,
        )
        login_activity.mark_current(db, user.id, row.session_fingerprint)

    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires,
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest, request: Request, db: Session = Depends(get_db)
) -> TokenResponse:
    if not settings.allow_registration:
        raise HTTPException(status_code=403, detail="registration is disabled")

    existing = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise HTTPException(status_code=409, detail="an account with that email already exists")

    user = User(
        email=payload.email.lower(),
        display_name=payload.display_name or payload.email.split("@")[0],
        password_hash=hash_password(payload.password),
        role="trader",
    )
    db.add(user)
    db.flush()

    # Fund the virtual account in pesos, converting to USDT at a recorded rate.
    fx = await fx_converter().rate()
    capital_usdt = (payload.initial_capital_php / fx.php_per_usdt).quantize(Decimal("0.00000001"))
    account = TradingAccount(
        user_id=user.id,
        name="Paper Account",
        initial_capital_php=payload.initial_capital_php,
        initial_capital=capital_usdt,
        funding_fx_rate=fx.php_per_usdt,
        funding_fx_at=fx.observed_at,
        cash=capital_usdt,
    )
    db.add(account)
    db.add(
        AgentConfig(
            user_id=user.id,
            enabled=False,
            autonomy_level="suggest",
            allowed_symbols=list(settings.tracked_symbols),
        )
    )
    db.add(
        Notification(
            user_id=user.id,
            category="system",
            severity="info",
            title="Welcome to Open Trade",
            body=(
                f"Your simulated account was funded with ₱{payload.initial_capital_php} "
                f"(≈ {capital_usdt} USDT at {fx.php_per_usdt} PHP/USDT). "
                "Every balance, order and fill in this app is simulated."
            ),
            link="/portfolio",
        )
    )
    record_audit(
        db,
        action="auth.register",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        ip_address=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        detail={"initial_capital_php": str(payload.initial_capital_php)},
    )
    db.flush()
    return _token_response(db, user)


@router.post("/login", response_model=None)
def login(
    payload: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> TokenResponse | MFARequiredOut:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        record_audit(
            db,
            action="auth.login",
            actor=payload.email.lower(),
            outcome="failure",
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            detail={"reason": "invalid credentials"},
        )
        # Record the failure against the account when it exists, so the owner
        # sees someone guessing; otherwise against the email that was tried.
        login_activity.record_login(
            db,
            user_id=user.id if user is not None else None,
            email=payload.email.lower(),
            ctx=login_activity.RequestContext(
                ip=client_ip(request), user_agent=request.headers.get("user-agent")
            ),
            outcome="failure",
            detail="invalid credentials",
        )
        # Commit *before* raising. ``get_db`` rolls the session back on any
        # exception, so a bare flush() here would be undone by the 401 that
        # follows -- and the failed attempt would be recorded nowhere, leaving
        # the login-activity list blind to password guessing.
        db.commit()
        raise HTTPException(status_code=401, detail="invalid email or password")
    if not user.is_active:
        # A disabled account is security-relevant too, and it takes the same
        # rollback path, so record and commit it the same way.
        login_activity.record_login(
            db,
            user_id=user.id,
            email=user.email,
            ctx=login_activity.RequestContext(
                ip=client_ip(request), user_agent=request.headers.get("user-agent")
            ),
            outcome="failure",
            detail="account disabled",
        )
        db.commit()
        raise HTTPException(status_code=403, detail="account is disabled")

    # -- second factor -----------------------------------------------------
    # A correct password is not a session. If MFA is enrolled the caller gets a
    # short-lived challenge token and must complete /mfa/verify. If the role
    # requires MFA but enrollment never happened, the caller is told to enroll
    # and is given no session at all.
    if user.mfa_enrolled:
        record_audit(
            db,
            action="auth.login",
            user_id=user.id,
            actor=user.email,
            resource_type="user",
            resource_id=user.id,
            outcome="mfa_challenge",
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        db.flush()
        return MFARequiredOut(
            mfa_token=issue_mfa_challenge(user),
            enrollment_required=False,
            detail="Enter the code from your authenticator app to finish signing in.",
        )

    if mfa_required_for(user.role) or user.mfa_required:
        record_audit(
            db,
            action="auth.login",
            user_id=user.id,
            actor=user.email,
            resource_type="user",
            resource_id=user.id,
            outcome="mfa_enrollment_required",
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        db.flush()
        return MFARequiredOut(
            mfa_token=issue_mfa_challenge(user),
            enrollment_required=True,
            detail=(
                "Two-factor authentication is required for this account and has not "
                "been enrolled yet. Enroll an authenticator app to continue."
            ),
        )

    user.last_login_at = datetime.now(timezone.utc)
    record_audit(
        db,
        action="auth.login",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        ip_address=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    db.flush()
    return _token_response(db, user, request)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = consume_refresh_token(db, payload.refresh_token)
    db.flush()
    return _token_response(db, user)


@router.get("/me", response_model=UserWithPermissions)
def me(user: CurrentUser) -> UserWithPermissions:
    return UserWithPermissions(
        **UserOut.model_validate(user).model_dump(),
        permissions=sorted(permissions_for(user.role)),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def logout(user: CurrentUser, db: Session = Depends(get_db)) -> None:
    record_audit(db, action="auth.logout", user_id=user.id, actor=user.email)
    db.flush()
