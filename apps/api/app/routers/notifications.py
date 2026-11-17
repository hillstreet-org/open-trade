"""Notifications."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Notification
from ..schemas import NotificationOut
from ..security import require_permission

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
def list_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = Query(default=False),
    user=Depends(require_permission("notifications:read")),
    db: Session = Depends(get_db),
) -> list[NotificationOut]:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit))
    return [NotificationOut.model_validate(r) for r in rows]


@router.get("/unread-count")
def unread_count(
    user=Depends(require_permission("notifications:read")), db: Session = Depends(get_db)
) -> dict:
    """Cheap badge count for the top-bar bell.

    A dedicated endpoint rather than filtering the list client-side: the bell
    polls this, and it must stay one indexed COUNT even with a long history.
    """
    total = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == user.id, Notification.read_at.is_(None)
        )
    )
    return {"unread": int(total or 0)}


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(
    notification_id: str,
    user=Depends(require_permission("notifications:write")),
    db: Session = Depends(get_db),
) -> NotificationOut:
    row = db.scalar(
        select(Notification).where(
            Notification.id == notification_id, Notification.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="notification not found")
    row.read_at = datetime.now(timezone.utc)
    db.flush()
    return NotificationOut.model_validate(row)


@router.post("/read-all", status_code=204, response_model=None)
def mark_all_read(
    user=Depends(require_permission("notifications:write")), db: Session = Depends(get_db)
) -> None:
    now = datetime.now(timezone.utc)
    for row in db.scalars(
        select(Notification).where(
            Notification.user_id == user.id, Notification.read_at.is_(None)
        )
    ):
        row.read_at = now
    db.flush()
