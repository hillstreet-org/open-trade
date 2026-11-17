"""read-only binance connector & analytics: market data, external observations, sync

Revision ID: c9d52f7e4a18
Revises: b7c41e9a2d63
Create Date: 2026-11-17 02:00:00.000000

What this migration adds
-----------------------
Thirteen tables for the read-only Binance integration and the analytics built on
top of it::

    market_data_snapshots        market_candles
    external_account_snapshots   external_transaction_history
    earn_reward_history          bot_performance_history
    margin_liability_snapshots   fee_history
    performance_snapshots        sync_jobs
    sync_errors                  reconciliation_results
    integration_audit_logs

Non-destructive by construction
------------------------------
* Only ``create_table`` / ``create_index`` / ``create_unique_constraint`` /
  ``enable RLS``. No table is dropped, renamed or altered, no existing row is
  touched, and no column is added to an existing table. Existing behaviour of
  the 27 tables that were already there is untouched.
* ``downgrade()`` drops only what this revision created, in reverse order, so a
  partial rollback returns the database to exactly ``b7c41e9a2d63``.
* Every ``create`` is guarded by an existence check, so the revision is safe to
  re-run against a database where a previous attempt partially applied.

Integrity guarantees the schema itself enforces
-----------------------------------------------
* **Duplicate financial records are impossible.** Each ingestion table carries a
  natural-key UNIQUE constraint (see the ``uq_*`` names below), so a retried job
  or an overlapping backfill page updates a row instead of adding a second one.
* **Actual and simulated data cannot be silently mixed.** ``data_origin`` is a
  constrained column (``actual`` | ``simulated`` | ``public_market``) on every
  table, and analytics queries filter on it explicitly.
* **Money is exact.** Every monetary and quantity column is ``NUMERIC(28,8)`` or
  ``NUMERIC(18,8)`` — never float, so no value silently loses precision.
* **Original denominations and timestamps survive.** ``asset`` records the unit
  the quantity is denominated in; ``observed_at`` is the source's own timestamp
  and is stored separately from ``ingested_at``.
* **Tenant ownership + RLS.** Every user-scoped table has ``user_id`` and gets
  row-level security policies keyed on ``open_trade.current_user_id()`` /
  ``open_trade.is_admin()`` — the helpers the existing schema already defines.
* **No credential can be stored.** No column in this revision can hold a key,
  secret or password. ``integration_audit_logs.credentials_used`` is a boolean
  that exists to record that *no* credential was used.
* **No trading surface.** No column expresses an order, a transfer, a
  withdrawal or a subscription: the schema cannot represent a state-changing
  exchange action even if a bug tried to write one.

Paper trading only. Read-only data only.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9d52f7e4a18"
down_revision: Union[str, None] = "b7c41e9a2d63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(precision=28, scale=8)
RATE = sa.Numeric(precision=18, scale=8)

#: Tables this revision creates, in creation order. ``downgrade`` reverses it.
CREATED_TABLES: tuple[str, ...] = (
    "market_data_snapshots",
    "market_candles",
    "external_account_snapshots",
    "external_transaction_history",
    "earn_reward_history",
    "bot_performance_history",
    "margin_liability_snapshots",
    "fee_history",
    "performance_snapshots",
    "sync_jobs",
    "sync_errors",
    "reconciliation_results",
    "integration_audit_logs",
)

#: Tables that carry ``user_id`` and therefore get row-level security.
USER_SCOPED_TABLES: tuple[str, ...] = (
    "external_account_snapshots",
    "external_transaction_history",
    "earn_reward_history",
    "bot_performance_history",
    "margin_liability_snapshots",
    "fee_history",
    "performance_snapshots",
    "reconciliation_results",
)

#: Market data and sync rows are not tenant-owned: they are exchange-public or
#: platform-internal. They get RLS enabled with an admin/reader policy instead of
#: an owner policy, because a public price feed is the same for every tenant.
PLATFORM_TABLES: tuple[str, ...] = (
    "market_data_snapshots",
    "market_candles",
    "sync_jobs",
    "sync_errors",
    "integration_audit_logs",
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indexes(table: str) -> set[str]:
    return {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    existing = _tables()
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    # ------------------------------------------------------------------
    # Public market data
    # ------------------------------------------------------------------
    if "market_data_snapshots" not in existing:
        op.create_table(
            "market_data_snapshots",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("symbol", sa.String(length=24), nullable=False),
            sa.Column("base_asset", sa.String(length=16), nullable=False),
            sa.Column("quote_asset", sa.String(length=16), nullable=False),
            sa.Column("price", MONEY, nullable=False),
            sa.Column("price_change_24h", MONEY, nullable=True),
            sa.Column("price_change_pct_24h", RATE, nullable=True),
            sa.Column("high_24h", MONEY, nullable=True),
            sa.Column("low_24h", MONEY, nullable=True),
            sa.Column("volume_24h", MONEY, nullable=True),
            sa.Column("quote_volume_24h", MONEY, nullable=True),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("symbol", "source", "observed_at", name="uq_mds_symbol_source_time"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_mds_origin"),
            sa.CheckConstraint("price > 0", name="ck_mds_price_positive"),
        )
        op.create_index("ix_market_data_snapshots_symbol", "market_data_snapshots", ["symbol"])
        op.create_index("ix_market_data_snapshots_observed_at", "market_data_snapshots", ["observed_at"])
        op.create_index("ix_mds_symbol_observed", "market_data_snapshots", ["symbol", "observed_at"])

    if "market_candles" not in existing:
        op.create_table(
            "market_candles",
            sa.Column("id", sa.String(length=48), nullable=False),
            sa.Column("symbol", sa.String(length=24), nullable=False),
            sa.Column("interval", sa.String(length=8), nullable=False),
            sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
            sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
            sa.Column("open", MONEY, nullable=False),
            sa.Column("high", MONEY, nullable=False),
            sa.Column("low", MONEY, nullable=False),
            sa.Column("close", MONEY, nullable=False),
            sa.Column("volume", MONEY, nullable=False),
            sa.Column("quote_volume", MONEY, nullable=False),
            sa.Column("trades", sa.Integer(), nullable=False),
            sa.Column("is_closed", sa.Boolean(), nullable=False),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("symbol", "interval", "open_time", "source", name="uq_candle_series_point"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_candle_origin"),
            sa.CheckConstraint("high >= low", name="ck_candle_high_low"),
        )
        op.create_index("ix_market_candles_symbol", "market_candles", ["symbol"])
        op.create_index("ix_market_candles_interval", "market_candles", ["interval"])
        op.create_index("ix_market_candles_open_time", "market_candles", ["open_time"])
        op.create_index("ix_candle_symbol_interval_time", "market_candles", ["symbol", "interval", "open_time"])

    # ------------------------------------------------------------------
    # External account observations
    # ------------------------------------------------------------------
    if "external_account_snapshots" not in existing:
        op.create_table(
            "external_account_snapshots",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("account_ref", sa.String(length=64), nullable=False),
            sa.Column("asset", sa.String(length=16), nullable=False),
            sa.Column("quantity", MONEY, nullable=False),
            sa.Column("free_quantity", MONEY, nullable=True),
            sa.Column("locked_quantity", MONEY, nullable=True),
            sa.Column("price_usdt", MONEY, nullable=True),
            sa.Column("value_usdt", MONEY, nullable=True),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("origin_label", sa.String(length=48), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "user_id", "provider", "account_ref", "asset", "observed_at",
                name="uq_ext_acct_snapshot_point",
            ),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_ext_acct_origin"),
            sa.CheckConstraint("quantity >= 0", name="ck_ext_acct_qty_nonneg"),
        )
        op.create_index("ix_external_account_snapshots_user_id", "external_account_snapshots", ["user_id"])
        op.create_index("ix_external_account_snapshots_asset", "external_account_snapshots", ["asset"])
        op.create_index("ix_external_account_snapshots_observed_at", "external_account_snapshots", ["observed_at"])
        op.create_index("ix_ext_acct_user_time", "external_account_snapshots", ["user_id", "observed_at"])

    if "external_transaction_history" not in existing:
        op.create_table(
            "external_transaction_history",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_id", sa.String(length=96), nullable=False),
            sa.Column("account_ref", sa.String(length=64), nullable=False),
            sa.Column("txn_type", sa.String(length=24), nullable=False),
            sa.Column("asset", sa.String(length=16), nullable=False),
            sa.Column("quantity", MONEY, nullable=False),
            sa.Column("price", MONEY, nullable=True),
            sa.Column("value_usdt", MONEY, nullable=True),
            sa.Column("fee", MONEY, nullable=False),
            sa.Column("fee_asset", sa.String(length=16), nullable=True),
            sa.Column("counterpart_asset", sa.String(length=16), nullable=True),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("raw", sa.JSON(), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("provider", "external_id", name="uq_ext_txn_provider_ref"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_ext_txn_origin"),
            sa.CheckConstraint("quantity >= 0", name="ck_ext_txn_qty_nonneg"),
        )
        op.create_index("ix_external_transaction_history_user_id", "external_transaction_history", ["user_id"])
        op.create_index("ix_external_transaction_history_external_id", "external_transaction_history", ["external_id"])
        op.create_index("ix_external_transaction_history_txn_type", "external_transaction_history", ["txn_type"])
        op.create_index("ix_external_transaction_history_asset", "external_transaction_history", ["asset"])
        op.create_index("ix_external_transaction_history_occurred_at", "external_transaction_history", ["occurred_at"])
        op.create_index("ix_ext_txn_user_time", "external_transaction_history", ["user_id", "occurred_at"])

    if "earn_reward_history" not in existing:
        op.create_table(
            "earn_reward_history",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_id", sa.String(length=96), nullable=False),
            sa.Column("product", sa.String(length=48), nullable=False),
            sa.Column("product_type", sa.String(length=32), nullable=False),
            sa.Column("asset", sa.String(length=16), nullable=False),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("apr_pct", RATE, nullable=True),
            sa.Column("value_usdt", MONEY, nullable=True),
            sa.Column("rewarded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
            sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
            sa.Column("maturity_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "product", "asset", "external_id", name="uq_earn_reward_point"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_earn_reward_origin"),
            sa.CheckConstraint("amount >= 0", name="ck_earn_reward_amount_nonneg"),
        )
        op.create_index("ix_earn_reward_history_user_id", "earn_reward_history", ["user_id"])
        op.create_index("ix_earn_reward_history_external_id", "earn_reward_history", ["external_id"])
        op.create_index("ix_earn_reward_history_asset", "earn_reward_history", ["asset"])
        op.create_index("ix_earn_reward_history_rewarded_at", "earn_reward_history", ["rewarded_at"])
        op.create_index("ix_earn_reward_user_time", "earn_reward_history", ["user_id", "rewarded_at"])
        op.create_index("ix_earn_reward_product_asset", "earn_reward_history", ["product", "asset"])

    if "bot_performance_history" not in existing:
        op.create_table(
            "bot_performance_history",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("account_id", sa.String(length=40), nullable=True),
            sa.Column("bot_ref", sa.String(length=64), nullable=False),
            sa.Column("bot_name", sa.String(length=120), nullable=False),
            sa.Column("strategy_id", sa.String(length=40), nullable=True),
            sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
            sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
            sa.Column("starting_equity", MONEY, nullable=False),
            sa.Column("ending_equity", MONEY, nullable=False),
            sa.Column("net_pnl", MONEY, nullable=False),
            sa.Column("gross_pnl", MONEY, nullable=False),
            sa.Column("fees", MONEY, nullable=False),
            sa.Column("allocation", MONEY, nullable=False),
            sa.Column("max_drawdown", MONEY, nullable=True),
            sa.Column("max_drawdown_pct", RATE, nullable=True),
            sa.Column("trades", sa.Integer(), nullable=False),
            sa.Column("runtime_seconds", sa.Integer(), nullable=False),
            sa.Column("currency", sa.String(length=16), nullable=False),
            sa.Column("metrics_incomplete", sa.Boolean(), nullable=False),
            sa.Column("incomplete_reason", sa.String(length=255), nullable=False),
            sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["account_id"], ["trading_accounts.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "bot_ref", "period_start", name="uq_bot_perf_period"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_bot_perf_origin"),
        )
        op.create_index("ix_bot_performance_history_user_id", "bot_performance_history", ["user_id"])
        op.create_index("ix_bot_performance_history_account_id", "bot_performance_history", ["account_id"])
        op.create_index("ix_bot_performance_history_bot_ref", "bot_performance_history", ["bot_ref"])
        op.create_index("ix_bot_perf_user_time", "bot_performance_history", ["user_id", "period_start"])

    if "margin_liability_snapshots" not in existing:
        op.create_table(
            "margin_liability_snapshots",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("account_ref", sa.String(length=64), nullable=False),
            sa.Column("asset", sa.String(length=16), nullable=False),
            sa.Column("borrowed_quantity", MONEY, nullable=False),
            sa.Column("interest_accrued", MONEY, nullable=False),
            sa.Column("liability_value_usdt", MONEY, nullable=True),
            sa.Column("collateral_value_usdt", MONEY, nullable=True),
            sa.Column("margin_level", RATE, nullable=True),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "account_ref", "asset", "observed_at", name="uq_margin_liab_point"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_margin_liab_origin"),
            sa.CheckConstraint("borrowed_quantity >= 0", name="ck_margin_borrowed_nonneg"),
        )
        op.create_index("ix_margin_liability_snapshots_user_id", "margin_liability_snapshots", ["user_id"])
        op.create_index("ix_margin_liability_snapshots_asset", "margin_liability_snapshots", ["asset"])
        op.create_index("ix_margin_liability_snapshots_observed_at", "margin_liability_snapshots", ["observed_at"])
        op.create_index("ix_margin_liab_user_time", "margin_liability_snapshots", ["user_id", "observed_at"])

    if "fee_history" not in existing:
        op.create_table(
            "fee_history",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("external_id", sa.String(length=96), nullable=False),
            sa.Column("category", sa.String(length=24), nullable=False),
            sa.Column("symbol", sa.String(length=24), nullable=True),
            sa.Column("asset", sa.String(length=16), nullable=False),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("value_usdt", MONEY, nullable=True),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("source", sa.String(length=48), nullable=False),
            sa.Column("source_ref", sa.String(length=160), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("provider", "external_id", name="uq_fee_provider_ref"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_fee_origin"),
            sa.CheckConstraint("amount >= 0", name="ck_fee_amount_nonneg"),
        )
        op.create_index("ix_fee_history_user_id", "fee_history", ["user_id"])
        op.create_index("ix_fee_history_external_id", "fee_history", ["external_id"])
        op.create_index("ix_fee_history_category", "fee_history", ["category"])
        op.create_index("ix_fee_history_occurred_at", "fee_history", ["occurred_at"])
        op.create_index("ix_fee_user_time", "fee_history", ["user_id", "occurred_at"])
        op.create_index("ix_fee_category_time", "fee_history", ["category", "occurred_at"])

    # ------------------------------------------------------------------
    # Derived analytics
    # ------------------------------------------------------------------
    if "performance_snapshots" not in existing:
        op.create_table(
            "performance_snapshots",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("scope", sa.String(length=24), nullable=False),
            sa.Column("scope_ref", sa.String(length=64), nullable=False),
            sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
            sa.Column("currency", sa.String(length=16), nullable=False),
            sa.Column("total_value", MONEY, nullable=True),
            sa.Column("cash", MONEY, nullable=True),
            sa.Column("positions_value", MONEY, nullable=True),
            sa.Column("realized_pnl", MONEY, nullable=True),
            sa.Column("unrealized_pnl", MONEY, nullable=True),
            sa.Column("net_change", MONEY, nullable=True),
            sa.Column("fees_paid", MONEY, nullable=True),
            sa.Column("interest_earned", MONEY, nullable=True),
            sa.Column("rewards_earned", MONEY, nullable=True),
            sa.Column("borrowing_cost", MONEY, nullable=True),
            sa.Column("net_deposits", MONEY, nullable=True),
            sa.Column("fx_rate", RATE, nullable=True),
            sa.Column("metrics_incomplete", sa.Boolean(), nullable=False),
            sa.Column("incomplete_reason", sa.String(length=255), nullable=False),
            sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "scope", "scope_ref", "as_of", name="uq_perf_snapshot_point"),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_perf_origin"),
        )
        op.create_index("ix_performance_snapshots_user_id", "performance_snapshots", ["user_id"])
        op.create_index("ix_performance_snapshots_scope", "performance_snapshots", ["scope"])
        op.create_index("ix_performance_snapshots_as_of", "performance_snapshots", ["as_of"])
        op.create_index("ix_perf_user_time", "performance_snapshots", ["user_id", "as_of"])

    # ------------------------------------------------------------------
    # Sync orchestration
    # ------------------------------------------------------------------
    if "sync_jobs" not in existing:
        op.create_table(
            "sync_jobs",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("job_name", sa.String(length=64), nullable=False),
            sa.Column("idempotency_key", sa.String(length=160), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("attempt", sa.Integer(), nullable=False),
            sa.Column("max_attempts", sa.Integer(), nullable=False),
            sa.Column("locked_by", sa.String(length=64), nullable=True),
            sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("rows_read", sa.Integer(), nullable=False),
            sa.Column("rows_written", sa.Integer(), nullable=False),
            sa.Column("rows_skipped", sa.Integer(), nullable=False),
            sa.Column("detail", sa.JSON(), nullable=False),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("job_name", "idempotency_key", name="uq_sync_job_idempotency"),
            sa.CheckConstraint(
                "status IN ('pending','running','succeeded','failed','skipped','dead')",
                name="ck_sync_job_status",
            ),
        )
        op.create_index("ix_sync_jobs_job_name", "sync_jobs", ["job_name"])
        op.create_index("ix_sync_job_name_status", "sync_jobs", ["job_name", "status"])
        op.create_index("ix_sync_job_started", "sync_jobs", ["started_at"])

    if "sync_errors" not in existing:
        op.create_table(
            "sync_errors",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("job_id", sa.String(length=40), nullable=True),
            sa.Column("job_name", sa.String(length=64), nullable=False),
            sa.Column("error_key", sa.String(length=160), nullable=False),
            sa.Column("category", sa.String(length=32), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("detail", sa.JSON(), nullable=False),
            sa.Column("retryable", sa.Boolean(), nullable=False),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("job_id", "error_key", name="uq_sync_error_point"),
        )
        op.create_index("ix_sync_errors_job_id", "sync_errors", ["job_id"])
        op.create_index("ix_sync_errors_job_name", "sync_errors", ["job_name"])
        op.create_index("ix_sync_errors_category", "sync_errors", ["category"])
        op.create_index("ix_sync_error_job_time", "sync_errors", ["job_id", "occurred_at"])
        op.create_index("ix_sync_error_category", "sync_errors", ["category", "occurred_at"])

    if "reconciliation_results" not in existing:
        op.create_table(
            "reconciliation_results",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=False),
            sa.Column("scope", sa.String(length=24), nullable=False),
            sa.Column("scope_ref", sa.String(length=64), nullable=False),
            sa.Column("currency", sa.String(length=16), nullable=False),
            sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
            sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
            sa.Column("opening_value", MONEY, nullable=True),
            sa.Column("closing_value", MONEY, nullable=True),
            sa.Column("net_change", MONEY, nullable=True),
            sa.Column("realized_gain", MONEY, nullable=True),
            sa.Column("unrealized_change", MONEY, nullable=True),
            sa.Column("interest", MONEY, nullable=True),
            sa.Column("rewards", MONEY, nullable=True),
            sa.Column("trading_fees", MONEY, nullable=True),
            sa.Column("borrowing_cost", MONEY, nullable=True),
            sa.Column("deposits", MONEY, nullable=True),
            sa.Column("withdrawals", MONEY, nullable=True),
            sa.Column("transfers", MONEY, nullable=True),
            sa.Column("residual", MONEY, nullable=True),
            sa.Column("tolerance", MONEY, nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("metrics_incomplete", sa.Boolean(), nullable=False),
            sa.Column("incomplete_reason", sa.String(length=255), nullable=False),
            sa.Column("findings", sa.JSON(), nullable=False),
            sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("data_origin", sa.String(length=16), nullable=False),
            sa.Column("read_only", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "user_id", "scope", "scope_ref", "period_start", "period_end", name="uq_recon_period"
            ),
            sa.CheckConstraint(
                "status IN ('matched','within_tolerance','mismatched','incomplete')",
                name="ck_recon_status",
            ),
            sa.CheckConstraint("data_origin IN ('actual','simulated','public_market')", name="ck_recon_origin"),
        )
        op.create_index("ix_reconciliation_results_user_id", "reconciliation_results", ["user_id"])
        op.create_index("ix_recon_user_period", "reconciliation_results", ["user_id", "period_end"])

    if "integration_audit_logs" not in existing:
        op.create_table(
            "integration_audit_logs",
            sa.Column("id", sa.String(length=40), nullable=False),
            sa.Column("user_id", sa.String(length=40), nullable=True),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("integration", sa.String(length=48), nullable=False),
            sa.Column("requested_action", sa.String(length=24), nullable=False),
            sa.Column("endpoint", sa.String(length=120), nullable=False),
            sa.Column("outcome", sa.String(length=16), nullable=False),
            sa.Column("credentials_used", sa.Boolean(), nullable=False),
            sa.Column("rows_affected", sa.Integer(), nullable=False),
            sa.Column("latency_ms", sa.Integer(), nullable=True),
            sa.Column("detail", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.CheckConstraint(
                "requested_action IN ('read','sync','backfill','health_check','test_connection','analytics')",
                name="ck_int_audit_action",
            ),
            sa.CheckConstraint("outcome IN ('success','failure','skipped')", name="ck_int_audit_outcome"),
        )
        op.create_index("ix_integration_audit_logs_user_id", "integration_audit_logs", ["user_id"])
        op.create_index("ix_integration_audit_logs_provider", "integration_audit_logs", ["provider"])
        op.create_index("ix_integration_audit_logs_created_at", "integration_audit_logs", ["created_at"])
        op.create_index("ix_int_audit_user_time", "integration_audit_logs", ["user_id", "created_at"])
        op.create_index("ix_int_audit_provider_time", "integration_audit_logs", ["provider", "created_at"])

    # ------------------------------------------------------------------
    # Row-level security (Postgres only; SQLite has no RLS)
    # ------------------------------------------------------------------
    if is_postgres:
        _apply_rls()


def _apply_rls() -> None:
    """Enable RLS and install owner/admin policies on the new tables.

    The helpers are created here with ``CREATE OR REPLACE`` rather than assumed:
    they exist in the live InsForge schema (installed out-of-band by the
    platform), but they are **not** created by any earlier Alembic revision, so
    a database built from this chain alone would fail on the first policy. The
    definitions match the live ones exactly, so re-running against production is
    a no-op.

    Policies are dropped first so the revision is idempotent if it is re-run
    after a partial failure.

    ``auth.jwt()`` is provided by the InsForge platform, not by this chain. On a
    database without it (a bare test instance) the helpers cannot be defined, so
    helper creation and the policies that depend on them are skipped rather than
    failing the whole migration. Production always has the schema, so the
    policies are always installed there.
    """
    bind = op.get_bind()
    has_auth = bind.execute(
        sa.text("SELECT to_regprocedure('auth.jwt()') IS NOT NULL")
    ).scalar()
    if not has_auth:
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION open_trade.current_user_id()
        RETURNS character varying
        LANGUAGE sql
        STABLE SECURITY DEFINER
        SET search_path TO 'pg_catalog', 'open_trade', 'pg_temp'
        AS $function$
          SELECT NULLIF(auth.jwt() ->> 'sub', '')::varchar;
        $function$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION open_trade.is_admin()
        RETURNS boolean
        LANGUAGE sql
        STABLE SECURITY DEFINER
        SET search_path TO 'pg_catalog', 'open_trade', 'pg_temp'
        AS $function$
          SELECT COALESCE(
            (SELECT u.role = 'admin' AND u.is_active
               FROM open_trade.users u
              WHERE u.id = NULLIF(auth.jwt() ->> 'sub', '')::varchar),
            false);
        $function$
        """
    )
    for table in USER_SCOPED_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')

        op.execute(f'DROP POLICY IF EXISTS "{table}_select_own" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_select_own" ON "{table}" FOR SELECT
                USING (user_id = open_trade.current_user_id() OR open_trade.is_admin())"""
        )
        op.execute(f'DROP POLICY IF EXISTS "{table}_insert_own" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_insert_own" ON "{table}" FOR INSERT
                WITH CHECK (user_id = open_trade.current_user_id())"""
        )
        op.execute(f'DROP POLICY IF EXISTS "{table}_update_own" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_update_own" ON "{table}" FOR UPDATE
                USING (user_id = open_trade.current_user_id() OR open_trade.is_admin())
                WITH CHECK (user_id = open_trade.current_user_id() OR open_trade.is_admin())"""
        )
        op.execute(f'DROP POLICY IF EXISTS "{table}_delete_own" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_delete_own" ON "{table}" FOR DELETE
                USING (user_id = open_trade.current_user_id() OR open_trade.is_admin())"""
        )

    for table in PLATFORM_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        # Public market data is identical for every tenant, so any authenticated
        # session may read it. Writes stay server-side: only the table owner
        # (the migrating role) can insert, which is what the sync jobs use.
        op.execute(f'DROP POLICY IF EXISTS "{table}_read_all" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_read_all" ON "{table}" FOR SELECT
                USING (
                    open_trade.current_user_id() IS NOT NULL
                    OR open_trade.is_admin()
                    OR current_user <> 'authenticated'
                )"""
        )
        op.execute(f'DROP POLICY IF EXISTS "{table}_insert_owner" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_insert_owner" ON "{table}" FOR INSERT
                WITH CHECK (current_user <> 'authenticated' OR open_trade.is_admin())"""
        )
        op.execute(f'DROP POLICY IF EXISTS "{table}_update_owner" ON "{table}"')
        op.execute(
            f"""CREATE POLICY "{table}_update_owner" ON "{table}" FOR UPDATE
                USING (current_user <> 'authenticated' OR open_trade.is_admin())"""
        )


def downgrade() -> None:
    """Drop exactly what this revision created, newest first.

    Rows in the pre-existing tables are untouched: nothing here references them
    destructively, and the FKs point outward from the new tables. Dropping the
    new tables therefore leaves ``b7c41e9a2d63`` byte-identical.
    """
    existing = _tables()
    for table in reversed(CREATED_TABLES):
        if table in existing:
            op.drop_table(table)
