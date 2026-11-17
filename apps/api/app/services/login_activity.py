"""Login activity and per-session revocation.

Every successful sign-in and every failed attempt is recorded here, with the
device, browser, approximate location and IP. A session row is tied to the
refresh token it issued, so revoking it actually invalidates that session —
the refresh token can no longer be exchanged, which is what stops the session
from continuing once its short-lived access token expires.

Privacy: the IP is stored because a login history is useless without it, but
the user agent is reduced to a device + browser label rather than echoed raw,
and nothing here is ever shown to another account.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import LoginActivity, RefreshToken

logger = logging.getLogger(__name__)

# A small, honest device/browser parser. It does not try to be comprehensive;
# it produces a readable label and says "Unknown" rather than guessing.
_DEVICES = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("Macintosh", "macOS"),
    ("Mac OS X", "macOS"),
    ("Linux", "Linux"),
    ("CrOS", "ChromeOS"),
)
_BROWSERS = (
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("Chrome/", "Chrome"),
    ("Firefox/", "Firefox"),
    ("Safari/", "Safari"),
    ("curl/", "curl"),
    ("python-requests", "Python"),
)


def describe_device(user_agent: str | None) -> tuple[str, str]:
    """Return ``(device, browser)`` labels from a User-Agent string."""
    if not user_agent:
        return "Unknown", "Unknown"
    ua = user_agent
    device = next((label for needle, label in _DEVICES if needle in ua), "Unknown")
    # Chrome on iOS also advertises Safari, so order matters — the browser list
    # is checked top-down with the more specific tokens first.
    browser = next((label for needle, label in _BROWSERS if needle in ua), "Unknown")
    return device, browser


def _token_fingerprint(token: str | None) -> str | None:
    """A short, non-reversible marker so a session can be matched to its row.

    Storing the refresh token itself would turn this table into a credential
    store; a truncated hash is enough to identify a session and useless to an
    attacker.
    """
    if not token:
        return None
    return hashlib.sha256(token.encode()).hexdigest()[:16]


@dataclass(slots=True)
class RequestContext:
    """What we record about where a login came from."""

    ip: str | None
    user_agent: str | None
    location: str | None = None

    @property
    def device(self) -> str:
        return describe_device(self.user_agent)[0]

    @property
    def browser(self) -> str:
        return describe_device(self.user_agent)[1]


def record_login(
    db: Session,
    *,
    user_id: str | None,
    email: str,
    ctx: RequestContext,
    outcome: str = "success",
    refresh_token: str | None = None,
    detail: str | None = None,
) -> LoginActivity:
    """Write one login-activity row.

    ``outcome`` is one of ``success``, ``failure``, ``mfa_challenge`` or
    ``blocked``. A failed attempt still records the email that was tried, which
    is what makes a brute-force attempt visible to the account owner.
    """
    row = LoginActivity(
        user_id=user_id,
        email=email,
        outcome=outcome,
        ip_address=ctx.ip,
        user_agent=(ctx.user_agent or "")[:512] or None,
        device=ctx.device,
        browser=ctx.browser,
        location=ctx.location,
        session_fingerprint=_token_fingerprint(refresh_token),
        detail=detail,
    )
    db.add(row)
    db.flush()
    return row


def mark_current(db: Session, user_id: str, fingerprint: str | None) -> None:
    """Flag the session that just signed in, clearing any previous flag."""
    db.execute(update(LoginActivity).where(LoginActivity.user_id == user_id).values(is_current=False))
    if fingerprint:
        db.execute(
            update(LoginActivity)
            .where(
                LoginActivity.user_id == user_id,
                LoginActivity.session_fingerprint == fingerprint,
            )
            .values(is_current=True)
        )
    db.flush()


def activity_for(db: Session, user_id: str, limit: int = 50) -> list[LoginActivity]:
    return list(
        db.scalars(
            select(LoginActivity)
            .where(LoginActivity.user_id == user_id)
            .order_by(LoginActivity.created_at.desc())
            .limit(limit)
        )
    )


def active_sessions(db: Session, user_id: str) -> list[dict]:
    """Live sessions, joined to the refresh token that can still be exchanged.

    A session is *active* only while its refresh token is unrevoked and
    unexpired — which is exactly the condition that makes revoking it real.
    """
    now = datetime.now(timezone.utc)
    # The refresh-token table stores a hash, so match on the hash prefix we
    # recorded at issue time.
    by_prefix: dict[str, RefreshToken] = {}
    for row in db.scalars(select(RefreshToken).where(RefreshToken.user_id == user_id)):
        by_prefix[(row.token_hash or "")[:16]] = row

    out: list[dict] = []
    for act in activity_for(db, user_id, limit=100):
        if act.outcome != "success" or not act.session_fingerprint:
            continue
        token = by_prefix.get(act.session_fingerprint)
        expires = getattr(token, "expires_at", None)
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        active = bool(
            token is not None
            and token.revoked_at is None
            and (expires is None or expires > now)
        )
        out.append(
            {
                "id": act.id,
                "created_at": act.created_at.isoformat() if act.created_at else None,
                "device": act.device,
                "browser": act.browser,
                "location": act.location,
                "ip_address": act.ip_address,
                "is_current": act.is_current,
                "active": active,
                "revoked": bool(token is not None and token.revoked_at is not None),
            }
        )
    return out


def revoke_session(db: Session, user_id: str, activity_id: str) -> int:
    """Revoke the session behind one login-activity row.

    Returns the number of refresh tokens actually revoked. Revoking the token is
    what makes the action real: the client can no longer refresh, so the session
    dies when its access token expires.
    """
    act = db.scalar(
        select(LoginActivity).where(
            LoginActivity.id == activity_id, LoginActivity.user_id == user_id
        )
    )
    if act is None:
        return 0
    if not act.session_fingerprint:
        return 0
    now = datetime.now(timezone.utc)
    revoked = 0
    for row in db.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
    ):
        if (row.token_hash or "")[:16] == act.session_fingerprint:
            row.revoked_at = now
            revoked += 1
    act.is_current = False
    db.flush()
    return revoked


def revoke_others(db: Session, user_id: str, keep_fingerprint: str | None) -> int:
    """Revoke every session except the caller's own."""
    now = datetime.now(timezone.utc)
    revoked = 0
    for row in db.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
    ):
        if keep_fingerprint and (row.token_hash or "")[:16] == keep_fingerprint:
            continue
        row.revoked_at = now
        revoked += 1
    db.execute(
        update(LoginActivity)
        .where(
            LoginActivity.user_id == user_id,
            LoginActivity.session_fingerprint != (keep_fingerprint or ""),
        )
        .values(is_current=False)
    )
    db.flush()
    return revoked
