"""Integrations (Open Connect / Composio).

Only a ``connection_ref`` is ever stored. The credential itself lives with the
provider; this API never receives or returns a token.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import settings
from ..db import get_db
from ..models import Integration
from ..schemas import IntegrationOut, IntegrationUpdate
from ..security import require_permission

router = APIRouter(prefix="/integrations", tags=["integrations"])

CATALOG = [
    {"provider": "open_connect", "display_name": "Open Connect", "description": "Open Trade's own connector protocol for broker and data partners."},
    {"provider": "composio", "display_name": "Composio", "description": "Third-party tool integrations (calendar, email, docs)."},
    {"provider": "binance_public", "display_name": "Binance Public Data", "description": "Read-only public market data. No API key required."},
]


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
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> IntegrationOut:
    entry = next((c for c in CATALOG if c["provider"] == provider), None)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"unknown provider {provider}")

    configured = bool(
        settings.composio_api_key if provider == "composio" else settings.open_connect_client_id
    )
    row = db.scalar(
        select(Integration).where(
            Integration.user_id == user.id, Integration.provider == provider
        )
    )
    if row is None:
        row = Integration(user_id=user.id, provider=provider, display_name=entry["display_name"])
        db.add(row)

    if provider == "binance_public":
        row.status = "connected"
        row.enabled = True
        row.connection_ref = "public-no-auth"
    elif not configured:
        # Be explicit: do not claim a connection that does not exist.
        row.status = "not_configured"
        row.enabled = False
        row.last_error = (
            f"{entry['display_name']} credentials are not configured on this server. "
            "Set the provider key in the environment to enable it."
        )
    else:
        row.status = "pending_oauth"
        row.enabled = False
        row.last_error = "Complete the OAuth handshake with the provider to finish connecting."

    record_audit(
        db, action="integration.connect", user_id=user.id, actor=user.email,
        resource_type="integration", resource_id=row.id,
        detail={"provider": provider, "status": row.status},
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
