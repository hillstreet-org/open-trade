"""Ingestion service: public market data → database, with job bookkeeping.

Every entry point here is a *read* of a public endpoint followed by a local
write. There is no exchange write path, no credential, and no function that can
place an order, transfer, withdraw or subscribe.

Each job:
  1. claims a ``sync_jobs`` row under an idempotency key (so a double fire is a
     no-op, not a duplicate),
  2. does its work,
  3. records rows read/written/skipped and any structured error,
  4. releases the lease.

A failure is recorded, not swallowed: ``sync_errors`` gets a row with a
``retryable`` flag so an operator can tell a transient upstream hiccup from a
defect.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Sequence

from sqlalchemy.orm import Session

from open_trade_market_data import (
    PublicAPIError,
    PublicMarketClient,
    PublicMarketConfig,
    RateLimited,
    SchemaError,
    evaluate_freshness,
    next_candle_open_time,
)

from ..models_analytics import MarketCandle
from . import analytics_repo as repo

logger = logging.getLogger(__name__)

#: Symbols the platform tracks by default. Public data only.
DEFAULT_SYMBOLS: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT")
DEFAULT_INTERVALS: tuple[str, ...] = ("1m", "1h", "1d")

WORKER_ID = f"worker-{uuid.uuid4().hex[:8]}"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _client() -> PublicMarketClient:
    return PublicMarketClient(PublicMarketConfig(timeout_seconds=15.0, max_retries=3))


def _split_symbol(symbol: str) -> tuple[str, str]:
    for quote in ("USDT", "USDC", "FDUSD", "BUSD", "BTC", "ETH", "BNB"):
        if symbol.endswith(quote) and len(symbol) > len(quote):
            return symbol[: -len(quote)], quote
    return symbol, ""


# ---------------------------------------------------------------------------
# Price ingestion
# ---------------------------------------------------------------------------


async def ingest_prices(
    db: Session,
    *,
    symbols: Sequence[str] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Poll public tickers and store one snapshot per symbol.

    Idempotency key defaults to the current minute, so two schedulers firing in
    the same minute produce one job run and one row per symbol.
    """
    symbols = tuple(symbols or DEFAULT_SYMBOLS)
    key = idempotency_key or f"prices:{utcnow().strftime('%Y%m%dT%H%M')}"
    job, reason = repo.claim_job(db, "ingest_prices", key, worker_id=WORKER_ID, lease_seconds=120)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason, "written": 0, "skipped": 0}

    started = time.monotonic()
    written = skipped = 0
    try:
        async with _client() as client:
            tickers = await client.tickers_24h(symbols)
            observed_at = utcnow().replace(second=0, microsecond=0)
            for ticker in tickers:
                base, quote = _split_symbol(ticker["symbol"])
                _, created = repo.upsert_market_snapshot(
                    db,
                    {
                        "symbol": ticker["symbol"],
                        "base_asset": base,
                        "quote_asset": quote,
                        "price": ticker["last_price"],
                        "price_change_24h": ticker["price_change"],
                        "price_change_pct_24h": ticker["price_change_pct"],
                        "high_24h": ticker["high_24h"],
                        "low_24h": ticker["low_24h"],
                        "volume_24h": ticker["volume_24h"],
                        "quote_volume_24h": ticker["quote_volume_24h"],
                        "source": "binance-public-rest",
                        "source_ref": f"/api/v3/ticker/24hr?symbol={ticker['symbol']}",
                        "observed_at": observed_at,
                    },
                )
                written += 1 if created else 0
                skipped += 0 if created else 1
            health = client.health_snapshot()
        repo.finish_job(
            db,
            job,
            status="succeeded",
            rows_read=len(tickers),
            rows_written=written,
            rows_skipped=skipped,
            detail={"symbols": list(symbols), "health": health},
        )
        repo.audit(
            db,
            action="sync",
            endpoint="/api/v3/ticker/24hr",
            rows_affected=written,
            latency_ms=int((time.monotonic() - started) * 1000),
            detail={"symbols": list(symbols)},
        )
        return {"job": job.id, "status": "succeeded", "written": written, "skipped": skipped}
    except (PublicAPIError, RateLimited, SchemaError, TimeoutError) as exc:
        _fail(db, job, "ingest_prices", exc)
        return {"job": job.id, "status": "failed", "error": str(exc), "written": written, "skipped": skipped}


# ---------------------------------------------------------------------------
# Candle ingestion
# ---------------------------------------------------------------------------


async def ingest_candles(
    db: Session,
    *,
    symbols: Sequence[str] | None = None,
    intervals: Sequence[str] | None = None,
    lookback: int = 3,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Fetch the most recent candles per (symbol, interval) and upsert them.

    ``lookback`` re-fetches a few bars on purpose: the newest bar is still
    forming, so re-reading it is how a partial bar becomes a final one. The
    upsert refuses to overwrite a closed bar with an open one.
    """
    symbols = tuple(symbols or DEFAULT_SYMBOLS)
    intervals = tuple(intervals or DEFAULT_INTERVALS)
    key = idempotency_key or f"candles:{utcnow().strftime('%Y%m%dT%H%M')}"
    job, reason = repo.claim_job(db, "ingest_candles", key, worker_id=WORKER_ID, lease_seconds=300)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason, "written": 0, "skipped": 0}

    written = skipped = read = 0
    errors: list[str] = []
    try:
        async with _client() as client:
            for symbol in symbols:
                for interval in intervals:
                    try:
                        rows = await client.klines(symbol, interval, limit=lookback)
                    except (PublicAPIError, RateLimited, SchemaError, TimeoutError) as exc:
                        errors.append(f"{symbol}/{interval}: {exc}")
                        continue
                    read += len(rows)
                    w, s = repo.upsert_candles(db, rows)
                    written += w
                    skipped += s
        status = "succeeded" if not errors else ("failed" if written == 0 else "succeeded")
        repo.finish_job(
            db,
            job,
            status=status,
            rows_read=read,
            rows_written=written,
            rows_skipped=skipped,
            detail={"symbols": list(symbols), "intervals": list(intervals), "errors": errors},
            error="; ".join(errors)[:2000] if errors else None,
        )
        if errors:
            repo.record_sync_error(
                db,
                job=job,
                job_name="ingest_candles",
                error_key=f"partial:{errors[0][:80]}",
                message="; ".join(errors)[:2000],
                category="upstream",
                retryable=True,
            )
        return {"job": job.id, "status": status, "written": written, "skipped": skipped, "errors": errors}
    except Exception as exc:  # noqa: BLE001 - record, never swallow
        _fail(db, job, "ingest_candles", exc)
        return {"job": job.id, "status": "failed", "error": str(exc)}


async def backfill_candles(
    db: Session,
    *,
    symbol: str,
    interval: str,
    total: int = 1000,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Historical backfill with gap reporting.

    A gap is *reported*, never filled with an interpolated value: an invented
    candle would silently corrupt every downstream return calculation.
    """
    key = idempotency_key or f"backfill:{symbol}:{interval}:{total}:{utcnow().strftime('%Y%m%d')}"
    job, reason = repo.claim_job(db, "backfill_candles", key, worker_id=WORKER_ID, lease_seconds=600)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason}

    try:
        async with _client() as client:
            report = await client.backfill_klines(symbol, interval, total=total)
        written, skipped = repo.upsert_candles(db, report["candles"])
        repo.finish_job(
            db,
            job,
            status="succeeded",
            rows_read=report["fetched"],
            rows_written=written,
            rows_skipped=skipped,
            detail={
                "symbol": symbol,
                "interval": interval,
                "pages": report["pages"],
                "duplicates_removed": report["duplicates_removed"],
                "gap_count": report["gap_count"],
                "complete": report["complete"],
            },
        )
        if report["gap_count"]:
            repo.record_sync_error(
                db,
                job=job,
                job_name="backfill_candles",
                error_key=f"gaps:{symbol}:{interval}:{report['gap_count']}",
                message=f"{report['gap_count']} missing candles in {symbol}/{interval}",
                category="data_quality",
                severity="warning",
                retryable=False,
                detail={"gaps": report["gaps"][:20]},
            )
        return {
            "job": job.id,
            "status": "succeeded",
            "written": written,
            "skipped": skipped,
            "gap_count": report["gap_count"],
            "complete": report["complete"],
        }
    except Exception as exc:  # noqa: BLE001
        _fail(db, job, "backfill_candles", exc)
        return {"job": job.id, "status": "failed", "error": str(exc)}


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------


def check_freshness(
    db: Session,
    *,
    symbols: Sequence[str] | None = None,
    intervals: Sequence[str] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Classify each stored series as fresh / stale / unknown.

    Reads only local tables — no upstream call — so it is cheap enough to run
    every few minutes and it still works when the exchange is unreachable (which
    is exactly when you need it).
    """
    symbols = tuple(symbols or DEFAULT_SYMBOLS)
    intervals = tuple(intervals or DEFAULT_INTERVALS)
    key = idempotency_key or f"freshness:{utcnow().strftime('%Y%m%dT%H%M')}"
    job, reason = repo.claim_job(db, "check_freshness", key, worker_id=WORKER_ID, lease_seconds=120)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason}

    reports: list[dict[str, Any]] = []
    stale = 0
    for symbol in symbols:
        for interval in intervals:
            latest = repo.latest_candle(db, symbol, interval)
            report = evaluate_freshness(
                symbol, interval, latest.open_time if latest is not None else None
            )
            reports.append(report.to_dict())
            if report.status.value == "stale":
                stale += 1
                repo.record_sync_error(
                    db,
                    job=job,
                    job_name="check_freshness",
                    error_key=f"stale:{symbol}:{interval}",
                    message=f"{symbol}/{interval} is stale: {report.detail}",
                    category="freshness",
                    severity="warning",
                    retryable=True,
                )

    repo.finish_job(
        db,
        job,
        status="succeeded",
        rows_read=len(reports),
        detail={"stale_count": stale, "reports": reports},
    )
    return {"job": job.id, "status": "succeeded", "stale_count": stale, "reports": reports}


# ---------------------------------------------------------------------------
# Analytics refresh
# ---------------------------------------------------------------------------


def refresh_analytics(db: Session, *, user_ids: Sequence[str], idempotency_key: str | None = None) -> dict[str, Any]:
    """Recompute portfolio snapshots and reconciliation for each tenant."""
    from . import analytics

    key = idempotency_key or f"analytics:{utcnow().strftime('%Y%m%dT%H')}"
    job, reason = repo.claim_job(db, "refresh_analytics", key, worker_id=WORKER_ID, lease_seconds=600)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason}

    written = 0
    errors: list[str] = []
    for user_id in user_ids:
        try:
            analytics.refresh_portfolio_snapshot(db, user_id)
            analytics.reconcile(db, user_id, persist=True)
            written += 2
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{user_id}: {exc}")
            repo.record_sync_error(
                db,
                job=job,
                job_name="refresh_analytics",
                error_key=f"user:{user_id}",
                message=str(exc)[:2000],
                category="analytics",
                retryable=True,
            )
    repo.finish_job(
        db,
        job,
        status="succeeded" if not errors else "failed",
        rows_read=len(user_ids),
        rows_written=written,
        detail={"users": len(user_ids), "errors": errors},
        error="; ".join(errors)[:2000] if errors else None,
    )
    return {"job": job.id, "status": "succeeded" if not errors else "failed", "written": written, "errors": errors}


# ---------------------------------------------------------------------------
# Error detection & summary
# ---------------------------------------------------------------------------


def detect_errors(db: Session, *, idempotency_key: str | None = None) -> dict[str, Any]:
    """Scan recent job history for failure patterns and record findings."""
    key = idempotency_key or f"errors:{utcnow().strftime('%Y%m%dT%H')}"
    job, reason = repo.claim_job(db, "detect_errors", key, worker_id=WORKER_ID, lease_seconds=120)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason}

    recent = repo.recent_jobs(db, limit=100)
    failed = [j for j in recent if j.status in ("failed", "dead")]
    open_errors = repo.open_errors(db, limit=200)
    findings: list[str] = []
    if failed:
        findings.append(f"{len(failed)} failed job runs in the last 100")
    if open_errors:
        findings.append(f"{len(open_errors)} unresolved sync errors")
    for err in open_errors[:10]:
        repo.record_sync_error(
            db,
            job=job,
            job_name="detect_errors",
            error_key=f"open:{err.id}",
            message=f"unresolved: {err.message[:300]}",
            category="error_detection",
            severity="warning",
            retryable=False,
        )
    repo.finish_job(
        db,
        job,
        status="succeeded",
        rows_read=len(recent),
        detail={"failed_jobs": len(failed), "open_errors": len(open_errors), "findings": findings},
    )
    return {"job": job.id, "status": "succeeded", "findings": findings}


def summary_report(db: Session, *, idempotency_key: str | None = None) -> dict[str, Any]:
    """A compact operational summary of the integration's health."""
    key = idempotency_key or f"summary:{utcnow().strftime('%Y%m%dT%H')}"
    job, reason = repo.claim_job(db, "summary_report", key, worker_id=WORKER_ID, lease_seconds=120)
    if reason != "claimed":
        return {"job": job.id if job else None, "status": reason}

    recent = repo.recent_jobs(db, limit=50)
    by_status: dict[str, int] = {}
    for row in recent:
        by_status[row.status] = by_status.get(row.status, 0) + 1
    candles = int(db.query(MarketCandle).count()) if hasattr(db, "query") else 0
    summary = {
        "jobs_last_50": by_status,
        "open_errors": len(repo.open_errors(db, limit=500)),
        "candle_rows": candles,
        "generated_at": utcnow().isoformat(),
    }
    repo.finish_job(db, job, status="succeeded", detail=summary)
    return {"job": job.id, "status": "succeeded", "summary": summary}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fail(db: Session, job, job_name: str, exc: Exception) -> None:
    retryable = isinstance(exc, (PublicAPIError, RateLimited, TimeoutError, SchemaError))
    repo.finish_job(db, job, status="failed", error=str(exc)[:2000])
    repo.record_sync_error(
        db,
        job=job,
        job_name=job_name,
        error_key=f"{type(exc).__name__}:{str(exc)[:80]}",
        message=str(exc)[:2000],
        category="upstream" if retryable else "runtime",
        retryable=retryable,
        detail={"type": type(exc).__name__},
    )
    repo.audit(
        db,
        action="sync",
        outcome="failure",
        detail={"error": str(exc)[:500], "job": job_name},
    )
    logger.warning("%s failed: %s", job_name, exc)


def next_run_hint(interval: str) -> str:
    return next_candle_open_time(interval).isoformat()
