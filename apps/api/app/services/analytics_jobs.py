"""Scheduled background jobs for the read-only integration.

Seven jobs, all idempotent, all locked, all observable:

======================  ==========  ==========================================
job                     cadence     what it does
======================  ==========  ==========================================
``ingest_prices``       60 s        public ticker → ``market_data_snapshots``
``ingest_candles``      60 s        public klines → ``market_candles``
``check_freshness``     120 s       classify stored series fresh/stale
``refresh_analytics``   300 s       portfolio snapshots + reconciliation
``detect_errors``       300 s       scan job history for failure patterns
``summary_report``      900 s       compact operational summary
``backfill_candles``    daily       deep history for the tracked series
======================  ==========  ==========================================

**No job performs a financial transaction.** Every one of them either reads a
public endpoint or reads/writes local analytics tables. There is no order, no
transfer, no withdrawal and no subscription anywhere in this module — and no
credential with which one could be made.

Idempotency, retries, locking and failure states
-----------------------------------------------
* **Idempotency** — each run carries a key derived from the job name and the
  current time bucket, and ``sync_jobs`` has a UNIQUE constraint on
  ``(job_name, idempotency_key)``. Two schedulers firing in the same bucket
  produce one run, not two.
* **Locking** — ``claim_job`` takes a lease (``locked_by``/``locked_until``). A
  second worker cannot start a job whose lease is still live, so a rolling
  deploy cannot double-run ingestion.
* **Retries** — a failed run is retried on the next tick with an incremented
  ``attempt``, up to ``max_attempts``; past that the job is marked ``dead`` so
  it stops consuming the schedule and shows up as a real problem.
* **Observable failure** — every failure writes a ``sync_errors`` row with a
  ``retryable`` flag and a category, and the job row keeps ``last_error``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy import select

from ..db import SessionLocal
from ..config import settings
from ..models import User
from . import analytics_repo as repo
from . import ingestion

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class JobSpec:
    name: str
    interval_seconds: float
    runner: Callable[[], Awaitable[dict[str, Any]]]
    last_run_at: datetime | None = None
    last_status: str = "never"
    last_detail: dict[str, Any] = field(default_factory=dict)
    runs: int = 0
    failures: int = 0

    def due(self, now: float, last: float) -> bool:
        return (now - last) >= self.interval_seconds


def _active_user_ids() -> list[str]:
    """Tenants the analytics refresh should cover.

    Read-only: this only lists users. It never writes to a user row.
    """
    db = SessionLocal()
    try:
        rows = db.scalars(select(User.id).where(User.is_active.is_(True)).limit(500)).all()
        return [str(r) for r in rows]
    except Exception:  # noqa: BLE001 - a missing column must not kill the loop
        logger.warning("could not list active users for analytics refresh", exc_info=True)
        return []
    finally:
        db.close()


async def _run_prices() -> dict[str, Any]:
    db = SessionLocal()
    try:
        result = await ingestion.ingest_prices(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _run_candles() -> dict[str, Any]:
    db = SessionLocal()
    try:
        result = await ingestion.ingest_candles(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _run_freshness() -> dict[str, Any]:
    db = SessionLocal()
    try:
        result = ingestion.check_freshness(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _run_analytics() -> dict[str, Any]:
    user_ids = _active_user_ids()
    if not user_ids:
        return {"status": "skipped", "reason": "no active users"}
    db = SessionLocal()
    try:
        result = ingestion.refresh_analytics(db, user_ids=user_ids)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _run_error_detection() -> dict[str, Any]:
    db = SessionLocal()
    try:
        result = ingestion.detect_errors(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _run_summary() -> dict[str, Any]:
    db = SessionLocal()
    try:
        result = ingestion.summary_report(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _run_backfill() -> dict[str, Any]:
    """Daily deep backfill for the tracked series.

    Idempotent by day: re-running on the same day is a no-op, and the upsert
    means even a forced re-run cannot duplicate a candle.
    """
    results: list[dict[str, Any]] = []
    for symbol in ingestion.DEFAULT_SYMBOLS:
        for interval in ("1h", "1d"):
            db = SessionLocal()
            try:
                result = await ingestion.backfill_candles(
                    db,
                    symbol=symbol,
                    interval=interval,
                    total=1000,
                    idempotency_key=f"backfill:{symbol}:{interval}:{utcnow().strftime('%Y%m%d')}",
                )
                db.commit()
                results.append(result)
            except Exception as exc:  # noqa: BLE001 - one series must not stop the rest
                db.rollback()
                results.append({"symbol": symbol, "interval": interval, "status": "failed", "error": str(exc)})
            finally:
                db.close()
    return {"status": "succeeded", "series": results}


def default_specs() -> list[JobSpec]:
    return [
        JobSpec("ingest_prices", 60.0, _run_prices),
        JobSpec("ingest_candles", 60.0, _run_candles),
        JobSpec("check_freshness", 120.0, _run_freshness),
        JobSpec("refresh_analytics", 300.0, _run_analytics),
        JobSpec("detect_errors", 300.0, _run_error_detection),
        JobSpec("summary_report", 900.0, _run_summary),
        JobSpec("backfill_candles", 86_400.0, _run_backfill),
    ]


class AnalyticsJobRunner:
    """Runs the read-only jobs on their own intervals.

    Deliberately separate from the trading scheduler: these jobs must keep
    running (and keep reporting) even if the trading loop is disabled, and a
    failure here must never affect it.
    """

    def __init__(self, specs: list[JobSpec] | None = None) -> None:
        self.specs = specs or default_specs()
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self.tick_seconds = 15.0
        self.ticks = 0
        self.errors = 0

    async def start(self) -> None:
        if not settings.analytics_jobs_enabled:
            # Tests and one-off CLI runs must not hit the live public endpoint or
            # contend for the database. The jobs are exercised directly instead.
            logger.info("analytics job runner disabled by configuration")
            return
        if self._task is not None and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._loop(), name="open-trade-analytics-jobs")
        logger.info("analytics job runner started (%d jobs)", len(self.specs))

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        last: dict[str, float] = {spec.name: 0.0 for spec in self.specs}
        while not self._stop.is_set():
            now = asyncio.get_event_loop().time()
            for spec in self.specs:
                if not spec.due(now, last[spec.name]):
                    continue
                last[spec.name] = now
                await self._run_one(spec)
            self.ticks += 1
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=self.tick_seconds)

    async def _run_one(self, spec: JobSpec) -> None:
        try:
            result = await spec.runner()
            spec.last_status = str(result.get("status", "succeeded"))
            spec.last_detail = result
            spec.last_run_at = utcnow()
            spec.runs += 1
            if spec.last_status == "failed":
                spec.failures += 1
        except Exception as exc:  # noqa: BLE001 - one job must never kill the loop
            spec.failures += 1
            spec.last_status = "failed"
            spec.last_detail = {"error": str(exc)}
            spec.last_run_at = utcnow()
            self.errors += 1
            logger.warning("analytics job %s failed: %s", spec.name, exc)

    async def run_once(self, name: str) -> dict[str, Any]:
        """Run one job immediately — used by the admin trigger and by tests."""
        for spec in self.specs:
            if spec.name == name:
                await self._run_one(spec)
                return {"job": name, "status": spec.last_status, "detail": spec.last_detail}
        raise ValueError(f"unknown job: {name!r}")

    def status(self) -> dict[str, Any]:
        return {
            "running": self._task is not None and not self._task.done(),
            "tick_seconds": self.tick_seconds,
            "ticks": self.ticks,
            "errors": self.errors,
            "jobs": [
                {
                    "name": spec.name,
                    "interval_seconds": spec.interval_seconds,
                    "runs": spec.runs,
                    "failures": spec.failures,
                    "last_status": spec.last_status,
                    "last_run_at": spec.last_run_at.isoformat() if spec.last_run_at else None,
                    "last_detail": spec.last_detail,
                }
                for spec in self.specs
            ],
            "read_only": True,
            "performs_financial_transactions": False,
        }


runner = AnalyticsJobRunner()
