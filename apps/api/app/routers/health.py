"""Health checks and audit inspection."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import __version__
from ..audit import verify_chain
from ..config import settings
from ..db import get_db
from ..models import AgentEvent, AuditLog
from ..schemas import AuditOut, HealthOut
from ..security import require_permission
from ..services import market_service

router = APIRouter(tags=["health"])

_STARTED_AT = time.monotonic()


@router.get("/health", response_model=HealthOut)
def health(db: Session = Depends(get_db)) -> HealthOut:
    db_ok = True
    db_detail: dict = {"engine": "sqlite" if settings.is_sqlite else "postgresql"}
    try:
        db.execute(text("SELECT 1"))
        db_detail["latency_ms"] = 0
    except Exception as exc:  # noqa: BLE001
        db_ok = False
        db_detail["error"] = str(exc)[:200]

    try:
        feed = market_service().status().to_dict()
    except Exception as exc:  # noqa: BLE001
        feed = {"level": "offline", "message": str(exc)[:200]}

    counts: dict[str, int] = {}
    try:
        for status in ("queued", "processing", "done", "dead"):
            counts[status] = int(
                db.scalar(
                    select(func.count()).select_from(AgentEvent).where(AgentEvent.status == status)
                )
                or 0
            )
    except Exception:  # noqa: BLE001
        counts = {}

    overall = "ok" if db_ok else "degraded"
    return HealthOut(
        status=overall,
        version=__version__,
        environment=settings.environment,
        database={"ok": db_ok, **db_detail},
        market_data=feed,
        scheduler={"enabled": settings.scheduler_enabled, "tick_seconds": settings.scheduler_tick_seconds},
        agent_queue=counts,
        uptime_seconds=round(time.monotonic() - _STARTED_AT, 2),
    )


@router.get("/health/live")
def liveness() -> dict:
    return {"status": "alive", "at": datetime.now(timezone.utc).isoformat()}


@router.get("/health/ready")
def readiness(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception:  # noqa: BLE001
        return {"status": "not_ready"}


@router.get("/audit", response_model=list[AuditOut])
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    user=Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
) -> list[AuditOut]:
    rows = db.scalars(select(AuditLog).order_by(AuditLog.seq.desc()).limit(limit))
    return [AuditOut.model_validate(r) for r in rows]


@router.get("/audit/verify")
def audit_verify(
    user=Depends(require_permission("audit:read")), db: Session = Depends(get_db)
) -> dict:
    return verify_chain(db)
