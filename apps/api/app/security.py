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
from .models import RefreshToken, User

bearer = HTTPBearer(auto_error=False)


# -- roles & permissions ----------------------------------------------------

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {
        "market:read",
        "portfolio:read",
        "analytics:read",
        "journal:read",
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
    },
}


def permissions_for(role: str) -> set[str]:
    return ROLE_PERMISSIONS.get(role, set())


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
    payload = decode_access_token(credentials.credentials)
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user not found or inactive")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: str):
    """Dependency factory enforcing one permission."""

    def _checker(user: CurrentUser) -> User:
        if permission not in permissions_for(user.role):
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
