"""Authentication, password hashing and RBAC.

Design
------
* Passwords: bcrypt via passlib, cost factor 12.
* Access tokens: short-lived HS256 JWT carrying ``sub``, ``role``, ``jti``.
* Refresh tokens: opaque random strings, stored **hashed** so a database leak
  does not hand out sessions. Rotation on every use.
* RBAC: a small permission matrix, checked by a FastAPI dependency. Roles are
  coarse on purpose - a paper-trading app does not need 20 of them.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import PersonalToken, RefreshToken, User

bearer = HTTPBearer(auto_error=False)


# -- roles & permissions ----------------------------------------------------

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {
        "market:read",
        "portfolio:read",
        "analytics:read",
        "journal:read",
        # Self-scoped: a user may always read their own profile, sessions and
        # login history, and revoke their own sessions.
        "profile:read",
        "profile:write",
    },
    "trader": {
        "market:read",
        "portfolio:read",
        "portfolio:write",
        "orders:write",
        "analytics:read",
        "journal:read",
        "journal:write",
        "strategy:read",
        "strategy:write",
        "backtest:run",
        "agent:read",
        "agent:write",
        "risk:read",
        "notifications:read",
        "notifications:write",
        "settings:write",
        "integrations:read",
        "integrations:write",
        # Self-scoped. Both routes in routers/profile.py require these, and no
        # role held them -- so /profile/login-activity answered 403 for every
        # user and per-session revoke was unreachable from the UI.
        "profile:read",
        "profile:write",
    },
    "admin": {
        "market:read",
        "portfolio:read",
        "portfolio:write",
        "orders:write",
        "analytics:read",
        "journal:read",
        "journal:write",
        "strategy:read",
        "strategy:write",
        "backtest:run",
        "agent:read",
        "agent:write",
        "agent:admin",
        "risk:read",
        "risk:write",
        "notifications:read",
        "notifications:write",
        "settings:write",
        "integrations:read",
        "integrations:write",
        "audit:read",
        "users:admin",
        "profile:read",
        "profile:write",
    },
}


def permissions_for(role: str) -> set[str]:
    return ROLE_PERMISSIONS.get(role, set())


# -- personal / developer tokens --------------------------------------------
#
# A personal token authenticates as the user who minted it, but its authority is
# the *intersection* of the account's role permissions and the token's own
# scopes. The ``admin`` scope means "all in": it grants every permission the
# account's role already has. It can never exceed the role, and the permission
# set contains no live-trading, withdrawal, transfer or key-access entry — so no
# token, however broad, can reach one. That absence is the guarantee.

TOKEN_PREFIXES = ("ot_per_", "ot_dev_", "ot_mcp_")


def looks_like_personal_token(raw: str) -> bool:
    """A token is recognisable by prefix, so it is never fed to the JWT parser."""
    return raw.startswith(TOKEN_PREFIXES)


def _scopes_for_request(db: Session, raw: str | None) -> frozenset[str] | None:
    """The token's scopes for this request, or ``None`` for a normal session.

    Read from the database per request rather than stashed in a ContextVar: a
    ContextVar set inside a sync dependency does not reliably propagate to the
    next dependency in the same request (FastAPI runs them in a threadpool), so
    the scope check would silently pass. One indexed lookup on a hashed column
    is a fair price for a check that actually runs.
    """
    if not raw or not looks_like_personal_token(raw):
        return None
    row = db.scalar(select(PersonalToken).where(PersonalToken.token_hash == _hash_token(raw)))
    if row is None:
        return None
    return frozenset(row.scopes or ())


def effective_permissions(user: User, token_scopes: frozenset[str] | None) -> set[str]:
    """What this caller may actually do.

    A session holds everything the role grants. A token holds that same set
    narrowed to its scopes — or, with ``admin``, the whole set again, which is
    what "full admin control" means here: all of the account, nothing beyond it.
    """
    granted = permissions_for(user.role)
    if token_scopes is None:
        return granted
    if "admin" in token_scopes:
        return granted
    return granted & set(token_scopes)


def _user_from_personal_token(db: Session, raw: str) -> User:
    """Resolve a personal/developer token to its owner, or refuse it.

    Checked in the order that matters: revoked, then expired, then the account.
    A revoked token must never work again, so that check comes first.
    """
    row = db.scalar(select(PersonalToken).where(PersonalToken.token_hash == _hash_token(raw)))
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="this token was revoked")
    expires = row.expires_at
    if expires is not None:
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="this token has expired")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user not found or inactive")
    row.last_used_at = datetime.now(timezone.utc)
    return user


# -- passwords --------------------------------------------------------------


def hash_password(password: str) -> str:
    # bcrypt silently truncates at 72 bytes; truncate explicitly so behaviour is
    # identical across bcrypt versions instead of raising.
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode()[:72], hashed.encode())
    except (ValueError, TypeError):
        return False


# -- tokens -----------------------------------------------------------------


def create_access_token(user: User) -> tuple[str, datetime]:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_ttl_minutes)
    payload: dict[str, Any] = {
        "sub": user.id,
        "email": user.email,
        "role": user.role,
        "jti": secrets.token_hex(8),
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "exp": int(expires.timestamp()),
        "iss": "open-trade",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), expires


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm], issuer="open-trade"
        )
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_refresh_token(db: Session, user: User) -> str:
    raw = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=_hash_token(raw),
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    db.flush()
    return raw


def consume_refresh_token(db: Session, raw: str) -> User:
    """Validate and revoke a refresh token, returning its owner."""
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash_token(raw)))
    if row is None or row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="invalid refresh token")
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="refresh token expired")
    row.revoked_at = datetime.now(timezone.utc)
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user inactive")
    return user


# -- dependencies -----------------------------------------------------------


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)] = None,
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    raw = credentials.credentials
    # A personal/developer token is not a JWT; routing it to the JWT parser would
    # reject it as malformed. Both are accepted on the same header so an agent
    # can call the API exactly as the dashboard does.
    if looks_like_personal_token(raw):
        return _user_from_personal_token(db, raw)
    payload = decode_access_token(raw)
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user not found or inactive")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: str):
    """Dependency factory enforcing one permission.

    The token's scopes are resolved from the same request's credentials, so a
    token is held to the intersection of the account's role and its own scopes.
    """

    def _checker(
        user: CurrentUser,
        db: Session = Depends(get_db),
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(bearer)
        ] = None,
    ) -> User:
        raw = credentials.credentials if credentials else None
        scopes = _scopes_for_request(db, raw)
        if permission not in effective_permissions(user, scopes):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"role '{user.role}' lacks permission '{permission}'",
            )
        return user

    return _checker


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None
