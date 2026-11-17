"""AI provider manager.

Endpoints
---------
``GET    /ai-providers/catalog``          the four supported provider types
``GET    /ai-providers``                  configured providers (keys masked)
``POST   /ai-providers``                  add one; the key is encrypted on write
``PATCH  /ai-providers/{id}``             rename / re-point / enable / set default
``POST   /ai-providers/{id}/test``        real models-list call with the stored key
``POST   /ai-providers/{id}/rotate``      replace the key, keep the row
``POST   /ai-providers/{id}/revoke``      destroy the key, disable the row
``DELETE /ai-providers/{id}``             remove the row entirely

Every response carries the masked key only. No endpoint returns plaintext.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..crypto import SecretDecryptionError
from ..db import get_db
from ..models import AIProvider
from ..schemas import (
    AIProviderCatalogEntry,
    AIProviderCreate,
    AIProviderOut,
    AIProviderRotate,
    AIProviderTestOut,
    AIProviderUpdate,
)
from ..security import require_permission
from ..services import ai_providers as svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai-providers", tags=["ai-providers"])


def _to_out(row: AIProvider) -> AIProviderOut:
    out = AIProviderOut.model_validate(row)
    out.has_key = bool(row.api_key_ciphertext)
    return out


def _owned(db: Session, user_id: str, provider_id: str) -> AIProvider:
    row = db.scalar(
        select(AIProvider).where(AIProvider.id == provider_id, AIProvider.user_id == user_id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="provider not found")
    return row


@router.get("/catalog", response_model=list[AIProviderCatalogEntry])
def catalog(user=Depends(require_permission("integrations:read"))) -> list[AIProviderCatalogEntry]:
    return [
        AIProviderCatalogEntry(
            provider=key,
            display_name=str(entry["display_name"]),
            base_url=str(entry["base_url"]),
            default_models=list(entry["default_models"]),  # type: ignore[arg-type]
            docs=str(entry["docs"]),
        )
        for key, entry in svc.PROVIDER_CATALOG.items()
    ]


@router.get("", response_model=list[AIProviderOut])
def list_providers(
    user=Depends(require_permission("integrations:read")), db: Session = Depends(get_db)
) -> list[AIProviderOut]:
    return [_to_out(row) for row in svc.list_providers(db, user.id)]


@router.post("", response_model=AIProviderOut, status_code=status.HTTP_201_CREATED)
def create_provider(
    payload: AIProviderCreate,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> AIProviderOut:
    entry = svc.PROVIDER_CATALOG[payload.provider]
    base_url = payload.base_url or str(entry["base_url"])

    existing = db.scalar(
        select(AIProvider).where(
            AIProvider.user_id == user.id,
            AIProvider.provider == payload.provider,
            AIProvider.display_name == payload.display_name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="a provider with that name already exists; rotate its key instead",
        )

    row = AIProvider(
        user_id=user.id,
        provider=payload.provider,
        display_name=payload.display_name,
        base_url=base_url,
        model_list=payload.model_list or list(entry["default_models"]),  # type: ignore[arg-type]
        enabled=payload.enabled,
        is_default=payload.is_default,
    )
    svc.store_key(row, payload.api_key)
    db.add(row)
    db.flush()

    if payload.is_default:
        svc.clear_other_defaults(db, user.id, row.id)

    record_audit(
        db,
        action="ai_provider.create",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        detail={
            "provider": row.provider,
            "base_url": row.base_url,
            "key_fingerprint": row.api_key_fingerprint,
        },
    )
    db.flush()
    return _to_out(row)


@router.patch("/{provider_id}", response_model=AIProviderOut)
def update_provider(
    provider_id: str,
    payload: AIProviderUpdate,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> AIProviderOut:
    row = _owned(db, user.id, provider_id)
    data = payload.model_dump(exclude_unset=True)

    if "base_url" in data and data["base_url"]:
        if not str(data["base_url"]).startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="base_url must be an http(s) URL")
        data["base_url"] = str(data["base_url"]).rstrip("/")

    for key, value in data.items():
        setattr(row, key, value)

    if data.get("is_default"):
        svc.clear_other_defaults(db, user.id, row.id)

    record_audit(
        db,
        action="ai_provider.update",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        detail={"fields": sorted(data)},
    )
    db.flush()
    return _to_out(row)


@router.post("/{provider_id}/test", response_model=AIProviderTestOut)
async def test_provider(
    provider_id: str,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> AIProviderTestOut:
    row = _owned(db, user.id, provider_id)
    if not row.api_key_ciphertext:
        raise HTTPException(
            status_code=409, detail="this provider has no stored key; add or rotate one first"
        )
    try:
        api_key = svc.read_key(row)
    except SecretDecryptionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    result = await svc.test_connection(row.provider, row.base_url, api_key)
    tested_at = datetime.now(timezone.utc)
    row.last_tested_at = tested_at
    row.last_test_ok = result.ok
    row.last_test_error = result.error
    if result.ok and result.models:
        # Adopt the provider's own model list when the operator left it empty.
        if not row.model_list:
            row.model_list = result.models[:20]

    record_audit(
        db,
        action="ai_provider.test",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        outcome="success" if result.ok else "failure",
        detail={
            "provider": row.provider,
            "status_code": result.status_code,
            "model_count": result.model_count,
            "error": result.error,
        },
    )
    db.flush()
    return AIProviderTestOut(
        ok=result.ok,
        status_code=result.status_code,
        model_count=result.model_count,
        models=result.models,
        error=result.error,
        latency_ms=result.latency_ms,
        tested_at=tested_at,
    )


@router.post("/{provider_id}/rotate", response_model=AIProviderOut)
def rotate_key(
    provider_id: str,
    payload: AIProviderRotate,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> AIProviderOut:
    row = _owned(db, user.id, provider_id)
    previous = row.api_key_fingerprint
    svc.store_key(row, payload.api_key)
    row.revoked_at = None
    row.enabled = True
    row.last_test_ok = None
    row.last_test_error = None

    record_audit(
        db,
        action="ai_provider.rotate",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        detail={
            "provider": row.provider,
            "previous_fingerprint": previous,
            "new_fingerprint": row.api_key_fingerprint,
        },
    )
    db.flush()
    return _to_out(row)


@router.post("/{provider_id}/revoke", response_model=AIProviderOut)
def revoke_key(
    provider_id: str,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> AIProviderOut:
    row = _owned(db, user.id, provider_id)
    fingerprint = row.api_key_fingerprint
    svc.revoke_key(row)
    record_audit(
        db,
        action="ai_provider.revoke",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        detail={"provider": row.provider, "revoked_fingerprint": fingerprint},
    )
    db.flush()
    return _to_out(row)


@router.delete("/{provider_id}", status_code=204, response_model=None)
def delete_provider(
    provider_id: str,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> None:
    row = _owned(db, user.id, provider_id)
    record_audit(
        db,
        action="ai_provider.delete",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        detail={"provider": row.provider, "display_name": row.display_name},
    )
    db.delete(row)
    db.flush()
