"""Pydantic request/response schemas.

Money crosses the API boundary as **strings**, never JSON numbers. A float in
JSON is a binary approximation, and a paper-trading ledger that loses a cent to
float rounding is a ledger nobody trusts.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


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


class UserWithPermissions(UserOut):
    permissions: list[str] = Field(default_factory=list)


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
    simulated: bool = True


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
    simulated: bool = True


class OrderCreate(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal = Field(gt=0)
    order_type: Literal["market", "limit"] = "market"
    limit_price: Decimal | None = Field(default=None, gt=0)
    client_order_id: str | None = Field(default=None, max_length=64)
    strategy_id: str | None = None

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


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
    simulated: bool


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
    simulated: bool


class LedgerEntryOut(ORMModel):
    seq: int
    entry_type: str
    amount: str
    balance_after: str
    symbol: str | None
    quantity: str | None
    memo: str
    created_at: datetime


class CostPreviewRequest(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal = Field(gt=0)
    order_type: Literal["market", "limit"] = "market"
    limit_price: Decimal | None = None


class CostPreviewOut(BaseModel):
    reference_price: str
    fill_price: str
    slippage_per_unit: str
    slippage_total: str
    fee: str
    notional: str
    total_cost: str
    simulated: bool = True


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
    simulated: bool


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
    simulated: bool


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
    simulated: bool = True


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
    simulated: bool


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
    simulated: bool = True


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
    scheduler: dict[str, Any]
    agent_queue: dict[str, Any]
    uptime_seconds: float
    simulated: bool = True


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
