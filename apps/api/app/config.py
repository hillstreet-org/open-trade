"""Application configuration.

Every setting has a safe default so the API boots with zero configuration in
development. Production overrides come from the environment; secrets are never
committed.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPEN_TRADE_", env_file=".env", extra="ignore"
    )

    # -- identity ----------------------------------------------------------
    app_name: str = "Open Trade"
    environment: str = "development"
    debug: bool = True
    api_prefix: str = "/api/v1"

    # -- database ----------------------------------------------------------
    # SQLite by default so the API runs with no infrastructure; Postgres in
    # production via OPEN_TRADE_DATABASE_URL.
    database_url: str = "sqlite+pysqlite:///./open_trade.db"
    # Postgres schema to pin the connection to. InsForge hosts the Open Trade
    # tables in a dedicated schema on the shared instance so they never collide
    # with InsForge's own auth/platform tables in ``public``.
    db_schema: str | None = None
    db_echo: bool = False
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # -- auth --------------------------------------------------------------
    jwt_secret: str = "dev-only-insecure-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60 * 12
    refresh_token_ttl_days: int = 14
    allow_registration: bool = True

    # -- simulation --------------------------------------------------------
    initial_capital_php: float = 500.0
    base_currency: str = "USDT"
    display_currency: str = "PHP"
    fee_taker_bps: float = 10.0
    fee_maker_bps: float = 0.0
    slippage_base_bps: float = 2.0
    slippage_impact_coefficient: float = 15.0
    slippage_max_bps: float = 150.0

    # -- market data -------------------------------------------------------
    tracked_symbols: list[str] = Field(default_factory=lambda: ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    market_rest_base_url: str = "https://api.binance.com"
    market_ws_base_url: str = "wss://stream.binance.com:9443/stream"
    market_enable_ws: bool = True
    market_rate_limit_weight_per_minute: int = 3000

    # -- fx ----------------------------------------------------------------
    fx_php_per_usdt: float = 58.50
    fx_provider: str = "static"  # static | exchangerate
    fx_max_age_seconds: float = 300.0

    # -- scheduler ---------------------------------------------------------
    scheduler_enabled: bool = True
    scheduler_tick_seconds: int = 30
    scheduler_snapshot_interval_seconds: int = 300
    scheduler_risk_interval_seconds: int = 60

    # -- agent -------------------------------------------------------------
    agent_max_concurrent_runs: int = 2
    agent_event_retention_days: int = 30
    agent_require_approval: bool = True
    # Hard ceiling on one decision cycle. A cycle that exceeds it is marked
    # ``timeout`` with a finished_at and an error, never left ``running``.
    agent_run_timeout_seconds: float = 120.0
    # A single market read (price or candles) must not hang the whole cycle.
    agent_market_read_timeout_seconds: float = 10.0
    # A run still ``running`` after this long is presumed orphaned (process
    # killed mid-cycle) and is reaped by the scheduler.
    agent_run_stale_after_seconds: float = 300.0

    # -- risk --------------------------------------------------------------
    risk_max_position_pct: float = 40.0
    risk_max_daily_loss_pct: float = 10.0
    risk_max_drawdown_pct: float = 25.0
    risk_max_open_positions: int = 3

    # -- storage -----------------------------------------------------------
    state_dir: Path = Path("./var/state")
    # When set, a relative SQLite path is anchored here so the migration step
    # and the app process always open the same file regardless of CWD.
    sqlite_dir: Path | None = None
    log_level: str = "INFO"

    # -- object storage (Cloudflare R2, S3-compatible) ---------------------
    # Used for exports, backtest artefacts and journal attachments. Left unset
    # the app runs without object storage rather than failing to boot.
    r2_endpoint: str | None = None
    r2_bucket: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = None
    r2_region: str = "auto"

    @property
    def object_storage_configured(self) -> bool:
        return bool(
            self.r2_endpoint
            and self.r2_bucket
            and self.r2_access_key_id
            and self.r2_secret_access_key
        )

    # -- http / edge -------------------------------------------------------
    # Comma-separated list. Empty means "development defaults only".
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    # Number of trusted reverse proxies in front of the app. Only when > 0 is
    # X-Forwarded-For honoured for client identity (rate limiting, audit).
    trusted_proxy_count: int = 0
    docs_enabled: bool | None = None  # None -> enabled only outside production

    # -- rate limiting -----------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = 120
    rate_limit_burst: int = 40
    # Stricter bucket for credential endpoints, keyed by client IP.
    rate_limit_auth_requests_per_minute: int = 10

    # -- observability -----------------------------------------------------
    sentry_dsn: str | None = None
    sentry_traces_sample_rate: float = 0.0
    sentry_release: str | None = None

    # -- integrations ------------------------------------------------------
    composio_api_key: str | None = None
    open_connect_client_id: str | None = None
    open_connect_client_secret: str | None = None

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def docs_visible(self) -> bool:
        """Interactive docs are a development affordance, not a production one."""
        if self.docs_enabled is not None:
            return self.docs_enabled
        return not self.is_production

    def validate_for_runtime(self) -> list[str]:
        """Return configuration problems that must block a production boot.

        Called at startup so a misconfigured deployment fails loudly instead of
        running with a development secret.
        """
        problems: list[str] = []
        if self.is_production:
            if self.jwt_secret == "dev-only-insecure-secret-change-me":
                problems.append("OPEN_TRADE_JWT_SECRET is still the development default")
            if len(self.jwt_secret) < 32:
                problems.append("OPEN_TRADE_JWT_SECRET must be at least 32 characters")
            if self.debug:
                problems.append("OPEN_TRADE_DEBUG must be false in production")
            if not self.cors_origins:
                problems.append("OPEN_TRADE_CORS_ORIGINS must list the frontend origin")
            if any(o.strip() == "*" for o in self.cors_origins):
                problems.append("OPEN_TRADE_CORS_ORIGINS must not contain a wildcard")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
