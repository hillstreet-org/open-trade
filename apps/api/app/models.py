"""SQLAlchemy models for Open Trade.

Schema design notes
-------------------
* **Money is stored as ``Numeric(28, 8)``**, never float. The simulation engine
  works in ``Decimal``; the database must not silently round it.
* **Every table that holds a user's data carries ``user_id``** and every query
  filters on it. There is no cross-user read path.
* **``simulated`` is a column, not a convention.** Any row that represents a
  virtual balance, order or fill is flagged, so an export can never be mistaken
  for real trading records.
* **Audit rows are append-only** and hash-chained (``prev_hash``/``hash``), so
  tampering is detectable.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

MONEY = Numeric(28, 8)
QTY = Numeric(28, 8)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Identity & access
# ---------------------------------------------------------------------------


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("usr"))
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="trader")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # -- MFA (mirrors open_trade.users in the InsForge schema) -------------
    # ``totp_secret_ref`` is a *name* (TOTP_SECRET_…), never the secret itself.
    # The encrypted value lives in ``totp_secret_ciphertext``.
    totp_secret_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    totp_secret_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enrolled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mfa_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The highest TOTP time-step already accepted for this user. A code is only
    # valid for one 30-second step, so recording the step it was used in makes a
    # second presentation of the same code fail. Without this a sniffed code
    # (shoulder-surfed, or replayed from a proxy log) could be used again for the
    # rest of its window -- the module docstring promised this and nothing did it.
    totp_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    oauth_linked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # -- profile -----------------------------------------------------------
    # An https URL or a small ``data:image/...`` URI. Nullable: an account with
    # no avatar falls back to initials in the UI.
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    accounts: Mapped[list["TradingAccount"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def mfa_enrolled(self) -> bool:
        return self.totp_enrolled_at is not None and bool(self.totp_secret_ciphertext)


class UserRecoveryCode(Base):
    """A single-use MFA recovery code. Only the SHA-256 hash is stored."""

    __tablename__ = "user_recovery_codes"
    __table_args__ = (Index("ix_recovery_user_used", "user_id", "used_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rcv"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class UserInvite(Base):
    """Invite / password-reset token. Hash-only storage, single use, expiring."""

    __tablename__ = "user_invites"
    __table_args__ = (Index("ix_invites_email_purpose", "email", "purpose"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("inv"))
    user_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False, default="admin_invite")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class OAuthIdentity(Base):
    """Link between a local user and an external OAuth account.

    ``token_secret_ref`` is a reference only: provider access/refresh tokens are
    never persisted by this application.
    """

    __tablename__ = "user_oauth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "provider_account_id", name="uq_oauth_provider_account"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("oid"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    provider_account_id: Mapped[str] = mapped_column(String(191), nullable=False)
    provider_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    token_secret_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OAuthAuthorizationRequest(Base):
    """A pending authorization-code + PKCE exchange.

    The PKCE ``code_verifier`` is stored **encrypted** and is deleted the moment
    the callback consumes it, so a leaked database row cannot be replayed.
    """

    __tablename__ = "oauth_authorization_requests"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("oar"))
    state: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    code_verifier_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(255), nullable=False)
    link_user_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class AIProvider(Base, TimestampMixin):
    """A configured model provider.

    The API key is stored as ciphertext plus a *reference name*; the plaintext
    never leaves the request that supplied it and is never returned.
    """

    __tablename__ = "ai_providers"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "display_name", name="uq_provider_user_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("aip"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_secret_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    api_key_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_masked: Mapped[str | None] = mapped_column(String(64), nullable=True)
    api_key_fingerprint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_list: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class EarnSnapshot(Base):
    """A read-only point-in-time view of a Binance Earn / auto-invest position.

    This table is populated from *public* market data and operator-supplied
    statements. It holds no credential and no order intent: there is no column
    that could express a trade, a transfer or a withdrawal.
    """

    __tablename__ = "earn_snapshots"
    __table_args__ = (Index("ix_earn_user_time", "user_id", "as_of"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ern"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product: Mapped[str] = mapped_column(String(48), nullable=False, default="flexible")
    asset: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    apr_pct: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    accrued_earnings: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="public_market_data")
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AutoInvestPlan(Base):
    """An auto-invest plan as reported by the exchange. Read-only mirror."""

    __tablename__ = "auto_invest_plans"
    __table_args__ = (Index("ix_autoinvest_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(
        String(40), primary_key=True, default=lambda: new_id("aip_plan")
    )
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_asset: Mapped[str] = mapped_column(String(16), nullable=False, default="USDT")
    target_asset: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_per_cycle: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    frequency: Mapped[str] = mapped_column(String(24), nullable=False, default="weekly")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AutoInvestExecution(Base):
    """One auto-invest fill, mirrored read-only for analytics."""

    __tablename__ = "auto_invest_executions"
    __table_args__ = (Index("ix_autoinvest_exec_user_time", "user_id", "executed_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("aix"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_external_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_asset: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    price: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    fee: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rtk"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------------------
# Trading account (one virtual portfolio per user)
# ---------------------------------------------------------------------------


class TradingAccount(Base, TimestampMixin):
    """A virtual paper-trading account.

    ``initial_capital_php`` is the funding amount in pesos; ``initial_capital``
    is the USDT equivalent at the rate recorded in ``funding_fx_rate``. Both are
    kept so the dashboard can show the peso figure the user actually chose.
    """

    __tablename__ = "trading_accounts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("acct"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="Paper Account")
    base_currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USDT")
    display_currency: Mapped[str] = mapped_column(String(12), nullable=False, default="PHP")

    initial_capital_php: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal("500")
    )
    initial_capital: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    funding_fx_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("58.5"))
    funding_fx_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    cash: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    fees_paid: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    user: Mapped[User] = relationship(back_populates="accounts")
    positions: Mapped[list["Position"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class Position(Base, TimestampMixin):
    __tablename__ = "positions"
    __table_args__ = (UniqueConstraint("account_id", "symbol", name="uq_position_account_symbol"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("pos"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    average_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    fees_paid: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    last_mark: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    account: Mapped[TradingAccount] = relationship(back_populates="positions")


# ---------------------------------------------------------------------------
# Orders, fills, ledger
# ---------------------------------------------------------------------------


class Order(Base, TimestampMixin):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("account_id", "client_order_id", name="uq_order_account_client_id"),
        Index("ix_orders_account_created", "account_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ord"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    client_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(12), nullable=False, default="market")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)

    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    limit_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    filled_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    average_fill_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    fee_paid: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    slippage_paid: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))

    reference_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Fill(Base):
    __tablename__ = "fills"
    __table_args__ = (Index("ix_fills_account_time", "account_id", "filled_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("fil"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    notional: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    fee: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    slippage: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    filled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class LedgerEntry(Base):
    """Append-only cash ledger. ``seq`` is per-account and monotonic."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        UniqueConstraint("account_id", "seq", name="uq_ledger_account_seq"),
        Index("ix_ledger_account_time", "account_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("led"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(24), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    memo: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TradeRecord(Base, TimestampMixin):
    """A closed round-trip, used by the journal and win-rate stats."""

    __tablename__ = "trade_records"
    __table_args__ = (Index("ix_trades_account_closed", "account_id", "closed_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("trd"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    fees: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    return_pct: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class EquitySnapshot(Base):
    """Periodic mark-to-market point, written by the scheduler."""

    __tablename__ = "equity_snapshots"
    __table_args__ = (Index("ix_equity_account_time", "account_id", "as_of"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("eqs"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    cash: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    positions_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    equity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    unrealized_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    fx_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("58.5"))
    equity_php: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# Strategies & backtests
# ---------------------------------------------------------------------------


class Strategy(Base, TimestampMixin):
    __tablename__ = "strategies"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("stg"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, default="sma_crossover")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    symbols: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1h")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BacktestRun(Base, TimestampMixin):
    __tablename__ = "backtest_runs"
    __table_args__ = (Index("ix_backtests_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("btr"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    strategy_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("strategies.id", ondelete="SET NULL"), nullable=True
    )
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    initial_capital: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    final_equity: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    bars_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    equity_curve: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    trades: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    data_quality: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# AI agent
# ---------------------------------------------------------------------------


class AgentRun(Base, TimestampMixin):
    """One agent decision cycle. The agent proposes; the engine disposes."""

    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("run"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    trigger: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    objective: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="deterministic-v1")
    proposals: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    decisions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AgentEvent(Base):
    """Durable event queue for the agent orchestrator.

    States: ``queued`` -> ``processing`` -> ``done`` | ``failed`` | ``dead``.
    ``attempts`` and ``available_at`` implement exponential backoff; a row that
    exceeds ``max_attempts`` moves to ``dead`` rather than retrying forever.
    """

    __tablename__ = "agent_events"
    __table_args__ = (
        Index("ix_agent_events_status_available", "status", "available_at"),
        Index("ix_agent_events_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("evt"))
    user_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    account_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentConfig(Base, TimestampMixin):
    """Per-user agent settings. One row per user."""

    __tablename__ = "agent_configs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("agc"))
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    autonomy_level: Mapped[str] = mapped_column(String(24), nullable=False, default="suggest")
    max_position_pct: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("25"))
    max_daily_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    require_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allowed_symbols: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    kill_switch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------------
# Risk, notifications, audit, integrations
# ---------------------------------------------------------------------------


class RiskEvent(Base):
    __tablename__ = "risk_events"
    __table_args__ = (Index("ix_risk_account_time", "account_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rsk"))
    account_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info", index=True)
    rule: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    observed_value: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    threshold_value: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_time", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ntf"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="system", index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    link: Mapped[str | None] = mapped_column(String(255), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class AuditLog(Base):
    """Hash-chained audit trail.

    ``hash = sha256(prev_hash + canonical_json(payload))``. Any edit to a row
    breaks the chain from that point on, which ``/audit/verify`` detects.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_user_time", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("aud"))
    seq: Mapped[int] = mapped_column(Integer, nullable=False, unique=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 32, not 16. The login path writes "mfa_enrollment_required" (23 chars) and
    # a 16-char column made every sign-in to an MFA-required account fail with
    # StringDataRightTruncation inside record_audit -- a bare HTTP 500 whose own
    # audit row could not be written, because that insert was what failed.
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Integration(Base, TimestampMixin):
    """A connected third-party service.

    Only a ``connection_ref`` is stored - never a token. The actual credential
    lives with the provider (Composio / Open Connect) and is fetched at call
    time by the Tool Gateway.
    """

    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_integration_user_provider"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("int"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(48), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="disconnected")
    connection_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Setting(Base, TimestampMixin):
    """Per-user key/value preferences (theme, risk limits, display currency)."""

    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_setting_user_key"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("set"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)


class MarketDataQuality(Base):
    """Persisted data-quality reports so degradation is auditable over time."""

    __tablename__ = "market_data_quality"
    __table_args__ = (Index("ix_quality_symbol_time", "symbol", "checked_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("mdq"))
    symbol: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    score: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    candle_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gap_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issues: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


# The agent-layer tables live in ``models_agent`` (kept separate so the agent
# layer can be imported without pulling in the whole ORM). Import them here so
# they register on ``Base.metadata``: Alembic's autogenerate and the
# ORM/migration drift test both read that metadata, and a table that exists in
# a migration but not in the metadata is real drift.
from . import models_agent as _models_agent  # noqa: E402,F401

# The read-only Binance / analytics tables live in ``models_analytics`` for the
# same reason: importable on their own, registered here so Alembic and the drift
# test see one coherent metadata.
from . import models_analytics as _models_analytics  # noqa: E402,F401


class McpServer(Base, TimestampMixin):
    """A custom MCP server an AI agent can connect to.

    Modelled on Binance's agent-native MCP server: a named endpoint with a
    transport, a direction and a set of exposed tools. The credential is a
    *reference* (``auth_secret_ref``), never the secret itself — the same rule
    the rest of this codebase follows for provider keys and TOTP secrets.

    ``direction`` is what makes "in and out" explicit:
      * ``inbound``  — an external agent (ChatGPT, Claude, Hermes) calls us;
      * ``outbound`` — our agent calls the remote server.
    """

    __tablename__ = "mcp_servers"
    __table_args__ = (UniqueConstraint("user_id", "slug", name="uq_mcp_user_slug"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("mcp"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    transport: Mapped[str] = mapped_column(String(16), nullable=False, default="http")
    endpoint_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="outbound")
    auth_type: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    auth_secret_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tools: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PersonalToken(Base, TimestampMixin):
    """A developer / personal token for an agent to call this API.

    Only a SHA-256 hash is stored. The plaintext is returned exactly once, at
    creation, and is unrecoverable afterwards — the same rule the invite and
    recovery-code tables follow.

    Scopes are deliberately narrow and cannot include anything that would place
    a live order: the scope catalogue has no such entry.
    """

    __tablename__ = "personal_tokens"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("tok"))
    user_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="personal")
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginActivity(Base, TimestampMixin):
    """One sign-in attempt: successful, failed, or an MFA challenge.

    Recording failures is deliberate — an account owner needs to see someone
    trying passwords, not just the logins that worked.

    ``session_fingerprint`` ties a success to the refresh token it issued, using
    a truncated hash rather than the token itself, so revoking a row here can
    revoke the real session without this table becoming a credential store.
    """

    __tablename__ = "login_activity"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("log"))
    user_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Kept even when no user matched, so a failed attempt is still attributable.
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False, default="success")
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    device: Mapped[str] = mapped_column(String(48), nullable=False, default="Unknown")
    browser: Mapped[str] = mapped_column(String(48), nullable=False, default="Unknown")
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    session_fingerprint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
