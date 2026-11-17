"""Read-only Binance integration & analytics API.

Every route is ``GET``. There is no ``POST``/``PUT``/``PATCH``/``DELETE`` route in
this module, and no route accepts an order, transfer, withdrawal or subscription
payload. The safety property is structural: the module has no credential and no
write path to an exchange, so it cannot move funds even if a caller asked.

Routes
------
``/market-data/*``      public prices, candles, coverage, freshness, health
``/binance/*``          connection status, data categories, sync history, errors
``/analytics/*``        portfolio, earnings, bots, margin, reconciliation, agents
``/audit/*``            integration audit trail
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from open_trade_market_data import (
    PUBLIC_REST_BASE,
    PUBLIC_WS_BASE,
    PublicMarketClient,
    PublicMarketConfig,
    evaluate_freshness,
)

from ..db import get_db
from ..models_analytics import MarketCandle
from ..security import require_permission
from ..services import analytics, analytics_agents, analytics_repo as repo, ingestion

logger = logging.getLogger(__name__)

router = APIRouter(tags=["binance-readonly"])

READ_ONLY_FLAGS = {"read_only": True, "can_trade": False, "can_withdraw": False}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Market data
# ---------------------------------------------------------------------------


@router.get("/market-data/health")
async def market_data_health(user=Depends(require_permission("market:read"))) -> dict[str, Any]:
    """Live health of the public connector (one cheap upstream ping)."""
    async with PublicMarketClient(PublicMarketConfig(timeout_seconds=8.0, max_retries=1)) as client:
        reachable = await client.ping()
        snapshot = client.health_snapshot()
    return {
        **snapshot,
        "reachable": reachable,
        "rest_base": PUBLIC_REST_BASE,
        "ws_base": PUBLIC_WS_BASE,
        "credentials_required": False,
        **READ_ONLY_FLAGS,
    }


@router.get("/market-data/prices")
async def market_data_prices(
    symbols: str = Query(default="BTCUSDT,ETHUSDT", description="Comma-separated symbols"),
    user=Depends(require_permission("market:read")),
) -> dict[str, Any]:
    """Public ticker prices, straight from the read-only endpoint."""
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()][:20]
    async with PublicMarketClient(PublicMarketConfig(timeout_seconds=10.0, max_retries=2)) as client:
        rows = await client.tickers_24h(wanted)
    return {
        "symbols": wanted,
        "prices": [
            {
                "symbol": r["symbol"],
                "price": str(r["last_price"]),
                "change_pct_24h": str(r["price_change_pct"]),
                "high_24h": str(r["high_24h"]),
                "low_24h": str(r["low_24h"]),
                "volume_24h": str(r["volume_24h"]),
            }
            for r in rows
        ],
        "source": "binance-public-rest",
        "endpoint": "/api/v3/ticker/24hr",
        **READ_ONLY_FLAGS,
    }


@router.get("/market-data/candles")
def market_data_candles(
    symbol: str = Query(default="BTCUSDT"),
    interval: str = Query(default="1h"),
    limit: int = Query(default=200, ge=1, le=1000),
    user=Depends(require_permission("market:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Stored candles for a series, newest last."""
    rows = list(
        db.query(MarketCandle)
        .filter(MarketCandle.symbol == symbol.upper(), MarketCandle.interval == interval)
        .order_by(MarketCandle.open_time.desc())
        .limit(limit)
    )
    rows.reverse()
    return {
        "symbol": symbol.upper(),
        "interval": interval,
        "count": len(rows),
        "candles": [
            {
                "open_time": r.open_time.isoformat(),
                "open": str(r.open),
                "high": str(r.high),
                "low": str(r.low),
                "close": str(r.close),
                "volume": str(r.volume),
                "is_closed": r.is_closed,
                "source": r.source,
            }
            for r in rows
        ],
        "metrics_incomplete": len(rows) == 0,
        "incomplete_reason": "" if rows else "no candles stored for this series",
        **READ_ONLY_FLAGS,
    }


@router.get("/market-data/coverage")
def market_data_coverage(
    user=Depends(require_permission("market:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Which series exist, how deep they are, and whether they are fresh."""
    series: list[dict[str, Any]] = []
    pairs = db.query(MarketCandle.symbol, MarketCandle.interval).distinct().all()
    for symbol, interval in pairs:
        latest = repo.latest_candle(db, symbol, interval)
        count = repo.candle_count(db, symbol, interval)
        report = evaluate_freshness(symbol, interval, latest.open_time if latest else None)
        series.append(
            {
                "symbol": symbol,
                "interval": interval,
                "candle_count": count,
                "first_open_time": None,
                "last_open_time": latest.open_time.isoformat() if latest else None,
                "freshness": report.to_dict(),
            }
        )
    return {
        "series": series,
        "series_count": len(series),
        "source": "binance-public-rest",
        **READ_ONLY_FLAGS,
    }


@router.get("/market-data/freshness")
def market_data_freshness(
    symbols: str = Query(default="BTCUSDT,ETHUSDT"),
    intervals: str = Query(default="1h"),
    user=Depends(require_permission("market:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Freshness per (symbol, interval) from stored data — no upstream call."""
    out = []
    for symbol in [s.strip().upper() for s in symbols.split(",") if s.strip()]:
        for interval in [i.strip() for i in intervals.split(",") if i.strip()]:
            latest = repo.latest_candle(db, symbol, interval)
            out.append(evaluate_freshness(symbol, interval, latest.open_time if latest else None).to_dict())
    return {"reports": out, "stale_count": sum(1 for r in out if r["status"] == "stale"), **READ_ONLY_FLAGS}


# ---------------------------------------------------------------------------
# Binance monitoring
# ---------------------------------------------------------------------------


@router.get("/binance/status")
def binance_status(
    user=Depends(require_permission("integrations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Connection status, available data categories, last sync, source, freshness."""
    jobs = repo.recent_jobs(db, limit=20)
    last_by_job: dict[str, dict[str, Any]] = {}
    for job in jobs:
        if job.job_name in last_by_job:
            continue
        last_by_job[job.job_name] = {
            "job_id": job.id,
            "status": job.status,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "finished_at": job.finished_at.isoformat() if job.finished_at else None,
            "rows_written": job.rows_written,
            "last_error": job.last_error,
        }

    candle_rows = int(db.query(MarketCandle).count())
    categories = [
        {
            "category": "spot_prices",
            "available": candle_rows > 0 or bool(last_by_job.get("ingest_prices")),
            "source": "binance-public-rest",
            "endpoint": "/api/v3/ticker/24hr",
            "requires_credentials": False,
        },
        {
            "category": "candles",
            "available": candle_rows > 0,
            "source": "binance-public-rest",
            "endpoint": "/api/v3/klines",
            "requires_credentials": False,
        },
        {
            "category": "exchange_info",
            "available": True,
            "source": "binance-public-rest",
            "endpoint": "/api/v3/exchangeInfo",
            "requires_credentials": False,
        },
        {
            "category": "market_stream",
            "available": True,
            "source": "binance-public-ws",
            "endpoint": PUBLIC_WS_BASE,
            "requires_credentials": False,
        },
        {
            "category": "account_balances",
            "available": False,
            "source": "operator_statement",
            "endpoint": None,
            "requires_credentials": True,
            "note": "No exchange credential is held. Balances come from mirrored statements.",
        },
        {
            "category": "earn_rewards",
            "available": False,
            "source": "operator_statement",
            "endpoint": None,
            "requires_credentials": True,
            "note": "Mirrored statements only; no authenticated Earn endpoint is called.",
        },
    ]

    return {
        "connected": bool(last_by_job.get("ingest_prices", {}).get("status") == "succeeded"),
        "credential_configured": False,
        "credential_required": False,
        "rest_base": PUBLIC_REST_BASE,
        "ws_base": PUBLIC_WS_BASE,
        "categories": categories,
        "last_sync_by_job": last_by_job,
        "open_errors": len(repo.open_errors(db, limit=500)),
        "candle_rows": candle_rows,
        "source": "binance-public-rest",
        **READ_ONLY_FLAGS,
    }


@router.get("/binance/sync-jobs")
def binance_sync_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    job_name: str | None = Query(default=None),
    user=Depends(require_permission("integrations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    jobs = repo.recent_jobs(db, limit=limit, job_name=job_name)
    return {
        "jobs": [
            {
                "id": j.id,
                "job_name": j.job_name,
                "status": j.status,
                "attempt": j.attempt,
                "started_at": j.started_at.isoformat() if j.started_at else None,
                "finished_at": j.finished_at.isoformat() if j.finished_at else None,
                "duration_ms": j.duration_ms,
                "rows_read": j.rows_read,
                "rows_written": j.rows_written,
                "rows_skipped": j.rows_skipped,
                "last_error": j.last_error,
            }
            for j in jobs
        ],
        "count": len(jobs),
        **READ_ONLY_FLAGS,
    }


@router.get("/binance/errors")
def binance_errors(
    limit: int = Query(default=100, ge=1, le=500),
    user=Depends(require_permission("integrations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    errors = repo.open_errors(db, limit=limit)
    return {
        "errors": [
            {
                "id": e.id,
                "job_name": e.job_name,
                "category": e.category,
                "severity": e.severity,
                "message": e.message,
                "retryable": e.retryable,
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in errors
        ],
        "count": len(errors),
        **READ_ONLY_FLAGS,
    }


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------


@router.get("/analytics/overview")
def analytics_overview(
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.analytics_overview(db, user.id)


@router.get("/analytics/portfolio")
def analytics_portfolio(
    days: int = Query(default=90, ge=1, le=1095),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    end = utcnow()
    return analytics.portfolio_report(db, user.id, start=end - timedelta(days=days), end=end)


@router.get("/analytics/portfolio/history")
def analytics_portfolio_history(
    days: int = Query(default=90, ge=1, le=1095),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.portfolio_history(db, user.id, days=days)


@router.get("/analytics/earnings")
def analytics_earnings(
    days: int = Query(default=365, ge=1, le=3650),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    end = utcnow()
    return analytics.earnings_report(db, user.id, start=end - timedelta(days=days), end=end)


@router.get("/analytics/bots")
def analytics_bots(
    days: int = Query(default=90, ge=1, le=1095),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.bot_report(db, user.id, days=days)


@router.get("/analytics/margin")
def analytics_margin(
    days: int = Query(default=90, ge=1, le=1095),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.margin_report(db, user.id, days=days)


@router.get("/analytics/reconciliation")
def analytics_reconciliation(
    days: int = Query(default=30, ge=1, le=365),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    end = utcnow()
    return analytics.reconcile(db, user.id, start=end - timedelta(days=days), end=end, persist=False)


@router.get("/analytics/reconciliation/history")
def analytics_reconciliation_history(
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = repo.reconciliations(db, user.id, limit=limit)
    return {
        "results": [
            {
                "id": r.id,
                "period_start": r.period_start.isoformat(),
                "period_end": r.period_end.isoformat(),
                "status": r.status,
                "net_change": str(r.net_change) if r.net_change is not None else None,
                "residual": str(r.residual) if r.residual is not None else None,
                "metrics_incomplete": r.metrics_incomplete,
                "incomplete_reason": r.incomplete_reason,
                "findings": r.findings,
            }
            for r in rows
        ],
        "count": len(rows),
        **READ_ONLY_FLAGS,
    }


@router.get("/analytics/agents")
def analytics_agents_list(user=Depends(require_permission("analytics:read"))) -> dict[str, Any]:
    return {
        "agents": [
            {
                "name": name,
                "description": cls.description,
                "actions": sorted(analytics_agents.ALLOWED_ACTIONS),
                "transactional": False,
            }
            for name, cls in analytics_agents.AGENTS.items()
        ],
        "count": len(analytics_agents.AGENTS),
        "note": "Agents analyze, classify, notify and recommend. They cannot transact.",
        **READ_ONLY_FLAGS,
    }


@router.get("/analytics/agents/{agent_name}")
def analytics_agent_run(
    agent_name: str,
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if agent_name not in analytics_agents.AGENTS:
        raise HTTPException(status_code=404, detail=f"unknown agent '{agent_name}'")
    return analytics_agents.run_agent(agent_name, db, user.id).to_dict()


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


@router.get("/audit/integration")
def audit_integration(
    limit: int = Query(default=200, ge=1, le=500),
    user=Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    logs = repo.audit_logs(db, user_id=user.id, limit=limit)
    return {
        "entries": [
            {
                "id": log.id,
                "provider": log.provider,
                "integration": log.integration,
                "requested_action": log.requested_action,
                "endpoint": log.endpoint,
                "outcome": log.outcome,
                "credentials_used": log.credentials_used,
                "rows_affected": log.rows_affected,
                "latency_ms": log.latency_ms,
                "created_at": log.created_at.isoformat(),
            }
            for log in logs
        ],
        "count": len(logs),
        "credentials_used_any": any(log.credentials_used for log in logs),
        **READ_ONLY_FLAGS,
    }


@router.get("/audit/capabilities")
def audit_capabilities(user=Depends(require_permission("audit:read"))) -> dict[str, Any]:
    """An explicit statement of what this integration can and cannot do."""
    return {
        "can_read_public_market_data": True,
        "can_read_account_data": False,
        "can_place_orders": False,
        "can_transfer": False,
        "can_withdraw": False,
        "can_subscribe_products": False,
        "can_use_leverage": False,
        "holds_exchange_credentials": False,
        "paper_trading_only": True,
        "write_routes": 0,
        **READ_ONLY_FLAGS,
    }
