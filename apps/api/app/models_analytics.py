"""Read-only analytics & market-data ORM models.

Kept in their own module (like ``models_agent``) so the ingestion and analytics
layers can be imported without dragging in the whole application ORM. Imported
at the bottom of ``models.py`` so every table registers on ``Base.metadata`` —
Alembic autogenerate and the ORM/migration drift test both read that metadata.

Design rules enforced here
--------------------------
* **Money is ``Numeric(28, 8)``, never float.** Decimal-safe arithmetic only.
* **``data_origin`` is a column, not a convention.** Every row states whether it
  is ``actual`` (observed from a real account), ``simulated`` (paper trading) or
  ``public_market`` (public exchange data). A query that mixes them has to say so
  explicitly.
* **Original asset denominations are preserved.** A quantity is stored with the
  asset it is denominated in; no implicit conversion to USDT is persisted.
* **Source references and original timestamps are stored next to derived ones.**
  ``source_ref`` identifies the upstream record; ``observed_at`` is when the
  source says it happened, ``ingested_at`` is when we stored it.
* **Deduplication is a database constraint**, not application discipline: every
  table that receives repeated ingestion has a natural-key unique constraint.
* **No credential column exists anywhere.** Provider keys live encrypted in
  ``ai_providers`` / ``secret_store``; nothing here references them.
* **No write-to-exchange surface.** Nothing in this module can express an order,
  a transfer, a withdrawal or a subscription.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

MONEY = Numeric(28, 8)
QTY = Numeric(28, 8)
RATE = Numeric(18, 8)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


#: Allowed provenance values. ``actual`` and ``simulated`` must never be summed
#: together by accident, and ``public_market`` marks exchange data that is
#: neither: it is a public observation, useful for valuation only.
DATA_ORIGINS: tuple[str, ...] = ("actual", "simulated", "public_market")

_ORIGIN_CHECK = "data_origin IN ('actual','simulated','public_market')"


# ---------------------------------------------------------------------------
# Market data (public endpoints only)
# ---------------------------------------------------------------------------


class MarketDataSnapshot(Base):
    """A public price ticker observation.

    One row per (symbol, source, observed_at). Repeated polling of the same
    instant collapses onto the existing row instead of duplicating it.
    """

    __tablename__ = "market_data_snapshots"
    __table_args__ = (
        UniqueConstraint("symbol", "source", "observed_at", name="uq_mds_symbol_source_time"),
        Index("ix_mds_symbol_observed", "symbol", "observed_at"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_mds_origin"),
        CheckConstraint("price > 0", name="ck_mds_price_positive"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("mds"))
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    base_asset: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    quote_asset: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    price_change_24h: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    price_change_pct_24h: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    high_24h: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    low_24h: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    volume_24h: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    quote_volume_24h: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="binance-public-rest")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="public_market")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class MarketCandle(Base):
    """An OHLCV candle from a public endpoint.

    ``(symbol, interval, open_time, source)`` is unique: a backfill page that
    overlaps a live poll updates the existing row rather than adding a second
    one, so volume aggregates can never be double-counted.
    """

    __tablename__ = "market_candles"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "open_time", "source", name="uq_candle_series_point"),
        Index("ix_candle_symbol_interval_time", "symbol", "interval", "open_time"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_candle_origin"),
        CheckConstraint("high >= low", name="ck_candle_high_low"),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=lambda: new_id("mcd"))
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    high: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    low: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    close: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    volume: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    quote_volume: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="binance-public-rest")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="public_market")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# External account observations (mirrored statements — no live credential)
# ---------------------------------------------------------------------------


class ExternalAccountSnapshot(Base):
    """A point-in-time mirror of a real account's balances.

    Populated from operator-supplied statements, never from a live authenticated
    connection: this deployment holds no exchange key. ``origin_label`` records
    how the row was obtained so an export can never present it as a live read.
    """

    __tablename__ = "external_account_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "provider", "account_ref", "asset", "observed_at",
            name="uq_ext_acct_snapshot_point",
        ),
        Index("ix_ext_acct_user_time", "user_id", "observed_at"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_ext_acct_origin"),
        CheckConstraint("quantity >= 0", name="ck_ext_acct_qty_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("eas"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="binance")
    account_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    asset: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    free_quantity: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    locked_quantity: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    price_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    value_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="operator_statement")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    origin_label: Mapped[str] = mapped_column(String(48), nullable=False, default="mirrored_statement")
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="actual")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ExternalTransactionHistory(Base):
    """A mirrored deposit / withdrawal / transfer / trade record.

    ``external_id`` plus ``provider`` is the upstream identity. Deduplication is
    on that pair so a re-import cannot inflate a cash-flow total.
    """

    __tablename__ = "external_transaction_history"
    __table_args__ = (
        UniqueConstraint("provider", "external_id", name="uq_ext_txn_provider_ref"),
        Index("ix_ext_txn_user_time", "user_id", "occurred_at"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_ext_txn_origin"),
        CheckConstraint("quantity >= 0", name="ck_ext_txn_qty_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("etx"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="binance")
    external_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    account_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    #: deposit | withdrawal | transfer_in | transfer_out | trade | reward |
    #: interest | fee | borrow | repay | conversion
    txn_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    asset: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    value_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    fee: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    fee_asset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    counterpart_asset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="operator_statement")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    raw: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="actual")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class EarnRewardHistory(Base):
    """One Earn reward / interest distribution, per product and asset."""

    __tablename__ = "earn_reward_history"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "product", "asset", "external_id", name="uq_earn_reward_point"
        ),
        Index("ix_earn_reward_user_time", "user_id", "rewarded_at"),
        Index("ix_earn_reward_product_asset", "product", "asset"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_earn_reward_origin"),
        CheckConstraint("amount >= 0", name="ck_earn_reward_amount_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("erw"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="binance")
    external_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    product: Mapped[str] = mapped_column(String(48), nullable=False, default="flexible")
    product_type: Mapped[str] = mapped_column(String(32), nullable=False, default="earn")
    asset: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    apr_pct: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    value_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    rewarded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    maturity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="operator_statement")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="actual")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BotPerformanceHistory(Base):
    """A daily performance record for one strategy/bot.

    Simulated by construction: Open Trade runs paper trading, so ``data_origin``
    defaults to ``simulated`` and the UI labels it as such.
    """

    __tablename__ = "bot_performance_history"
    __table_args__ = (
        UniqueConstraint("user_id", "bot_ref", "period_start", name="uq_bot_perf_period"),
        Index("ix_bot_perf_user_time", "user_id", "period_start"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_bot_perf_origin"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("bph"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("trading_accounts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    bot_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    bot_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    strategy_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    starting_equity: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    ending_equity: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    net_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    gross_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    fees: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    allocation: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    max_drawdown: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    max_drawdown_pct: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    runtime_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USDT")
    #: True when the source data was too thin to derive a metric honestly.
    metrics_incomplete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    incomplete_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="simulated")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class MarginLiabilitySnapshot(Base):
    """Borrowed quantities, accrued interest and outstanding liabilities.

    A liability snapshot is *observation only*. There is no borrow, repay or
    margin-order route in this application, and no column here can express one.
    """

    __tablename__ = "margin_liability_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "account_ref", "asset", "observed_at", name="uq_margin_liab_point"
        ),
        Index("ix_margin_liab_user_time", "user_id", "observed_at"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_margin_liab_origin"),
        CheckConstraint("borrowed_quantity >= 0", name="ck_margin_borrowed_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("mls"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="binance")
    account_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    asset: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    borrowed_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    interest_accrued: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    liability_value_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    collateral_value_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    margin_level: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="operator_statement")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="actual")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class FeeHistory(Base):
    """A trading / funding / service fee, by asset and category."""

    __tablename__ = "fee_history"
    __table_args__ = (
        UniqueConstraint("provider", "external_id", name="uq_fee_provider_ref"),
        Index("ix_fee_user_time", "user_id", "occurred_at"),
        Index("ix_fee_category_time", "category", "occurred_at"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_fee_origin"),
        CheckConstraint("amount >= 0", name="ck_fee_amount_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("fee"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="binance")
    external_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    #: trading | interest | service | withdrawal | conversion | funding
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="trading", index=True)
    symbol: Mapped[str | None] = mapped_column(String(24), nullable=True)
    asset: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    value_usdt: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source: Mapped[str] = mapped_column(String(48), nullable=False, default="operator_statement")
    source_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="actual")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PerformanceSnapshot(Base):
    """A derived portfolio performance point.

    Derived rows carry ``metrics_incomplete`` so a consumer can tell a computed
    figure from a figure computed over incomplete history. Nothing here is ever
    invented: a metric that cannot be derived from stored data is ``NULL`` with
    ``metrics_incomplete=True`` and a reason, never a zero.
    """

    __tablename__ = "performance_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "scope", "scope_ref", "as_of", name="uq_perf_snapshot_point"
        ),
        Index("ix_perf_user_time", "user_id", "as_of"),
        CheckConstraint(_ORIGIN_CHECK, name="ck_perf_origin"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("psn"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: portfolio | bot | external_account
    scope: Mapped[str] = mapped_column(String(24), nullable=False, default="portfolio", index=True)
    scope_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USDT")
    total_value: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    cash: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    positions_value: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    realized_pnl: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    unrealized_pnl: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    net_change: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    fees_paid: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    interest_earned: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    rewards_earned: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    borrowing_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    net_deposits: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    fx_rate: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    metrics_incomplete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    incomplete_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="simulated")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# Sync orchestration & observability
# ---------------------------------------------------------------------------


class SyncJob(Base):
    """One run of a background ingestion/analytics job.

    Idempotency: ``(job_name, idempotency_key)`` is unique, so a retried or
    double-fired schedule cannot create two runs for the same logical unit of
    work. Job locking: ``locked_by``/``locked_until`` is a lease that a second
    worker cannot steal before it expires.
    """

    __tablename__ = "sync_jobs"
    __table_args__ = (
        UniqueConstraint("job_name", "idempotency_key", name="uq_sync_job_idempotency"),
        Index("ix_sync_job_name_status", "job_name", "status"),
        Index("ix_sync_job_started", "started_at"),
        CheckConstraint(
            "status IN ('pending','running','succeeded','failed','skipped','dead')",
            name="ck_sync_job_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("sjb"))
    job_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rows_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_written: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SyncError(Base):
    """A structured error raised by a sync job.

    ``retryable`` distinguishes a transient upstream hiccup from a defect, so an
    operator can tell "will clear itself" from "needs a fix".
    """

    __tablename__ = "sync_errors"
    __table_args__ = (
        UniqueConstraint("job_id", "error_key", name="uq_sync_error_point"),
        Index("ix_sync_error_job_time", "job_id", "occurred_at"),
        Index("ix_sync_error_category", "category", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ser"))
    job_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("sync_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    error_key: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="runtime", index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="error")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ReconciliationResult(Base):
    """The outcome of reconciling two views of the same value.

    The classification columns are the whole point: a *net change* that mixes a
    deposit with a trading gain is meaningless, so each reconciliation breaks the
    delta into realized, unrealized, interest, rewards, fees, borrowing cost and
    external flows. A bucket that cannot be derived is left ``NULL`` and the row
    is marked incomplete rather than being filled with a guess.
    """

    __tablename__ = "reconciliation_results"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "scope", "scope_ref", "period_start", "period_end",
            name="uq_recon_period",
        ),
        Index("ix_recon_user_period", "user_id", "period_end"),
        CheckConstraint(
            "status IN ('matched','within_tolerance','mismatched','incomplete')",
            name="ck_recon_status",
        ),
        CheckConstraint(_ORIGIN_CHECK, name="ck_recon_origin"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rcn"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scope: Mapped[str] = mapped_column(String(24), nullable=False, default="portfolio")
    scope_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USDT")
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opening_value: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    closing_value: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    net_change: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    realized_gain: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    unrealized_change: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    interest: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    rewards: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    trading_fees: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    borrowing_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    deposits: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    withdrawals: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    transfers: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    residual: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    tolerance: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0.01"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="incomplete")
    metrics_incomplete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    incomplete_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    findings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    data_origin: Mapped[str] = mapped_column(String(16), nullable=False, default="simulated")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class IntegrationAuditLog(Base):
    """Append-only trail of every integration read this app performed.

    ``requested_action`` is constrained to read-only verbs by a CHECK, so an
    audit row cannot even record an order placement — there is no such action in
    this application.
    """

    __tablename__ = "integration_audit_logs"
    __table_args__ = (
        Index("ix_int_audit_user_time", "user_id", "created_at"),
        Index("ix_int_audit_provider_time", "provider", "created_at"),
        CheckConstraint(
            "requested_action IN ('read','sync','backfill','health_check','test_connection','analytics')",
            name="ck_int_audit_action",
        ),
        CheckConstraint("outcome IN ('success','failure','skipped')", name="ck_int_audit_outcome"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ial"))
    user_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="binance", index=True)
    integration: Mapped[str] = mapped_column(String(48), nullable=False, default="public_market_data")
    requested_action: Mapped[str] = mapped_column(String(24), nullable=False, default="read")
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default="success")
    credentials_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rows_affected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
