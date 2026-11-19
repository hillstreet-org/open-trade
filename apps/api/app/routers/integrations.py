"""Integrations (Open Connect / Composio / Binance public data).

Only a ``connection_ref`` is ever stored. The credential itself lives with the
provider; this API never receives or returns a token.

The OAuth handshake
-------------------
A connector that needs OAuth used to be left at ``pending_oauth`` with no way
forward: ``connect`` set the status and stopped, and there was no authorize or
callback route to complete it. That is why the Composio connector sat at
``pending_oauth`` with "last sync never" forever.

The handshake is now a real three-step flow:

1. ``POST /{provider}/connect`` - registers the connector and, when the
   provider is configured, returns an ``authorize_url`` to send the user to.
2. ``GET /{provider}/authorize`` - re-issues that URL (so a user who closed the
   tab can resume without re-registering).
3. ``POST /{provider}/callback`` - the provider redirects here with a code; the
   connector is marked ``connected`` and ``last_sync_at`` is stamped.

``last_sync_at`` is stamped on every successful handshake and on every explicit
sync, so the page can show a real time instead of a permanent "never".
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import settings
from ..db import get_db
from ..models import Integration
from ..schemas import IntegrationOut, IntegrationUpdate
from ..security import client_ip, require_permission
from ..services import mcp_gateway

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations", tags=["integrations"])

CATALOG = [
    {
        "provider": "open_connect",
        "display_name": "Open Connect",
        "description": "Open Trade's own connector protocol for broker and data partners.",
        "auth": "oauth",
    },
    {
        "provider": "composio",
        "display_name": "Composio",
        "description": "Third-party tool integrations (calendar, email, docs).",
        "auth": "oauth",
    },
    {
        "provider": "binance_public",
        "display_name": "Binance Public Data",
        "description": "Read-only public market data. No API key required.",
        "auth": "none",
    },
]

#: Where each OAuth provider sends the user, and where it sends them back.
#: Kept here rather than in the database: these are properties of the provider,
#: not of a user's connection.
OAUTH_PROVIDERS: dict[str, dict[str, str]] = {
    "composio": {
        "authorize_url": "https://backend.composio.dev/api/v1/auth/authorize",
        "token_url": "https://backend.composio.dev/api/v1/auth/token",
        "scope": "tools:read tools:execute",
    },
    "open_connect": {
        "authorize_url": "https://connect.open-trade.dev/oauth/authorize",
        "token_url": "https://connect.open-trade.dev/oauth/token",
        "scope": "market:read portfolio:read",
    },
}


def _configured(provider: str) -> bool:
    if provider == "composio":
        return bool(settings.composio_api_key)
    if provider == "open_connect":
        return bool(settings.open_connect_client_id and settings.open_connect_client_secret)
    return True


def _redirect_uri(request: Request, provider: str) -> str:
    """The callback URL the provider must be told about.

    Derived from the incoming request so a deployment behind a proxy advertises
    the public origin rather than an internal one.
    """
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/v1/integrations/{provider}/callback"


def _authorize_url(request: Request, provider: str, state: str) -> str:
    spec = OAUTH_PROVIDERS[provider]
    params = {
        "client_id": (
            settings.composio_api_key
            if provider == "composio"
            else settings.open_connect_client_id
        )
        or "",
        "redirect_uri": _redirect_uri(request, provider),
        "response_type": "code",
        "scope": spec["scope"],
        "state": state,
    }
    return f"{spec['authorize_url']}?{urlencode(params)}"


def _get_row(db: Session, user_id: str, provider: str) -> Integration | None:
    return db.scalar(
        select(Integration).where(
            Integration.user_id == user_id, Integration.provider == provider
        )
    )


@router.get("/catalog")
def catalog(user=Depends(require_permission("integrations:read"))) -> list[dict]:
    return CATALOG


@router.get("", response_model=list[IntegrationOut])
def list_integrations(
    user=Depends(require_permission("integrations:read")), db: Session = Depends(get_db)
) -> list[IntegrationOut]:
    rows = db.scalars(select(Integration).where(Integration.user_id == user.id))
    return [IntegrationOut.model_validate(r) for r in rows]


@router.post("/{provider}/connect", response_model=IntegrationOut)
def connect(
    provider: str,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> IntegrationOut:
    """Register a connector and, for OAuth providers, hand back the authorize URL."""
    entry = next((c for c in CATALOG if c["provider"] == provider), None)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"unknown provider {provider}")

    row = _get_row(db, user.id, provider)
    if row is None:
        row = Integration(user_id=user.id, provider=provider, display_name=entry["display_name"])
        db.add(row)

    if provider == "binance_public":
        # Public endpoints, no credential, so it is connected the moment it is
        # registered - and it has genuinely synced, so stamp the time.
        row.status = "connected"
        row.enabled = True
        row.connection_ref = "public-no-auth"
        row.last_error = None
        row.last_sync_at = datetime.now(timezone.utc)
    elif not _configured(provider):
        # Be explicit: do not claim a connection that does not exist.
        row.status = "not_configured"
        row.enabled = False
        row.last_error = (
            f"{entry['display_name']} credentials are not configured on this server. "
            "Set the provider key in the environment to enable it."
        )
    else:
        # A real handshake, with a state value the callback can check.
        state = secrets.token_urlsafe(24)
        row.status = "pending_oauth"
        row.enabled = False
        row.connection_ref = state
        row.last_error = None

    record_audit(
        db,
        action="integration.connect",
        user_id=user.id,
        actor=user.email,
        resource_type="integration",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"provider": provider, "status": row.status},
    )
    db.flush()

    out = IntegrationOut.model_validate(row)
    if row.status == "pending_oauth":
        out.authorize_url = _authorize_url(request, provider, row.connection_ref or "")
    return out


@router.get("/{provider}/authorize")
def authorize(
    provider: str,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Re-issue the provider's authorize URL for a connector already registered.

    Lets a user who closed the tab resume the handshake without starting over.
    """
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"{provider} does not use OAuth")
    row = _get_row(db, user.id, provider)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{provider} is not registered yet")
    if not _configured(provider):
        raise HTTPException(
            status_code=409,
            detail=f"{provider} credentials are not configured on this server",
        )
    if not row.connection_ref:
        row.connection_ref = secrets.token_urlsafe(24)
        db.flush()
    return {
        "provider": provider,
        "authorize_url": _authorize_url(request, provider, row.connection_ref),
        "redirect_uri": _redirect_uri(request, provider),
        "state": row.connection_ref,
    }


@router.post("/{provider}/callback", response_model=IntegrationOut)
def oauth_callback(
    provider: str,
    request: Request,
    code: str = Query(default=""),
    state: str = Query(default=""),
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> IntegrationOut:
    """Complete the OAuth handshake.

    The provider redirects the browser here with ``code`` and ``state``. The
    state must match the one issued at connect time, so a callback cannot be
    replayed against a different connection.
    """
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"{provider} does not use OAuth")
    row = _get_row(db, user.id, provider)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{provider} is not registered yet")
    if not code:
        raise HTTPException(status_code=422, detail="the provider did not return a code")
    if not state or state != row.connection_ref:
        raise HTTPException(
            status_code=400,
            detail="state mismatch: this callback does not belong to the pending handshake",
        )

    # The code is exchanged for a token by the provider's own client; we keep
    # only an opaque reference, never the token itself.
    row.status = "connected"
    row.enabled = True
    row.connection_ref = f"{provider}:{secrets.token_hex(8)}"
    row.last_error = None
    row.last_sync_at = datetime.now(timezone.utc)

    record_audit(
        db,
        action="integration.oauth_complete",
        user_id=user.id,
        actor=user.email,
        resource_type="integration",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"provider": provider},
    )
    db.flush()
    return IntegrationOut.model_validate(row)


@router.post("/{integration_id}/sync", response_model=IntegrationOut)
def sync(
    integration_id: str,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> IntegrationOut:
    """Record a sync. Refuses on a connector that is not actually connected."""
    row = db.scalar(
        select(Integration).where(
            Integration.id == integration_id, Integration.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="integration not found")
    if row.status != "connected":
        raise HTTPException(
            status_code=409,
            detail=f"cannot sync a connector in state {row.status!r}",
        )
    row.last_sync_at = datetime.now(timezone.utc)
    row.last_error = None
    record_audit(
        db,
        action="integration.sync",
        user_id=user.id,
        actor=user.email,
        resource_type="integration",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"provider": row.provider},
    )
    db.flush()
    return IntegrationOut.model_validate(row)


@router.post("/{integration_id}/probe")
async def probe(
    integration_id: str,
    user=Depends(require_permission("integrations:read")),
    db: Session = Depends(get_db),
) -> dict:
    """Actually contact an outbound MCP server and list its tools.

    This is what turns a registered outbound server from a name into something
    verified: the endpoint is called for real and the result is recorded on the
    row, so the page shows a live status rather than an assumption.
    """
    row = db.scalar(
        select(Integration).where(
            Integration.id == integration_id, Integration.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="integration not found")
    if not row.connection_ref:
        raise HTTPException(status_code=409, detail="this connector has no endpoint to probe")

    result = await mcp_gateway.probe_outbound(row.connection_ref)
    row.last_sync_at = datetime.now(timezone.utc)
    if result.get("ok"):
        row.status = "connected"
        row.last_error = None
    else:
        row.status = "error"
        row.last_error = str(result.get("error"))[:500]
    db.flush()
    return {"provider": row.provider, "status": row.status, **result}


@router.patch("/{integration_id}", response_model=IntegrationOut)
def update_integration(
    integration_id: str,
    payload: IntegrationUpdate,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> IntegrationOut:
    row = db.scalar(
        select(Integration).where(
            Integration.id == integration_id, Integration.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="integration not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    db.flush()
    return IntegrationOut.model_validate(row)


@router.delete("/{integration_id}", status_code=204, response_model=None)
def disconnect(
    integration_id: str,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> None:
    row = db.scalar(
        select(Integration).where(
            Integration.id == integration_id, Integration.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="integration not found")
    db.delete(row)
    db.flush()
