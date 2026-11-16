"""User settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Setting
from ..schemas import SettingOut, SettingUpdate
from ..security import require_permission

router = APIRouter(prefix="/settings", tags=["settings"])

DEFAULTS = {
    "theme": "dark",
    "display_currency": "PHP",
    "notifications_email": False,
    "notifications_agent": True,
    "notifications_risk": True,
    "confirm_orders": True,
}


@router.get("", response_model=list[SettingOut])
def list_settings(
    user=Depends(require_permission("settings:write")), db: Session = Depends(get_db)
) -> list[SettingOut]:
    rows = {r.key: r for r in db.scalars(select(Setting).where(Setting.user_id == user.id))}
    out = [
        SettingOut(key=k, value=rows[k].value if k in rows else v) for k, v in DEFAULTS.items()
    ]
    for key, row in rows.items():
        if key not in DEFAULTS:
            out.append(SettingOut(key=key, value=row.value))
    return out


@router.put("", response_model=SettingOut)
def upsert_setting(
    payload: SettingUpdate,
    user=Depends(require_permission("settings:write")),
    db: Session = Depends(get_db),
) -> SettingOut:
    row = db.scalar(
        select(Setting).where(Setting.user_id == user.id, Setting.key == payload.key)
    )
    if row is None:
        row = Setting(user_id=user.id, key=payload.key, value=payload.value)
        db.add(row)
    else:
        row.value = payload.value
    db.flush()
    return SettingOut(key=row.key, value=row.value)
