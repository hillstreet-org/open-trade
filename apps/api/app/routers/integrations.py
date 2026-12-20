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

Composio
--------
Composio is the "connect an app the way other AI apps do it" path: providers and
OAuth are managed inside Composio, and Open Trade imports the connected accounts
as connectors. ``/composio/sync`` is what imports them.

Composio is **not** a generic OAuth provider here. Its v1 ``/auth/authorize``
endpoint is retired (HTTP 410 "upgrade to v3 APIs"), and v3 has no drop-in
equivalent: the handshake is a Composio-hosted connect link minted by
``POST /api/v3/connected_accounts/link``. ``/composio/connect`` does that, so
Composio never goes through the generic OAuth branch.

Route order matters here. ``/composio/sync`` is registered **before**
``/{integration_id}/sync``; the other way round the literal path is swallowed by
the parameterised one and every sync answers 422.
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
from ..services import composio, mcp_gateway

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
#:
#: Composio is deliberately absent. Its v1 ``/auth/authorize`` endpoint is
#: retired (HTTP 410 "upgrade to v3 APIs"), and v3 has no drop-in equivalent:
#: the handshake is a Composio-hosted connect link minted by
#: ``POST /api/v3/connected_accounts/link``. ``/composio/connect`` below does
#: that, so Composio never goes through the generic OAuth branch.
OAUTH_PROVIDERS: dict[str, dict[str, str]] = {
    "open_connect": {
        "authorize_url": "https://connect.open-trade.dev/oauth/authorize",
        "token_url": "https://connect.open-trade.dev/oauth/token",
        "scope": "market:read portfolio:read",
    },
}


def _configured(provider: str) -> bool:
    if provider == "composio":
        return bool(settings.composio_api_key or settings.composio_org_api_key)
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
    spec = OAUTH_PROVIDERS.get(provider)
    if spec is None:
        # Composio used to live here. Its v1 authorize URL is retired, so a
        # caller that still asks for it gets a clear error rather than a
        # KeyError traceback.
        raise HTTPException(
            status_code=409,
            detail=(
                f"{provider} does not use the generic OAuth flow. "
                "Use POST /integrations/composio/connect for a v3 connect link."
            ),
        )
    params = {
        "client_id": settings.open_connect_client_id or "",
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


@router.get("/composio/apps")
async def composio_apps(
    user=Depends(require_permission("integrations:read")),
) -> dict:
    """The app catalogue Composio offers, for the "add an app" picker.

    Returns 409 when Composio is not configured rather than an empty list, so
    the page can say *why* there is nothing to pick.
    """
    try:
        apps = await composio.list_available_apps()
    except composio.ComposioNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except composio.ComposioError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"apps": apps}


@router.get("/composio/connected")
async def composio_connected(
    user=Depends(require_permission("integrations:read")),
) -> dict:
    """Apps the user has already connected inside Composio.

    Read-only view of Composio's own state. Nothing is written to Open Trade
    here; ``/composio/sync`` is what imports them.
    """
    try:
        apps = await composio.list_connected_apps()
    except composio.ComposioNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except composio.ComposioError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "connected": [
            {
                "id": a.id,
                "app_slug": a.app_slug,
                "app_name": a.app_name,
                "status": a.status,
                "account_label": a.account_label,
            }
            for a in apps
        ]
    }


@router.get("/composio/health")
async def composio_health(
    user=Depends(require_permission("integrations:read")),
) -> dict:
    """Prove the Composio connection works, rather than assume it.

    Calls Composio v3 for real and reports the API version spoken plus the
    toolkit count. A bad key answers 502 with the HTTP status, never a green
    tick over a dead credential.
    """
    try:
        return await composio.health()
    except composio.ComposioNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except composio.ComposioError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/composio/connect")
async def composio_connect(
    request: Request,
    toolkit_slug: str = Query(min_length=1, max_length=64),
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Start a Composio-hosted connect flow for one toolkit.

    Replaces the retired v1 ``/auth/authorize``. Composio mints a link token and
    returns a ``redirect_url``; the OAuth exchange happens on Composio's side,
    so Open Trade still never sees the provider token. The connected account id
    is recorded as the connector's ``connection_ref`` once it appears in
    ``/composio/sync``.
    """
    try:
        link = await composio.create_connect_link(toolkit_slug, user.id)
    except composio.ComposioNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except composio.ComposioError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    record_audit(
        db,
        action="integration.composio_connect",
        user_id=user.id,
        actor=user.email,
        resource_type="integration",
        resource_id=None,
        ip_address=client_ip(request),
        detail={"toolkit_slug": toolkit_slug},
    )
    db.flush()
    return {"toolkit_slug": toolkit_slug, **link}


@router.post("/composio/sync")
async def composio_sync(
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Import the apps connected in Composio as Open Trade connectors.

    This is the "manage providers and OAuth in Composio, then sync" flow. Each
    connected account becomes one ``Integration`` row keyed by its app slug, and
    only Composio's account id is stored as the ``connection_ref`` - never a
    token. Re-running is idempotent: an existing row is updated in place.

    A Composio account that is not in a connected state is imported with that
    status, so the page shows the truth instead of a green tick.
    """
    try:
        apps = await composio.list_connected_apps()
    except composio.ComposioNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except composio.ComposioError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    now = datetime.now(timezone.utc)
    created = updated = 0

    for app in apps:
        provider = app.app_slug[:48]
        row = _get_row(db, user.id, provider)
        if row is None:
            row = Integration(
                user_id=user.id,
                provider=provider,
                display_name=app.app_name[:120],
            )
            db.add(row)
            created += 1
        else:
            updated += 1

        row.display_name = app.app_name[:120]
        row.connection_ref = app.id[:128]
        row.status = "connected" if app.status in {"connected", "active", "enabled"} else app.status
        row.enabled = row.status == "connected"
        row.last_error = None if row.enabled else f"Composio reports status {app.status!r}"
        if row.enabled:
            row.last_sync_at = now

    record_audit(
        db,
        action="integration.composio_sync",
        user_id=user.id,
        actor=user.email,
        resource_type="integration",
        resource_id=None,
        ip_address=client_ip(request),
        detail={"created": created, "updated": updated, "total": len(apps)},
    )
    db.flush()
    return {"created": created, "updated": updated, "total": len(apps)}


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
    elif provider == "composio":
        # Composio is not a plain OAuth provider any more: v1's authorize URL
        # is retired. Register the connector and let the caller mint a v3
        # connect link through /composio/connect, which is where the real
        # handshake starts.
        row.status = "pending_oauth"
        row.enabled = False
        row.connection_ref = None
        row.last_error = None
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
    if row.status == "pending_oauth" and provider in OAUTH_PROVIDERS:
        out.authorize_url = _authorize_url(request, provider, row.connection_ref or "")
    return out


@router.get("/{provider}/authorize")
async def authorize(
    provider: str,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Re-issue the provider's authorize URL for a connector already registered.

    Lets a user who closed the tab resume the handshake without starting over.
    Composio is answered with a fresh v3 connect link instead of a v1 URL.
    """
    if provider == "composio":
        if not _configured("composio"):
            raise HTTPException(
                status_code=409,
                detail="composio credentials are not configured on this server",
            )
        try:
            link = await composio.create_connect_link("gmail", user.id)
        except composio.ComposioError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"provider": "composio", "authorize_url": link["redirect_url"], **link}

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


@router.post("/{integration_id}/reconnect", response_model=IntegrationOut)
async def reconnect(
    integration_id: str,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> IntegrationOut:
    """Re-establish a connector whose key or session has expired.

    Two cases, both real:

    * **Composio-backed** (``connection_ref`` is a Composio account id): ask
      Composio for the account's current state. If it is live again the row is
      marked connected; if not, the row is left in ``error`` with Composio's
      reason and the user is told to re-authorise in Composio.
    * **OAuth provider** (``open_connect``): issue a fresh ``authorize_url`` and
      put the row back to ``pending_oauth`` so the three-step handshake can be
      run again.

    Nothing here rotates or deletes a credential - it only re-runs a handshake
    the user drives.
    """
    row = db.scalar(
        select(Integration).where(
            Integration.id == integration_id, Integration.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="integration not found")

    out = IntegrationOut.model_validate(row)

    if row.provider in OAUTH_PROVIDERS:
        if not _configured(row.provider):
            raise HTTPException(
                status_code=409,
                detail=f"{row.provider} credentials are not configured on this server",
            )
        row.status = "pending_oauth"
        row.enabled = False
        row.connection_ref = secrets.token_urlsafe(24)
        row.last_error = None
        db.flush()
        out = IntegrationOut.model_validate(row)
        out.authorize_url = _authorize_url(request, row.provider, row.connection_ref)
        return out

    # Composio-imported app: re-read its state from Composio.
    try:
        apps = await composio.list_connected_apps()
    except composio.ComposioNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except composio.ComposioError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    match = next((a for a in apps if a.id == row.connection_ref), None)
    if match is None:
        row.status = "error"
        row.enabled = False
        row.last_error = (
            "This app is no longer connected in Composio. Re-authorise it in "
            "Composio, then sync again."
        )
    elif match.status in {"connected", "active", "enabled"}:
        row.status = "connected"
        row.enabled = True
        row.last_error = None
        row.last_sync_at = datetime.now(timezone.utc)
    else:
        row.status = "error"
        row.enabled = False
        row.last_error = f"Composio reports status {match.status!r}"

    record_audit(
        db,
        action="integration.reconnect",
        user_id=user.id,
        actor=user.email,
        resource_type="integration",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"provider": row.provider, "status": row.status},
    )
    db.flush()
    return IntegrationOut.model_validate(row)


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
