"""Pydantic request/response schemas.

Money crosses the API boundary as **strings**, never JSON numbers. A float in
JSON is a binary approximation, and a paper-trading ledger that loses a cent to
float rounding is a ledger nobody trusts.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @field_validator("*", mode="before")
    @classmethod
    def _decimal_to_str(cls, v: Any) -> Any:
        # ORM columns are Numeric/Decimal; every schema field that mirrors one is
        # typed ``str`` so money never crosses the wire as a float.
        if isinstance(v, Decimal):
            return str(v)
        return v


# -- auth -------------------------------------------------------------------


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=120)
    initial_capital_php: Decimal = Field(default=Decimal("500"), gt=0, le=Decimal("1000000"))


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: "UserOut"


class UserOut(ORMModel):
    id: str
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: datetime
    avatar_url: str | None = None


class UserWithPermissions(UserOut):
    permissions: list[str] = Field(default_factory=list)


class ProfileUpdate(BaseModel):
    """Self-service profile edit. Every field is optional; omitted means keep."""

    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    email: EmailStr | None = None
    avatar_url: str | None = Field(default=None, max_length=400_000)

    @field_validator("avatar_url")
    @classmethod
    def _avatar_shape(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if v.startswith("data:image/"):
            # Inline avatars are capped so a request body cannot be used as
            # unbounded storage. 400 KB of base64 is roughly a 300 KB image.
            if len(v) > 400_000:
                raise ValueError("avatar image is too large (max ~300 KB)")
            return v
        if not v.startswith("https://"):
            raise ValueError("avatar_url must be an https URL or a data:image URI")
        return v


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _not_trivial(cls, v: str) -> str:
        if v.strip() != v:
            raise ValueError("password must not start or end with whitespace")
        if v.lower() in {"password1234", "123456789012", "qwertyuiop12"}:
            raise ValueError("password is too common")
        return v


# -- market -----------------------------------------------------------------


class TickerOut(BaseModel):
    symbol: str
    display_symbol: str
    last_price: str
    price_change: str
    price_change_percent: str
    high_24h: str
    low_24h: str
    volume_24h: str
    quote_volume_24h: str
    source: str
    received_at: datetime


class CandleOut(BaseModel):
    open_time: datetime
    close_time: datetime
    open: str
    high: str
    low: str
    close: str
    volume: str
    is_closed: bool


class FeedStatusOut(BaseModel):
    level: str
    rest_healthy: bool
    ws_connected: bool
    last_tick_at: datetime | None
    last_rest_at: datetime | None
    reconnect_attempts: int
    rate_limit_remaining: int
    consecutive_failures: int
    message: str


class MarketOverviewOut(BaseModel):
    tickers: list[TickerOut]
    status: FeedStatusOut
    fx: dict[str, Any]
    server_time: datetime
    trading_mode: str = "paper"


class QualityOut(BaseModel):
    symbol: str
    interval: str
    score: str
    passed: bool
    candle_count: int
    expected_count: int
    gap_count: int
    duplicate_count: int
    invalid_ohlc_count: int
    outlier_count: int
    issues: list[str]
    checked_at: datetime


# -- portfolio --------------------------------------------------------------


class PositionOut(ORMModel):
    symbol: str
    quantity: str
    average_cost: str
    realized_pnl: str
    fees_paid: str
    last_mark: str
    opened_at: datetime | None


class PortfolioOut(BaseModel):
    account_id: str
    name: str
    base_currency: str
    display_currency: str
    cash: str
    positions_value: str
    equity: str
    equity_php: str
    initial_capital: str
    initial_capital_php: str
    realized_pnl: str
    unrealized_pnl: str
    fees_paid: str
    total_return_pct: str
    fx_rate: str
    fx_observed_at: datetime
    fx_is_live: bool
    positions: list[PositionOut]
    as_of: datetime
    trading_mode: str = "paper"


class MarketOrderAmount(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal | None = Field(default=None, gt=0)
    quote_budget: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=2)
    order_type: Literal["market", "limit"] = "market"
    limit_price: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_amount(self):
        if (self.quantity is None) == (self.quote_budget is None):
            raise ValueError("Provide exactly one quantity or USDT budget")
        if self.quote_budget is not None and (
            self.side != "buy" or self.order_type != "market"
            or self.limit_price is not None or not self.symbol.upper().endswith("USDT")
        ):
            raise ValueError("USDT budgets are supported for market buys of USDT pairs")
        return self


class OrderCreate(MarketOrderAmount):
    client_order_id: str | None = Field(default=None, max_length=64)
    strategy_id: str | None = None

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class SwapCreate(BaseModel):
    from_asset: str = Field(min_length=1, max_length=12)
    to_asset: str = Field(min_length=1, max_length=12)
    quantity: Decimal = Field(gt=0)
    client_order_id: str | None = Field(default=None, max_length=64)

    @field_validator("from_asset", "to_asset")
    @classmethod
    def _upper_asset(cls, v: str) -> str:
        return v.strip().upper()


class OrderOut(ORMModel):
    id: str
    client_order_id: str
    symbol: str
    side: str
    order_type: str
    status: str
    quantity: str
    limit_price: str | None
    filled_quantity: str
    average_fill_price: str
    fee_paid: str
    slippage_paid: str
    reject_reason: str | None
    source: str
    created_at: datetime
    trading_mode: str = "paper"


class FillOut(ORMModel):
    id: str
    symbol: str
    side: str
    quantity: str
    price: str
    notional: str
    fee: str
    slippage: str
    filled_at: datetime
    trading_mode: str = "paper"


class LedgerEntryOut(ORMModel):
    seq: int
    entry_type: str
    amount: str
    balance_after: str
    symbol: str | None
    quantity: str | None
    memo: str
    created_at: datetime


class CostPreviewRequest(MarketOrderAmount):
    pass


class CostPreviewOut(BaseModel):
    quantity: str
    reference_price: str
    fill_price: str
    slippage_per_unit: str
    slippage_total: str
    fee: str
    notional: str
    total_cost: str
    trading_mode: str = "paper"


# -- strategies & backtests -------------------------------------------------


class StrategyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["sma_crossover", "momentum", "buy_and_hold"] = "sma_crossover"
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    symbols: list[str] = Field(default_factory=list)
    interval: str = "1h"


class StrategyOut(ORMModel):
    id: str
    name: str
    kind: str
    description: str
    params: dict[str, Any]
    symbols: list[str]
    interval: str
    is_active: bool
    created_at: datetime


class BacktestRequest(BaseModel):
    symbol: str
    interval: str = "1h"
    strategy_id: str | None = None
    kind: Literal["sma_crossover", "momentum", "buy_and_hold"] = "sma_crossover"
    params: dict[str, Any] = Field(default_factory=dict)
    bars: int = Field(default=500, ge=50, le=1000)
    initial_capital: Decimal | None = None


class BacktestOut(ORMModel):
    id: str
    symbol: str
    interval: str
    status: str
    initial_capital: str
    final_equity: str
    bars_processed: int
    metrics: dict[str, Any]
    equity_curve: list[dict[str, Any]]
    trades: list[dict[str, Any]]
    data_quality: dict[str, Any]
    error: str | None
    created_at: datetime


# -- agent ------------------------------------------------------------------


class AgentConfigOut(ORMModel):
    enabled: bool
    autonomy_level: str
    max_position_pct: str
    max_daily_trades: int
    require_approval: bool
    allowed_symbols: list[str]
    kill_switch: bool
    last_run_at: datetime | None


class AgentConfigUpdate(BaseModel):
    enabled: bool | None = None
    autonomy_level: Literal["suggest", "auto", "paused"] | None = None
    max_position_pct: Decimal | None = Field(default=None, gt=0, le=100)
    max_daily_trades: int | None = Field(default=None, ge=0, le=1000)
    require_approval: bool | None = None
    allowed_symbols: list[str] | None = None
    kill_switch: bool | None = None


class AgentRunOut(ORMModel):
    id: str
    status: str
    trigger: str
    objective: str
    model: str
    proposals: list[dict[str, Any]]
    decisions: list[dict[str, Any]]
    reasoning: str
    tokens_used: int
    cost_usd: str
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    trading_mode: str = "paper"


class AgentEventOut(ORMModel):
    id: str
    event_type: str
    status: str
    priority: int
    attempts: int
    max_attempts: int
    last_error: str | None
    available_at: datetime
    created_at: datetime


# -- risk -------------------------------------------------------------------


class RiskEventOut(ORMModel):
    id: str
    severity: str
    rule: str
    message: str
    observed_value: str | None
    threshold_value: str | None
    acknowledged: bool
    created_at: datetime


class RiskSummaryOut(BaseModel):
    checks: list[dict[str, Any]]
    open_events: int
    critical_events: int
    limits: dict[str, str]
    as_of: datetime


# -- journal / analytics ----------------------------------------------------


class TradeOut(ORMModel):
    id: str
    symbol: str
    side: str
    quantity: str
    entry_price: str
    exit_price: str
    realized_pnl: str
    fees: str
    return_pct: str
    opened_at: datetime
    closed_at: datetime
    notes: str
    tags: list[str]
    trading_mode: str = "paper"


class TradeNoteUpdate(BaseModel):
    notes: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list)


class EquityPointOut(BaseModel):
    as_of: datetime
    equity: str
    equity_php: str
    cash: str
    positions_value: str


class AnalyticsOut(BaseModel):
    metrics: dict[str, Any]
    equity_curve: list[EquityPointOut]
    allocation: list[dict[str, Any]]
    period_start: datetime | None
    period_end: datetime | None
    trading_mode: str = "paper"


# -- notifications / settings / integrations --------------------------------


class NotificationOut(ORMModel):
    id: str
    category: str
    severity: str
    title: str
    body: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class SettingOut(ORMModel):
    key: str
    value: Any


class SettingUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    value: Any


class IntegrationOut(ORMModel):
    id: str
    provider: str
    display_name: str
    status: str
    scopes: list[str]
    enabled: bool
    last_sync_at: datetime | None
    last_error: str | None
    #: Present only while a connector is at ``pending_oauth``: the URL the user
    #: must visit to finish the handshake. Never a credential.
    authorize_url: str | None = None


class IntegrationUpdate(BaseModel):
    enabled: bool | None = None
    display_name: str | None = None


# -- health / audit ---------------------------------------------------------


class HealthOut(BaseModel):
    status: str
    version: str
    environment: str
    database: dict[str, Any]
    market_data: dict[str, Any]
    fx: dict[str, Any] = {}
    scheduler: dict[str, Any]
    agent_queue: dict[str, Any]
    uptime_seconds: float
    trading_mode: str = "paper"


class AuditOut(ORMModel):
    seq: int
    actor: str
    action: str
    resource_type: str
    resource_id: str | None
    outcome: str
    detail: dict[str, Any]
    hash: str
    created_at: datetime


TokenResponse.model_rebuild()


# -- AI providers -----------------------------------------------------------


class AIProviderCreate(BaseModel):
    provider: Literal["openai", "anthropic", "openrouter", "openai_compatible"]
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str = Field(min_length=8, max_length=500)
    model_list: list[str] = Field(default_factory=list)
    enabled: bool = True
    is_default: bool = False

    @field_validator("base_url")
    @classmethod
    def _http_only(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not v.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        return v.rstrip("/")


class AIProviderUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)
    model_list: list[str] | None = None
    enabled: bool | None = None
    is_default: bool | None = None


class AIProviderRotate(BaseModel):
    api_key: str = Field(min_length=8, max_length=500)


class AIProviderOut(ORMModel):
    """The public shape of a provider. There is no plaintext key field."""

    id: str
    provider: str
    display_name: str
    base_url: str
    api_key_secret_ref: str | None
    api_key_masked: str | None
    api_key_fingerprint: str | None
    has_key: bool = False
    model_list: list[str]
    enabled: bool
    is_default: bool
    revoked_at: datetime | None
    last_tested_at: datetime | None
    last_test_ok: bool | None
    last_test_error: str | None
    created_at: datetime


class AIProviderTestOut(BaseModel):
    ok: bool
    status_code: int | None
    model_count: int
    models: list[str]
    error: str | None
    latency_ms: int
    tested_at: datetime


class AIProviderCatalogEntry(BaseModel):
    provider: str
    display_name: str
    base_url: str
    default_models: list[str]
    docs: str


# -- OAuth ------------------------------------------------------------------


class OAuthProviderOut(BaseModel):
    provider: str
    display_name: str
    configured: bool
    authorize_url: str | None = None


class OAuthAuthorizeOut(BaseModel):
    provider: str
    authorize_url: str
    state: str
    code_challenge: str
    code_challenge_method: str = "S256"


class OAuthCallbackIn(BaseModel):
    provider: Literal["google", "github", "auth0"]
    code: str = Field(min_length=1, max_length=2000)
    state: str = Field(min_length=1, max_length=200)


class OAuthIdentityOut(ORMModel):
    id: str
    provider: str
    provider_email: str | None
    linked_at: datetime
    last_used_at: datetime | None


# -- MFA --------------------------------------------------------------------


class MFAStatusOut(BaseModel):
    enrolled: bool
    required: bool
    enrolled_at: datetime | None
    recovery_codes_remaining: int
    role: str


class MFAEnrollOut(BaseModel):
    secret: str
    provisioning_uri: str
    issuer: str
    digits: int
    period_seconds: int


class MFAVerifyIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class MFAEnrollConfirmOut(BaseModel):
    enrolled: bool
    recovery_codes: list[str]
    message: str


class MFADisableIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class MFAChallengeIn(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=20)


class MFARequiredOut(BaseModel):
    """Returned by /auth/login when a second factor is still needed."""

    mfa_required: bool = True
    mfa_token: str
    enrollment_required: bool = False
    detail: str


# -- invites / password reset ----------------------------------------------


class InviteCreateIn(BaseModel):
    email: EmailStr
    purpose: Literal["admin_invite", "password_reset"] = "admin_invite"


class InviteCreateOut(BaseModel):
    id: str
    email: str
    purpose: str
    expires_at: datetime
    # The plaintext token is returned exactly once, to the admin who created it,
    # so it can be delivered out of band. Only its hash is stored.
    token: str
    delivery: str


class InviteRedeemIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    password: str = Field(min_length=12, max_length=128)


class InviteRedeemOut(BaseModel):
    email: str
    password_set: bool
    mfa_enrollment_required: bool
    message: str


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


# -- Binance Earn analytics (read-only) ------------------------------------


class EarnBalanceOut(BaseModel):
    asset: str
    product: str
    quantity: str
    apr_pct: str
    accrued_earnings: str
    value_usdt: str
    value_php: str
    as_of: datetime


class AutoInvestPlanOut(BaseModel):
    external_id: str
    source_asset: str
    target_asset: str
    amount_per_cycle: str
    frequency: str
    status: str
    created_at: datetime


class AutoInvestExecutionOut(BaseModel):
    plan_external_id: str
    target_asset: str
    amount: str
    price: str
    quantity: str
    fee: str
    executed_at: datetime


class EarnAnalyticsOut(BaseModel):
    """Everything on this payload is a read-only observation."""

    read_only: bool = True
    can_trade: bool = False
    can_withdraw: bool = False
    balances: list[EarnBalanceOut]
    plans: list[AutoInvestPlanOut]
    executions: list[AutoInvestExecutionOut]
    totals: dict[str, str]
    fees: dict[str, str]
    earnings: dict[str, str]
    pnl: dict[str, str]
    fx_rate: str
    as_of: datetime
    data_source: str
    notice: str
