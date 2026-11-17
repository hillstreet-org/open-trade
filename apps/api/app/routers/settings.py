"""User settings: simulation parameters and risk limits.

Every value here is consumed by the paper-trading engine (fees, slippage) or by
the risk gate (position, daily-loss, drawdown and open-position limits). The
defaults are seeded on first read so the Settings page is populated on first
load rather than showing empty inputs.

Nothing in this router can enable live trading. These are simulation knobs.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..schemas import SettingOut, SettingUpdate
from ..security import client_ip, require_permission
from ..services import settings_service
from ..services.settings_service import FIELDS, SettingError

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=list[SettingOut])
def list_settings(
    user=Depends(require_permission("settings:write")), db: Session = Depends(get_db)
) -> list[SettingOut]:
    """Every setting for the caller, with defaults seeded and filled in."""
    values = settings_service.all_for(db, user.id)
    # Editable fields first, in the order the page renders them, then the rest.
    ordered = [f.key for f in FIELDS] + [k for k in values if k not in settings_service.BY_KEY]
    return [SettingOut(key=k, value=values[k]) for k in ordered if k in values]


@router.get("/fields")
def list_fields() -> list[dict]:
    """Field metadata so the UI can render labels, units and bounds.

    Served from the same definition the API validates against, so the page can
    never drift from what the backend accepts.
    """
    return [
        {
            "key": f.key,
            "label": f.label,
            "kind": f.kind,
            "default": f.default,
            "minimum": f.minimum,
            "maximum": f.maximum,
            "unit": f.unit,
            "help": f.help,
        }
        for f in FIELDS
    ]


@router.put("", response_model=SettingOut)
def upsert_setting(
    payload: SettingUpdate,
    request: Request,
    user=Depends(require_permission("settings:write")),
    db: Session = Depends(get_db),
) -> SettingOut:
    try:
        value = settings_service.set_value(db, user.id, payload.key, payload.value)
    except SettingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    record_audit(
        db,
        action="settings.update",
        user_id=user.id,
        actor=user.email,
        resource_type="setting",
        resource_id=payload.key,
        ip_address=client_ip(request),
        detail={"key": payload.key, "value": value, "simulated": True},
    )
    db.flush()
    return SettingOut(key=payload.key, value=value)
