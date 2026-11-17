"""Persistence for the read-only Binance integration.

Every write here is an **upsert on a natural key**, so a retried job, an
overlapping backfill page or a double-fired schedule cannot create a duplicate
financial record. Every read is tenant-scoped: a query either filters on
``user_id`` or is explicitly a public-market query.

There is no function in this module that can place an order, transfer, withdraw
or subscribe. The only verbs are ``upsert``, ``select`` and ``count``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, select
from sqlalchemy.orm import Session

from ..models_analytics import (
    BotPerformanceHistory,
    EarnRewardHistory,
    ExternalAccountSnapshot,
    ExternalTransactionHistory,
    FeeHistory,
    IntegrationAuditLog,
    MarginLiabilitySnapshot,
    MarketCandle,
    MarketDataSnapshot,
    PerformanceSnapshot,
    ReconciliationResult,
    SyncError,
    SyncJob,
)

logger = logging.getLogger(__name__)

ZERO = Decimal("0")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Market data
# ---------------------------------------------------------------------------


def upsert_market_snapshot(db: Session, row: dict[str, Any]) -> tuple[MarketDataSnapshot, bool]:
    """Insert or update one ticker observation. Returns ``(row, created)``."""
    existing = db.scalar(
        select(MarketDataSnapshot).where(
            MarketDataSnapshot.symbol == row["symbol"],
            MarketDataSnapshot.source == row["source"],
            MarketDataSnapshot.observed_at == row["observed_at"],
        )
    )
    if existing is not None:
        for key in (
            "price",
            "price_change_24h",
            "price_change_pct_24h",
            "high_24h",
            "low_24h",
            "volume_24h",
            "quote_volume_24h",
            "source_ref",
        ):
            if key in row and row[key] is not None:
                setattr(existing, key, row[key])
        return existing, False

    obj = MarketDataSnapshot(
        symbol=row["symbol"],
        base_asset=row.get("base_asset", ""),
        quote_asset=row.get("quote_asset", ""),
        price=row["price"],
        price_change_24h=row.get("price_change_24h"),
        price_change_pct_24h=row.get("price_change_pct_24h"),
        high_24h=row.get("high_24h"),
        low_24h=row.get("low_24h"),
        volume_24h=row.get("volume_24h"),
        quote_volume_24h=row.get("quote_volume_24h"),
        source=row["source"],
        source_ref=row.get("source_ref", ""),
        observed_at=row["observed_at"],
        data_origin="public_market",
        read_only=True,
    )
    db.add(obj)
    return obj, True


def upsert_candles(db: Session, rows: Iterable[dict[str, Any]]) -> tuple[int, int]:
    """Upsert a batch of candles. Returns ``(written, skipped)``.

    Deduplication happens twice on purpose: in memory by
    ``(symbol, interval, open_time)`` before touching the database, and again by
    the unique constraint. The first keeps the statement count down; the second
    is the guarantee.
    """
    written = 0
    skipped = 0
    seen: set[tuple[str, str, datetime]] = set()
    for row in rows:
        key = (row["symbol"], row["interval"], row["open_time"])
        if key in seen:
            skipped += 1
            continue
        seen.add(key)

        existing = db.scalar(
            select(MarketCandle).where(
                MarketCandle.symbol == row["symbol"],
                MarketCandle.interval == row["interval"],
                MarketCandle.open_time == row["open_time"],
                MarketCandle.source == row.get("source", "binance-public-rest"),
            )
        )
        if existing is not None:
            # A closed candle is authoritative; never let a later partial poll
            # overwrite a final bar with an in-progress one.
            if existing.is_closed and not row.get("is_closed", True):
                skipped += 1
                continue
            existing.open = row["open"]
            existing.high = row["high"]
            existing.low = row["low"]
            existing.close = row["close"]
            existing.volume = row["volume"]
            existing.quote_volume = row["quote_volume"]
            existing.trades = row["trades"]
            existing.is_closed = row.get("is_closed", True)
            existing.close_time = row["close_time"]
            written += 1
            continue

        db.add(
            MarketCandle(
                symbol=row["symbol"],
                interval=row["interval"],
                open_time=row["open_time"],
                close_time=row["close_time"],
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                quote_volume=row["quote_volume"],
                trades=row["trades"],
                is_closed=row.get("is_closed", True),
                source=row.get("source", "binance-public-rest"),
                source_ref=row.get("source_ref", ""),
                observed_at=row.get("observed_at") or row["open_time"],
                data_origin="public_market",
                read_only=True,
            )
        )
        written += 1
    return written, skipped


def latest_candle(db: Session, symbol: str, interval: str) -> MarketCandle | None:
    return db.scalar(
        select(MarketCandle)
        .where(MarketCandle.symbol == symbol, MarketCandle.interval == interval)
        .order_by(MarketCandle.open_time.desc())
        .limit(1)
    )


def candles_between(
    db: Session,
    symbol: str,
    interval: str,
    start: datetime,
    end: datetime,
    *,
    limit: int = 5000,
) -> list[MarketCandle]:
    return list(
        db.scalars(
            select(MarketCandle)
            .where(
                MarketCandle.symbol == symbol,
                MarketCandle.interval == interval,
                MarketCandle.open_time >= start,
                MarketCandle.open_time <= end,
            )
            .order_by(MarketCandle.open_time)
            .limit(limit)
        )
    )


def candle_count(db: Session, symbol: str, interval: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(MarketCandle)
            .where(MarketCandle.symbol == symbol, MarketCandle.interval == interval)
        )
        or 0
    )


def latest_price(db: Session, symbol: str) -> Decimal | None:
    row = db.scalar(
        select(MarketDataSnapshot)
        .where(MarketDataSnapshot.symbol == symbol)
        .order_by(MarketDataSnapshot.observed_at.desc())
        .limit(1)
    )
    return row.price if row is not None else None


def latest_prices(db: Session, symbols: Sequence[str]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for symbol in symbols:
        price = latest_price(db, symbol)
        if price is not None:
            out[symbol] = price
    return out


# ---------------------------------------------------------------------------
# External observations
# ---------------------------------------------------------------------------


def upsert_external_snapshot(db: Session, row: dict[str, Any]) -> tuple[ExternalAccountSnapshot, bool]:
    existing = db.scalar(
        select(ExternalAccountSnapshot).where(
            ExternalAccountSnapshot.user_id == row["user_id"],
            ExternalAccountSnapshot.provider == row.get("provider", "binance"),
            ExternalAccountSnapshot.account_ref == row.get("account_ref", "default"),
            ExternalAccountSnapshot.asset == row["asset"],
            ExternalAccountSnapshot.observed_at == row["observed_at"],
        )
    )
    if existing is not None:
        existing.quantity = row["quantity"]
        existing.free_quantity = row.get("free_quantity")
        existing.locked_quantity = row.get("locked_quantity")
        existing.price_usdt = row.get("price_usdt")
        existing.value_usdt = row.get("value_usdt")
        return existing, False

    obj = ExternalAccountSnapshot(
        user_id=row["user_id"],
        provider=row.get("provider", "binance"),
        account_ref=row.get("account_ref", "default"),
        asset=row["asset"],
        quantity=row["quantity"],
        free_quantity=row.get("free_quantity"),
        locked_quantity=row.get("locked_quantity"),
        price_usdt=row.get("price_usdt"),
        value_usdt=row.get("value_usdt"),
        observed_at=row["observed_at"],
        source=row.get("source", "operator_statement"),
        source_ref=row.get("source_ref", ""),
        origin_label=row.get("origin_label", "mirrored_statement"),
        data_origin="actual",
        read_only=True,
    )
    db.add(obj)
    return obj, True


def upsert_external_transaction(db: Session, row: dict[str, Any]) -> tuple[ExternalTransactionHistory, bool]:
    existing = db.scalar(
        select(ExternalTransactionHistory).where(
            ExternalTransactionHistory.provider == row.get("provider", "binance"),
            ExternalTransactionHistory.external_id == row["external_id"],
        )
    )
    if existing is not None:
        return existing, False
    obj = ExternalTransactionHistory(
        user_id=row["user_id"],
        provider=row.get("provider", "binance"),
        external_id=row["external_id"],
        account_ref=row.get("account_ref", "default"),
        txn_type=row["txn_type"],
        asset=row["asset"],
        quantity=row["quantity"],
        price=row.get("price"),
        value_usdt=row.get("value_usdt"),
        fee=row.get("fee", ZERO),
        fee_asset=row.get("fee_asset"),
        counterpart_asset=row.get("counterpart_asset"),
        occurred_at=row["occurred_at"],
        source=row.get("source", "operator_statement"),
        source_ref=row.get("source_ref", ""),
        raw=row.get("raw", {}),
        data_origin=row.get("data_origin", "actual"),
        read_only=True,
    )
    db.add(obj)
    return obj, True


def upsert_earn_reward(db: Session, row: dict[str, Any]) -> tuple[EarnRewardHistory, bool]:
    existing = db.scalar(
        select(EarnRewardHistory).where(
            EarnRewardHistory.user_id == row["user_id"],
            EarnRewardHistory.product == row.get("product", "flexible"),
            EarnRewardHistory.asset == row["asset"],
            EarnRewardHistory.external_id == row["external_id"],
        )
    )
    if existing is not None:
        return existing, False
    obj = EarnRewardHistory(
        user_id=row["user_id"],
        provider=row.get("provider", "binance"),
        external_id=row["external_id"],
        product=row.get("product", "flexible"),
        product_type=row.get("product_type", "earn"),
        asset=row["asset"],
        amount=row["amount"],
        apr_pct=row.get("apr_pct"),
        value_usdt=row.get("value_usdt"),
        rewarded_at=row["rewarded_at"],
        period_start=row.get("period_start"),
        period_end=row.get("period_end"),
        maturity_at=row.get("maturity_at"),
        source=row.get("source", "operator_statement"),
        source_ref=row.get("source_ref", ""),
        data_origin=row.get("data_origin", "actual"),
        read_only=True,
    )
    db.add(obj)
    return obj, True


def upsert_fee(db: Session, row: dict[str, Any]) -> tuple[FeeHistory, bool]:
    existing = db.scalar(
        select(FeeHistory).where(
            FeeHistory.provider == row.get("provider", "binance"),
            FeeHistory.external_id == row["external_id"],
        )
    )
    if existing is not None:
        return existing, False
    obj = FeeHistory(
        user_id=row["user_id"],
        provider=row.get("provider", "binance"),
        external_id=row["external_id"],
        category=row.get("category", "trading"),
        symbol=row.get("symbol"),
        asset=row["asset"],
        amount=row["amount"],
        value_usdt=row.get("value_usdt"),
        occurred_at=row["occurred_at"],
        source=row.get("source", "operator_statement"),
        source_ref=row.get("source_ref", ""),
        data_origin=row.get("data_origin", "actual"),
        read_only=True,
    )
    db.add(obj)
    return obj, True


def upsert_margin_liability(db: Session, row: dict[str, Any]) -> tuple[MarginLiabilitySnapshot, bool]:
    existing = db.scalar(
        select(MarginLiabilitySnapshot).where(
            MarginLiabilitySnapshot.user_id == row["user_id"],
            MarginLiabilitySnapshot.account_ref == row.get("account_ref", "default"),
            MarginLiabilitySnapshot.asset == row["asset"],
            MarginLiabilitySnapshot.observed_at == row["observed_at"],
        )
    )
    if existing is not None:
        existing.borrowed_quantity = row["borrowed_quantity"]
        existing.interest_accrued = row.get("interest_accrued", ZERO)
        existing.liability_value_usdt = row.get("liability_value_usdt")
        existing.collateral_value_usdt = row.get("collateral_value_usdt")
        existing.margin_level = row.get("margin_level")
        return existing, False
    obj = MarginLiabilitySnapshot(
        user_id=row["user_id"],
        provider=row.get("provider", "binance"),
        account_ref=row.get("account_ref", "default"),
        asset=row["asset"],
        borrowed_quantity=row["borrowed_quantity"],
        interest_accrued=row.get("interest_accrued", ZERO),
        liability_value_usdt=row.get("liability_value_usdt"),
        collateral_value_usdt=row.get("collateral_value_usdt"),
        margin_level=row.get("margin_level"),
        observed_at=row["observed_at"],
        source=row.get("source", "operator_statement"),
        source_ref=row.get("source_ref", ""),
        data_origin=row.get("data_origin", "actual"),
        read_only=True,
    )
    db.add(obj)
    return obj, True


# ---------------------------------------------------------------------------
# Tenant-scoped reads
# ---------------------------------------------------------------------------


def _owned(model, user_id: str) -> Select:
    return select(model).where(model.user_id == user_id)


def external_snapshots(
    db: Session, user_id: str, *, since: datetime | None = None, limit: int = 2000
) -> list[ExternalAccountSnapshot]:
    stmt = _owned(ExternalAccountSnapshot, user_id)
    if since is not None:
        stmt = stmt.where(ExternalAccountSnapshot.observed_at >= since)
    return list(db.scalars(stmt.order_by(ExternalAccountSnapshot.observed_at).limit(limit)))


def external_transactions(
    db: Session,
    user_id: str,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 5000,
) -> list[ExternalTransactionHistory]:
    stmt = _owned(ExternalTransactionHistory, user_id)
    if since is not None:
        stmt = stmt.where(ExternalTransactionHistory.occurred_at >= since)
    if until is not None:
        stmt = stmt.where(ExternalTransactionHistory.occurred_at <= until)
    return list(db.scalars(stmt.order_by(ExternalTransactionHistory.occurred_at).limit(limit)))


def earn_rewards(
    db: Session,
    user_id: str,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 5000,
) -> list[EarnRewardHistory]:
    stmt = _owned(EarnRewardHistory, user_id)
    if since is not None:
        stmt = stmt.where(EarnRewardHistory.rewarded_at >= since)
    if until is not None:
        stmt = stmt.where(EarnRewardHistory.rewarded_at <= until)
    return list(db.scalars(stmt.order_by(EarnRewardHistory.rewarded_at).limit(limit)))


def fees(
    db: Session,
    user_id: str,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 5000,
) -> list[FeeHistory]:
    stmt = _owned(FeeHistory, user_id)
    if since is not None:
        stmt = stmt.where(FeeHistory.occurred_at >= since)
    if until is not None:
        stmt = stmt.where(FeeHistory.occurred_at <= until)
    return list(db.scalars(stmt.order_by(FeeHistory.occurred_at).limit(limit)))


def margin_liabilities(
    db: Session, user_id: str, *, since: datetime | None = None, limit: int = 2000
) -> list[MarginLiabilitySnapshot]:
    stmt = _owned(MarginLiabilitySnapshot, user_id)
    if since is not None:
        stmt = stmt.where(MarginLiabilitySnapshot.observed_at >= since)
    return list(db.scalars(stmt.order_by(MarginLiabilitySnapshot.observed_at).limit(limit)))


def bot_performance(
    db: Session, user_id: str, *, since: datetime | None = None, limit: int = 2000
) -> list[BotPerformanceHistory]:
    stmt = _owned(BotPerformanceHistory, user_id)
    if since is not None:
        stmt = stmt.where(BotPerformanceHistory.period_start >= since)
    return list(db.scalars(stmt.order_by(BotPerformanceHistory.period_start).limit(limit)))


def upsert_bot_performance(db: Session, row: dict[str, Any]) -> tuple[BotPerformanceHistory, bool]:
    existing = db.scalar(
        select(BotPerformanceHistory).where(
            BotPerformanceHistory.user_id == row["user_id"],
            BotPerformanceHistory.bot_ref == row["bot_ref"],
            BotPerformanceHistory.period_start == row["period_start"],
        )
    )
    if existing is not None:
        for key in (
            "ending_equity",
            "net_pnl",
            "gross_pnl",
            "fees",
            "allocation",
            "max_drawdown",
            "max_drawdown_pct",
            "trades",
            "runtime_seconds",
            "metrics_incomplete",
            "incomplete_reason",
        ):
            if key in row:
                setattr(existing, key, row[key])
        existing.computed_at = utcnow()
        return existing, False
    obj = BotPerformanceHistory(
        user_id=row["user_id"],
        account_id=row.get("account_id"),
        bot_ref=row["bot_ref"],
        bot_name=row.get("bot_name", ""),
        strategy_id=row.get("strategy_id"),
        period_start=row["period_start"],
        period_end=row["period_end"],
        starting_equity=row.get("starting_equity", ZERO),
        ending_equity=row.get("ending_equity", ZERO),
        net_pnl=row.get("net_pnl", ZERO),
        gross_pnl=row.get("gross_pnl", ZERO),
        fees=row.get("fees", ZERO),
        allocation=row.get("allocation", ZERO),
        max_drawdown=row.get("max_drawdown"),
        max_drawdown_pct=row.get("max_drawdown_pct"),
        trades=row.get("trades", 0),
        runtime_seconds=row.get("runtime_seconds", 0),
        currency=row.get("currency", "USDT"),
        metrics_incomplete=row.get("metrics_incomplete", False),
        incomplete_reason=row.get("incomplete_reason", ""),
        data_origin=row.get("data_origin", "simulated"),
        read_only=True,
    )
    db.add(obj)
    return obj, True


def upsert_performance_snapshot(db: Session, row: dict[str, Any]) -> tuple[PerformanceSnapshot, bool]:
    existing = db.scalar(
        select(PerformanceSnapshot).where(
            PerformanceSnapshot.user_id == row["user_id"],
            PerformanceSnapshot.scope == row.get("scope", "portfolio"),
            PerformanceSnapshot.scope_ref == row.get("scope_ref", "default"),
            PerformanceSnapshot.as_of == row["as_of"],
        )
    )
    fields = (
        "total_value",
        "cash",
        "positions_value",
        "realized_pnl",
        "unrealized_pnl",
        "net_change",
        "fees_paid",
        "interest_earned",
        "rewards_earned",
        "borrowing_cost",
        "net_deposits",
        "fx_rate",
        "metrics_incomplete",
        "incomplete_reason",
    )
    if existing is not None:
        for key in fields:
            if key in row:
                setattr(existing, key, row[key])
        existing.computed_at = utcnow()
        return existing, False
    obj = PerformanceSnapshot(
        user_id=row["user_id"],
        scope=row.get("scope", "portfolio"),
        scope_ref=row.get("scope_ref", "default"),
        as_of=row["as_of"],
        currency=row.get("currency", "USDT"),
        data_origin=row.get("data_origin", "simulated"),
        read_only=True,
        **{k: row.get(k) for k in fields if k in row},
    )
    db.add(obj)
    return obj, True


def performance_snapshots(
    db: Session, user_id: str, *, scope: str = "portfolio", limit: int = 2000
) -> list[PerformanceSnapshot]:
    return list(
        db.scalars(
            select(PerformanceSnapshot)
            .where(PerformanceSnapshot.user_id == user_id, PerformanceSnapshot.scope == scope)
            .order_by(PerformanceSnapshot.as_of)
            .limit(limit)
        )
    )


def upsert_reconciliation(db: Session, row: dict[str, Any]) -> tuple[ReconciliationResult, bool]:
    existing = db.scalar(
        select(ReconciliationResult).where(
            ReconciliationResult.user_id == row["user_id"],
            ReconciliationResult.scope == row.get("scope", "portfolio"),
            ReconciliationResult.scope_ref == row.get("scope_ref", "default"),
            ReconciliationResult.period_start == row["period_start"],
            ReconciliationResult.period_end == row["period_end"],
        )
    )
    fields = (
        "opening_value",
        "closing_value",
        "net_change",
        "realized_gain",
        "unrealized_change",
        "interest",
        "rewards",
        "trading_fees",
        "borrowing_cost",
        "deposits",
        "withdrawals",
        "transfers",
        "residual",
        "tolerance",
        "status",
        "metrics_incomplete",
        "incomplete_reason",
        "findings",
    )
    if existing is not None:
        for key in fields:
            if key in row:
                setattr(existing, key, row[key])
        existing.computed_at = utcnow()
        return existing, False
    obj = ReconciliationResult(
        user_id=row["user_id"],
        scope=row.get("scope", "portfolio"),
        scope_ref=row.get("scope_ref", "default"),
        currency=row.get("currency", "USDT"),
        period_start=row["period_start"],
        period_end=row["period_end"],
        data_origin=row.get("data_origin", "simulated"),
        read_only=True,
        **{k: row.get(k) for k in fields if k in row},
    )
    db.add(obj)
    return obj, True


def reconciliations(db: Session, user_id: str, *, limit: int = 200) -> list[ReconciliationResult]:
    return list(
        db.scalars(
            select(ReconciliationResult)
            .where(ReconciliationResult.user_id == user_id)
            .order_by(ReconciliationResult.period_end.desc())
            .limit(limit)
        )
    )


# ---------------------------------------------------------------------------
# Sync jobs & errors
# ---------------------------------------------------------------------------


def claim_job(
    db: Session,
    job_name: str,
    idempotency_key: str,
    *,
    worker_id: str,
    lease_seconds: int = 300,
    max_attempts: int = 3,
) -> tuple[SyncJob | None, str]:
    """Claim a job run, or explain why it was not claimed.

    Returns ``(job, reason)`` where ``reason`` is one of ``claimed``,
    ``already_succeeded``, ``locked``, ``dead``. The lease is what makes this
    safe across processes: a second worker cannot take a job whose
    ``locked_until`` is still in the future.
    """
    now = utcnow()
    existing = db.scalar(
        select(SyncJob).where(SyncJob.job_name == job_name, SyncJob.idempotency_key == idempotency_key)
    )

    if existing is None:
        job = SyncJob(
            job_name=job_name,
            idempotency_key=idempotency_key,
            status="running",
            attempt=1,
            max_attempts=max_attempts,
            locked_by=worker_id,
            locked_until=now + timedelta(seconds=lease_seconds),
            started_at=now,
            detail={},
        )
        db.add(job)
        db.flush()
        return job, "claimed"

    if existing.status == "succeeded":
        return existing, "already_succeeded"

    if existing.status == "running" and existing.locked_until is not None:
        locked_until = existing.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            return existing, "locked"

    if existing.attempt >= existing.max_attempts and existing.status in ("failed", "dead"):
        existing.status = "dead"
        return existing, "dead"

    existing.status = "running"
    existing.attempt += 1
    existing.locked_by = worker_id
    existing.locked_until = now + timedelta(seconds=lease_seconds)
    existing.started_at = now
    existing.finished_at = None
    existing.last_error = None
    return existing, "claimed"


def finish_job(
    db: Session,
    job: SyncJob,
    *,
    status: str,
    rows_read: int = 0,
    rows_written: int = 0,
    rows_skipped: int = 0,
    detail: dict[str, Any] | None = None,
    error: str | None = None,
) -> SyncJob:
    now = utcnow()
    job.status = status
    job.finished_at = now
    job.rows_read = rows_read
    job.rows_written = rows_written
    job.rows_skipped = rows_skipped
    job.detail = detail or {}
    job.last_error = error
    job.locked_by = None
    job.locked_until = None
    if job.started_at is not None:
        started = job.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        job.duration_ms = int((now - started).total_seconds() * 1000)
    return job


def record_sync_error(
    db: Session,
    *,
    job: SyncJob | None,
    job_name: str,
    error_key: str,
    message: str,
    category: str = "runtime",
    severity: str = "error",
    retryable: bool = True,
    detail: dict[str, Any] | None = None,
) -> SyncError:
    """Record an error once per ``(job, error_key)``.

    Re-running a failing job must not fill the table with the same error: the
    unique constraint plus this lookup means the first occurrence is kept and
    later ones are ignored.
    """
    existing = db.scalar(
        select(SyncError).where(
            SyncError.job_id == (job.id if job is not None else None),
            SyncError.error_key == error_key,
        )
    )
    if existing is not None:
        return existing
    obj = SyncError(
        job_id=job.id if job is not None else None,
        job_name=job_name,
        error_key=error_key,
        category=category,
        severity=severity,
        message=message[:4000],
        detail=detail or {},
        retryable=retryable,
    )
    db.add(obj)
    # Flush immediately: without it a second call in the same transaction does
    # not see the pending row, the duplicate check misses, and the unique
    # constraint raises instead of the duplicate being absorbed.
    db.flush()
    return obj


def recent_jobs(db: Session, *, limit: int = 50, job_name: str | None = None) -> list[SyncJob]:
    stmt = select(SyncJob)
    if job_name:
        stmt = stmt.where(SyncJob.job_name == job_name)
    return list(db.scalars(stmt.order_by(SyncJob.created_at.desc()).limit(limit)))


def open_errors(db: Session, *, limit: int = 100) -> list[SyncError]:
    return list(
        db.scalars(
            select(SyncError)
            .where(SyncError.resolved_at.is_(None))
            .order_by(SyncError.occurred_at.desc())
            .limit(limit)
        )
    )


# ---------------------------------------------------------------------------
# Integration audit
# ---------------------------------------------------------------------------


def audit(
    db: Session,
    *,
    provider: str = "binance",
    integration: str = "public_market_data",
    action: str = "read",
    endpoint: str = "",
    outcome: str = "success",
    user_id: str | None = None,
    rows_affected: int = 0,
    latency_ms: int | None = None,
    detail: dict[str, Any] | None = None,
) -> IntegrationAuditLog:
    """Append one audit row.

    ``credentials_used`` is always ``False``: this integration has no credential
    to use, and the column exists so that fact is recorded rather than assumed.
    """
    obj = IntegrationAuditLog(
        user_id=user_id,
        provider=provider,
        integration=integration,
        requested_action=action,
        endpoint=endpoint[:120],
        outcome=outcome,
        credentials_used=False,
        rows_affected=rows_affected,
        latency_ms=latency_ms,
        detail=detail or {},
    )
    db.add(obj)
    return obj


def audit_logs(db: Session, *, user_id: str | None = None, limit: int = 200) -> list[IntegrationAuditLog]:
    stmt = select(IntegrationAuditLog)
    if user_id is not None:
        stmt = stmt.where(
            (IntegrationAuditLog.user_id == user_id) | (IntegrationAuditLog.user_id.is_(None))
        )
    return list(db.scalars(stmt.order_by(IntegrationAuditLog.created_at.desc()).limit(limit)))


# ---------------------------------------------------------------------------
# Aggregates used by the analytics layer
# ---------------------------------------------------------------------------


def sum_fees(
    db: Session, user_id: str, start: datetime, end: datetime, *, category: str | None = None
) -> Decimal:
    stmt = select(func.coalesce(func.sum(FeeHistory.value_usdt), 0)).where(
        FeeHistory.user_id == user_id,
        FeeHistory.occurred_at >= start,
        FeeHistory.occurred_at <= end,
    )
    if category:
        stmt = stmt.where(FeeHistory.category == category)
    return Decimal(str(db.scalar(stmt) or 0))


def sum_rewards(db: Session, user_id: str, start: datetime, end: datetime) -> Decimal:
    return Decimal(
        str(
            db.scalar(
                select(func.coalesce(func.sum(EarnRewardHistory.value_usdt), 0)).where(
                    EarnRewardHistory.user_id == user_id,
                    EarnRewardHistory.rewarded_at >= start,
                    EarnRewardHistory.rewarded_at <= end,
                )
            )
            or 0
        )
    )


def sum_flows(db: Session, user_id: str, start: datetime, end: datetime) -> dict[str, Decimal]:
    """Sum external cash flows by direction over a window."""
    rows = db.execute(
        select(
            ExternalTransactionHistory.txn_type,
            func.coalesce(func.sum(ExternalTransactionHistory.value_usdt), 0),
        )
        .where(
            ExternalTransactionHistory.user_id == user_id,
            ExternalTransactionHistory.occurred_at >= start,
            ExternalTransactionHistory.occurred_at <= end,
        )
        .group_by(ExternalTransactionHistory.txn_type)
    ).all()
    out: dict[str, Decimal] = {}
    for txn_type, total in rows:
        out[str(txn_type)] = Decimal(str(total or 0))
    return out


def count_rows(db: Session, model) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def data_coverage(db: Session, user_id: str) -> dict[str, Any]:
    """What history actually exists for a tenant.

    The analytics layer uses this to decide whether a derived metric is
    complete. A missing table is reported as zero rows, never as "no change".
    """
    return {
        "external_snapshots": int(
            db.scalar(
                select(func.count())
                .select_from(ExternalAccountSnapshot)
                .where(ExternalAccountSnapshot.user_id == user_id)
            )
            or 0
        ),
        "external_transactions": int(
            db.scalar(
                select(func.count())
                .select_from(ExternalTransactionHistory)
                .where(ExternalTransactionHistory.user_id == user_id)
            )
            or 0
        ),
        "earn_rewards": int(
            db.scalar(
                select(func.count())
                .select_from(EarnRewardHistory)
                .where(EarnRewardHistory.user_id == user_id)
            )
            or 0
        ),
        "fees": int(
            db.scalar(select(func.count()).select_from(FeeHistory).where(FeeHistory.user_id == user_id)) or 0
        ),
        "margin_snapshots": int(
            db.scalar(
                select(func.count())
                .select_from(MarginLiabilitySnapshot)
                .where(MarginLiabilitySnapshot.user_id == user_id)
            )
            or 0
        ),
        "bot_performance": int(
            db.scalar(
                select(func.count())
                .select_from(BotPerformanceHistory)
                .where(BotPerformanceHistory.user_id == user_id)
            )
            or 0
        ),
        "performance_snapshots": int(
            db.scalar(
                select(func.count())
                .select_from(PerformanceSnapshot)
                .where(PerformanceSnapshot.user_id == user_id)
            )
            or 0
        ),
    }
