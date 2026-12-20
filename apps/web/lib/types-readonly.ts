// Types for the read-only Binance integration & analytics surface.
// Shapes mirror the FastAPI responses in apps/api/app/routers/binance_readonly.py
// and apps/api/app/services/analytics.py exactly.

export interface ReadOnlyFlags {
  read_only: boolean;
  can_trade: boolean;
  can_withdraw: boolean;
}

export interface MarketDataHealth {
  status: "healthy" | "degraded" | "stale" | "offline";
  reachable: boolean;
  rest_base: string;
  ws_base: string;
  credentials_required: boolean;
  last_success_at: string | null;
  last_attempt_at: string | null;
  consecutive_failures: number;
  requests: number;
  rate_limit_waits: number;
  retries: number;
  errors: number;
  read_only: boolean;
}

export interface MarketPrice {
  symbol: string;
  price: string;
  change_pct_24h: string;
  high_24h: string;
  low_24h: string;
  volume_24h: string;
}

export interface MarketPricesResponse {
  symbols: string[];
  prices: MarketPrice[];
  source: string;
  endpoint: string;
  read_only: boolean;
}

export interface Candle {
  open_time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  is_closed: boolean;
  source: string;
}

export interface CandlesResponse {
  symbol: string;
  interval: string;
  count: number;
  candles: Candle[];
  metrics_incomplete: boolean;
  incomplete_reason: string;
  read_only: boolean;
}

export interface FreshnessReport {
  symbol: string;
  interval: string;
  status: "fresh" | "stale" | "missing";
  last_open_time: string | null;
  age_seconds: number | null;
  limit_seconds: number;
  detail: string;
}

export interface CoverageResponse {
  series: {
    symbol: string;
    interval: string;
    candle_count: number;
    first_open_time: string | null;
    last_open_time: string | null;
    freshness: FreshnessReport;
  }[];
  series_count: number;
  source: string;
  read_only: boolean;
}

export interface FreshnessResponse {
  reports: FreshnessReport[];
  stale_count: number;
  read_only: boolean;
}

export interface BinanceCategory {
  category: string;
  available: boolean;
  source: string;
  endpoint: string | null;
  requires_credentials: boolean;
  note?: string;
}

export interface BinanceStatus {
  connected: boolean;
  credential_configured: boolean;
  credential_required: boolean;
  rest_base: string;
  ws_base: string;
  categories: BinanceCategory[];
  last_sync_by_job: Record<
    string,
    {
      job_id: string;
      status: string;
      started_at: string | null;
      finished_at: string | null;
      rows_written: number;
      last_error: string | null;
    }
  >;
  open_errors: number;
  candle_rows: number;
  source: string;
  read_only: boolean;
}

export interface SyncJob {
  id: string;
  job_name: string;
  status: string;
  attempt: number;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  rows_read: number;
  rows_written: number;
  rows_skipped: number;
  last_error: string | null;
}

export interface SyncJobsResponse {
  jobs: SyncJob[];
  count: number;
  read_only: boolean;
}

export interface SyncError {
  id: string;
  job_name: string;
  category: string;
  severity: string;
  message: string;
  retryable: boolean;
  occurred_at: string;
}

export interface SyncErrorsResponse {
  errors: SyncError[];
  count: number;
  read_only: boolean;
}

export interface PortfolioReport {
  currency: string;
  period: { start: string; end: string };
  total_value: string;
  opening_value: string | null;
  net_change: string | null;
  realized_pnl: string | null;
  unrealized_pnl: string | null;
  fees_paid: string;
  rewards_earned: string;
  net_deposits: string;
  deposits: string;
  withdrawals: string;
  holdings: {
    asset: string;
    quantity: string;
    value: string;
    price: string | null;
    data_origin: string;
    observed_at: string | null;
  }[];
  metrics_incomplete: boolean;
  incomplete_reason: string;
  data_origin: string;
  read_only: boolean;
  can_trade: boolean;
  can_withdraw: boolean;
  source: string;
}

export interface PortfolioHistory {
  currency: string;
  days: number;
  points: { at: string; value: string; data_origin: string }[];
  point_count: number;
  metrics_incomplete: boolean;
  incomplete_reason: string;
  read_only: boolean;
}

export interface EarningsReport {
  period: { start: string; end: string };
  period_total_usdt: string;
  lifetime_total_usdt: string;
  reward_count: number;
  lifetime_reward_count: number;
  by_product: { product: string; value_usdt: string }[];
  by_asset: { asset: string; value_usdt: string }[];
  daily: { date: string; value_usdt: string }[];
  monthly: { month: string; value_usdt: string }[];
  products: {
    product: string;
    asset: string;
    total_usdt: string;
    first_reward_at: string | null;
    last_reward_at: string | null;
    maturity_at: string | null;
    status: string;
  }[];
  metrics_incomplete: boolean;
  incomplete_reason: string;
  data_origin: string;
  read_only: boolean;
  can_trade: boolean;
  can_withdraw: boolean;
}

export interface BotReport {
  days: number;
  bots: {
    bot_ref: string;
    net_pnl: string;
    fees: string;
    runtime_hours: string | null;
    allocation_usdt: string | null;
    max_drawdown: string | null;
    drawdown_supported: boolean;
    periods: number;
    last_period_end: string | null;
  }[];
  bot_count: number;
  total_net_pnl: string;
  metrics_incomplete: boolean;
  incomplete_reason: string;
  data_origin: string;
  label: string;
  read_only: boolean;
  can_trade: boolean;
}

export interface MarginReport {
  days: number;
  liabilities: {
    asset: string;
    borrowed_quantity: string;
    interest_accrued: string;
    liability_value_usdt: string;
    observed_at: string;
  }[];
  total_liability_usdt: string;
  total_interest_accrued: string;
  exposure_history: { at: string; liability_value_usdt: string }[];
  metrics_incomplete: boolean;
  incomplete_reason: string;
  data_origin: string;
  read_only: boolean;
  can_trade: boolean;
  can_borrow: boolean;
  note: string;
}

export interface ReconciliationReport {
  period: { start: string; end: string };
  opening_value: string | null;
  closing_value: string | null;
  net_change: string | null;
  realized_gain: string | null;
  unrealized_change: string | null;
  interest: string | null;
  rewards: string;
  trading_fees: string;
  borrowing_cost: string;
  deposits: string;
  withdrawals: string;
  transfers: string;
  residual: string | null;
  tolerance: string;
  status: "matched" | "within_tolerance" | "mismatched" | "incomplete";
  findings: { code: string; severity: string; message: string }[];
  metrics_incomplete: boolean;
  incomplete_reason: string;
  data_origin: string;
  read_only: boolean;
}

export interface ReconciliationHistory {
  results: {
    id: string;
    period_start: string;
    period_end: string;
    status: string;
    net_change: string | null;
    residual: string | null;
    metrics_incomplete: boolean;
    incomplete_reason: string;
    findings: { code: string; severity: string; message: string }[];
  }[];
  count: number;
  read_only: boolean;
}

export interface AnalyticsAgent {
  name: string;
  description: string;
  actions: string[];
  transactional: boolean;
}

export interface AnalyticsAgentsResponse {
  agents: AnalyticsAgent[];
  count: number;
  note: string;
  read_only: boolean;
}

export interface AnalyticsAgentRun {
  agent: string;
  status: string;
  findings: { code: string; severity: string; message: string; recommendation?: string }[];
  summary: string;
  read_only: boolean;
  ran_at: string;
}

export interface IntegrationAudit {
  entries: {
    id: string;
    provider: string;
    integration: string;
    requested_action: string;
    endpoint: string | null;
    outcome: string;
    credentials_used: boolean;
    rows_affected: number;
    latency_ms: number | null;
    created_at: string;
  }[];
  count: number;
  credentials_used_any: boolean;
  read_only: boolean;
}

export interface IntegrationCapabilities {
  can_read_public_market_data: boolean;
  can_read_account_data: boolean;
  can_place_orders: boolean;
  can_transfer: boolean;
  can_withdraw: boolean;
  can_subscribe_products: boolean;
  can_use_leverage: boolean;
  holds_exchange_credentials: boolean;
  paper_trading_only: boolean;
  write_routes: number;
  read_only: boolean;
}

/** A custom MCP server an agent can connect to (inbound) or call (outbound). */
export interface McpServer {
  id: string;
  slug: string;
  display_name: string;
  description: string | null;
  transport: "http" | "sse" | "stdio";
  endpoint_url: string | null;
  direction: "inbound" | "outbound";
  auth_type: string;
  has_credential: boolean;
  tools: string[];
  enabled: boolean;
  last_status: string | null;
  last_checked_at: string | null;
  last_error: string | null;
}

export interface McpTemplate {
  id: string;
  label: string;
  description: string;
  direction: "inbound" | "outbound";
  scopes: string[];
  tools: string[];
}

export interface TokenScope {
  id: string;
  label: string;
  description: string;
  /** True for the "all in" scope that grants every role permission. */
  full_access?: boolean;
}

export interface TokenScopeResponse {
  scopes: TokenScope[];
  /** The account's role — what an admin token is bounded by. */
  account_role?: string;
  account_permissions?: string[];
  /** Exactly what the admin scope would grant this account. */
  admin_grants?: string[];
  excluded: string[];
  note: string;
}

export interface PersonalToken {
  id: string;
  name: string;
  kind: "personal" | "developer" | "mcp";
  prefix: string;
  scopes: string[];
  created_at: string | null;
  last_used_at: string | null;
  expires_at: string | null;
  revoked: boolean;
  active: boolean;
}

/** Returned once at creation — the plaintext is never retrievable again. */
export interface CreatedToken {
  id: string;
  name: string;
  kind: string;
  scopes: string[];
  token: string;
  expires_at: string | null;
  warning: string;
}

/** One sign-in attempt, successful or failed. */
export interface LoginActivityEntry {
  id: string;
  created_at: string | null;
  outcome: "success" | "failure" | "mfa_challenge" | "blocked" | string;
  device: string;
  browser: string;
  location: string | null;
  ip_address: string | null;
  is_current: boolean;
  detail: string | null;
}

/** A live session, tied to a refresh token that can still be exchanged. */
export interface LoginSession {
  id: string;
  created_at: string | null;
  device: string;
  browser: string;
  location: string | null;
  ip_address: string | null;
  is_current: boolean;
  active: boolean;
  revoked: boolean;
}

export interface LoginActivityResponse {
  current: {
    id: string;
    created_at: string | null;
    device: string;
    browser: string;
    location: string | null;
    ip_address: string | null;
  } | null;
  sessions: LoginSession[];
  activity: LoginActivityEntry[];
}
