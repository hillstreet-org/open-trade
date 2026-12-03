"""Health checks and audit inspection."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
<<<<<<< HEAD
from fastapi.responses import JSONResponse
=======
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import __version__
from ..audit import verify_chain
from ..config import settings
from ..db import get_db
from ..models import AgentEvent, AuditLog
from ..schemas import AuditOut, HealthOut
from ..security import require_permission
from ..services import fx_converter, market_service

router = APIRouter(tags=["health"])

_STARTED_AT = time.monotonic()


@router.get("/health", response_model=HealthOut)
def health(db: Session = Depends(get_db)) -> HealthOut:
    db_ok = True
    db_detail: dict = {"engine": "sqlite" if settings.is_sqlite else "postgresql"}
    try:
<<<<<<< HEAD
        started = time.perf_counter()
        db.execute(text("SELECT 1"))
        # Report the round-trip we actually measured. A hardcoded 0 made the
        # probe look perfect even when the database was slow, which is exactly
        # the case an operator opens this endpoint to diagnose.
        db_detail["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
=======
        db.execute(text("SELECT 1"))
        db_detail["latency_ms"] = 0
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
    except Exception as exc:  # noqa: BLE001
        db_ok = False
        db_detail["error"] = str(exc)[:200]

    try:
        feed = market_service().status().to_dict()
    except Exception as exc:  # noqa: BLE001
        feed = {"level": "offline", "message": str(exc)[:200]}

    # FX freshness is reported from the cached rate only: health must never
    # block on a vendor call. ``stale`` tells the operator the number is old.
    try:
        fx_state = fx_converter().status()
    except Exception as exc:  # noqa: BLE001
        fx_state = {"error": str(exc)[:200], "stale": True}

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
        fx=fx_state,
        scheduler={"enabled": settings.scheduler_enabled, "tick_seconds": settings.scheduler_tick_seconds},
        agent_queue=counts,
        uptime_seconds=round(time.monotonic() - _STARTED_AT, 2),
<<<<<<< HEAD
        # Stated from configuration, not left to the schema default: the
        # config-drift gate in maintenance.yml asserts this value, and a
        # default would make that assertion unfalsifiable.
        trading_mode=settings.trading_mode,
=======
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
    )


@router.get("/health/live")
def liveness() -> dict:
    return {"status": "alive", "at": datetime.now(timezone.utc).isoformat()}


@router.get("/health/storage")
def storage_health() -> dict:
    """Report object-storage reachability without failing the whole health check.

    Object storage is optional: exports and backtest artefacts need it, the
    trading path does not. A misconfigured bucket must not make the service
    look unhealthy, so this is a separate endpoint.
    """
    if not settings.object_storage_configured:
        return {"configured": False, "ok": False, "detail": "object storage not configured"}

    try:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name=settings.r2_region,
            config=Config(signature_version="s3v4", retries={"max_attempts": 2}),
        )
        client.head_bucket(Bucket=settings.r2_bucket)
        return {"configured": True, "ok": True, "bucket": settings.r2_bucket}
    except Exception as exc:  # noqa: BLE001
        return {
            "configured": True,
            "ok": False,
            "bucket": settings.r2_bucket,
            "error": str(exc)[:200],
        }


@router.get("/health/ready")
<<<<<<< HEAD
def readiness(db: Session = Depends(get_db)) -> JSONResponse:
    """Readiness probe.

    A readiness probe is consumed by its **status code**: Railway, Kubernetes
    and load balancers all treat any 2xx as "ready" and keep routing traffic to
    the instance. Returning ``200`` with ``{"status": "not_ready"}`` therefore
    told every such probe that a database-less instance was ready. Signal
    not-ready with ``503`` so the probe can actually act on it.
    """
    try:
        db.execute(text("SELECT 1"))
        return JSONResponse(status_code=200, content={"status": "ready"})
    except Exception:  # noqa: BLE001
        return JSONResponse(status_code=503, content={"status": "not_ready"})
=======
def readiness(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception:  # noqa: BLE001
        return {"status": "not_ready"}
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)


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
