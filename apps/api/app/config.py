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

    # -- paper trading -----------------------------------------------------
    # The trading mode this build reports on /health. There is no
    # live-execution path in this codebase, so the only value the engine can
    # honour is "paper"; the field exists so the mode is *stated* from
    # configuration rather than hardcoded at the call site, and so a deployment
    # that sets anything else is caught by the config-drift gate in
    # .github/workflows/maintenance.yml instead of silently reporting "paper".
    trading_mode: str = "paper"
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
    # "live" quotes PHP per USDT from public endpoints and refreshes itself;
    # "static" pins fx_php_per_usdt (tests / air-gapped deployments).
    fx_provider: str = "live"  # live | static
    fx_max_age_seconds: float = 300.0
    # How often the background task re-quotes. 0 disables the background refresh
    # (each request then refreshes on demand).
    fx_refresh_interval_seconds: float = 60.0
    fx_timeout_seconds: float = 8.0

    # -- scheduler ---------------------------------------------------------
    scheduler_enabled: bool = True
    scheduler_tick_seconds: int = 30
    scheduler_snapshot_interval_seconds: int = 300
    scheduler_risk_interval_seconds: int = 60
    # Automated paper trading. This is a paper-trading loop: it places orders on
    # the in-memory paper book only. There is no live-trading switch anywhere in
    # this codebase, and no setting can create one.
    auto_trade_enabled: bool = True
    auto_trade_default_interval_seconds: int = 900

    # -- read-only analytics jobs ------------------------------------------
    # Separate switch from ``scheduler_enabled``: the ingestion/analytics jobs
    # must be independently disableable (tests, a read-only replica, a
    # maintenance window) without touching the trading scheduler.
    analytics_jobs_enabled: bool = True
    analytics_jobs_tick_seconds: int = 15
    analytics_jobs_symbols: str = "BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT"
    analytics_jobs_intervals: str = "1m,1h,1d"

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
    # Composio project key (``ak_...`` / ``ck_...``). This is the credential the
    # v3 API authenticates with.
    composio_api_key: str | None = None
    # Composio organisation key (``oak_...``). Only used when no project key is
    # set: Composio rejects a request that carries both auth modes at once.
    composio_org_api_key: str | None = None
    open_connect_client_id: str | None = None
    open_connect_client_secret: str | None = None

    # -- external market-data providers ------------------------------------
    # Read-only price sources used as an independent cross-check and fallback
    # for the Binance public feed. Neither can place an order or move funds.
    # Unset means the provider is simply disabled; it is never faked.
    coinmarketcap_api_key: str | None = None
    coingecko_api_key: str | None = None

    # -- agent layer (providers / knowledge / memory / skills / tools) ------
    # Sampling temperature for the narrator. Zero by default: a trading
    # narrative should be reproducible, not creative.
    agent_temperature: float = 0.0
    agent_max_tokens: int = 900
    # Per-call ceiling on a provider request. Shorter than the whole-cycle
    # budget so one slow vendor cannot consume the entire run.
    agent_provider_timeout_seconds: float = 45.0
    # How many retrieved passages / memories / skills are injected per run.
    agent_knowledge_limit: int = 4
    agent_memory_limit: int = 3
    agent_skill_limit: int = 2
    # When true, a provider outage degrades the run to the deterministic
    # narrator instead of failing it. Production wants true.
    agent_degrade_on_provider_error: bool = True
    # Public base URL, used to build absolute links in agent output.
    public_base_url: str = "http://localhost:3000"

    # -- secrets at rest ---------------------------------------------------
    # Application key used to encrypt provider API keys and TOTP secrets before
    # they touch the database. Required in production; in development a key is
    # derived from the JWT secret so the app still boots with zero config.
    secrets_key: str | None = None

    # -- OAuth (authorization-code + PKCE) ---------------------------------
    # One block per provider. A provider is only offered on the login page when
    # both its client id and its redirect URI are configured.
    oauth_google_client_id: str | None = None
    oauth_google_client_secret: str | None = None
    oauth_google_authorize_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    oauth_google_token_url: str = "https://oauth2.googleapis.com/token"
    oauth_google_userinfo_url: str = "https://openidconnect.googleapis.com/v1/userinfo"
    oauth_google_scopes: str = "openid email profile"

    oauth_github_client_id: str | None = None
    oauth_github_client_secret: str | None = None
    oauth_github_authorize_url: str = "https://github.com/login/oauth/authorize"
    oauth_github_token_url: str = "https://github.com/login/oauth/access_token"
    oauth_github_userinfo_url: str = "https://api.github.com/user"
    oauth_github_scopes: str = "read:user user:email"

    oauth_auth0_issuer: str | None = None
    oauth_auth0_client_id: str | None = None
    oauth_auth0_client_secret: str | None = None

    # Where the browser is sent back to after a successful OAuth callback.
    oauth_redirect_uri: str = "http://localhost:3000/login"
    # How long an authorization request (state + PKCE verifier) stays valid.
    oauth_state_ttl_seconds: int = 600

    # -- MFA ---------------------------------------------------------------
    # Whether a password login must be completed with a second factor.
    #
    # Off by default: the owner has not enrolled an authenticator yet, so a
    # challenge at sign-in would leave every account at a prompt nobody can
    # answer. Enrollment, /mfa/verify, recovery codes and /mfa/disable all keep
    # working while this is off -- only the login-time challenge is skipped.
    # Set OPEN_TRADE_MFA_LOGIN_CHALLENGE_ENABLED=true to require the code again.
    mfa_login_challenge_enabled: bool = False
    totp_issuer: str = "Open Trade"
    totp_digits: int = 6
    totp_interval_seconds: int = 30
    # A code is accepted one step either side of now, to tolerate clock drift.
    totp_valid_window: int = 1
    recovery_code_count: int = 10

    # -- invites -----------------------------------------------------------
    invite_ttl_hours: int = 72

    # -- Binance Earn analytics (read-only) --------------------------------
    # Public market data only. There is deliberately no API key, no secret and
    # no signed-endpoint setting here: this integration cannot place an order
    # or move funds because it has no credential to do so with.
    binance_earn_base_url: str = "https://api.binance.com"
    binance_earn_timeout_seconds: float = 10.0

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
            if not self.secrets_key:
                problems.append(
                    "OPEN_TRADE_SECRETS_KEY must be set in production so provider keys "
                    "and TOTP secrets are encrypted with a key that is not derived from "
                    "the JWT secret"
                )
            # OAuth sign-in is only usable if the redirect URI is a real public
            # URL. Left at the localhost default in production, every provider
            # answers "redirect_uri_mismatch" and the login page looks broken
            # with no explanation. Fail the boot instead.
            if (self.oauth_google_client_id or self.oauth_auth0_client_id) and not (
                self.oauth_redirect_uri.startswith("https://")
                and "localhost" not in self.oauth_redirect_uri
            ):
                problems.append(
                    "OPEN_TRADE_OAUTH_REDIRECT_URI must use the public HTTPS dashboard URL"
                )
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
