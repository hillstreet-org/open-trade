export type Side = "buy" | "sell";

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
  avatar_url?: string | null;
  permissions?: string[];
}

export interface Ticker {
  symbol: string;
  display_symbol: string;
  last_price: string;
  price_change: string;
  price_change_percent: string;
  high_24h: string;
  low_24h: string;
  volume_24h: string;
  quote_volume_24h: string;
  source: string;
  received_at: string;
}

export interface FeedStatus {
  level: "live" | "degraded" | "stale" | "offline";
  rest_healthy: boolean;
  ws_connected: boolean;
  last_tick_at: string | null;
  last_rest_at: string | null;
  reconnect_attempts: number;
  rate_limit_remaining: number;
  consecutive_failures: number;
  message: string;
}

export interface MarketOverview {
  tickers: Ticker[];
  status: FeedStatus;
  fx: {
    php_per_usdt: string;
    observed_at: string;
    source: string;
    is_live: boolean;
    note: string;
    age_seconds?: number;
    stale?: boolean;
  };
  server_time: string;
  simulated: boolean;
}

export interface Candle {
  open_time: string;
  close_time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  is_closed: boolean;
}

export interface Position {
  symbol: string;
  quantity: string;
  average_cost: string;
  realized_pnl: string;
  fees_paid: string;
  last_mark: string;
  opened_at: string | null;
}

export interface Portfolio {
  account_id: string;
  name: string;
  base_currency: string;
  display_currency: string;
  cash: string;
  positions_value: string;
  equity: string;
  equity_php: string;
  initial_capital: string;
  initial_capital_php: string;
  realized_pnl: string;
  unrealized_pnl: string;
  fees_paid: string;
  total_return_pct: string;
  fx_rate: string;
  fx_observed_at: string;
  fx_is_live: boolean;
  positions: Position[];
  as_of: string;
  simulated: boolean;
}

export interface Order {
  id: string;
  client_order_id: string;
  symbol: string;
  side: Side;
  order_type: string;
  status: string;
  quantity: string;
  limit_price: string | null;
  filled_quantity: string;
  average_fill_price: string;
  fee_paid: string;
  slippage_paid: string;
  reject_reason: string | null;
  source: string;
  created_at: string;
  simulated: boolean;
}

export interface Fill {
  id: string;
  symbol: string;
  side: Side;
  quantity: string;
  price: string;
  notional: string;
  fee: string;
  slippage: string;
  filled_at: string;
  simulated: boolean;
}

export interface LedgerEntry {
  seq: number;
  entry_type: string;
  amount: string;
  balance_after: string;
  symbol: string | null;
  quantity: string | null;
  memo: string;
  created_at: string;
}

export interface CostPreview {
  reference_price: string;
  fill_price: string;
  slippage_per_unit: string;
  slippage_total: string;
  fee: string;
  notional: string;
  total_cost: string;
  simulated: boolean;
}

export interface AgentConfig {
  enabled: boolean;
  autonomy_level: "suggest" | "auto" | "paused";
  max_position_pct: string;
  max_daily_trades: number;
  require_approval: boolean;
  allowed_symbols: string[];
  kill_switch: boolean;
  last_run_at: string | null;
}

export interface AgentDecision {
  proposal: {
    symbol: string;
    action: string;
    target_weight: string;
    confidence: string;
    rationale: string;
  };
  accepted: boolean;
  executed: boolean;
  reason: string;
  order_id: string | null;
}

export interface AgentRun {
  id: string;
  status: string;
  trigger: string;
  objective: string;
  model: string;
  proposals: AgentDecision["proposal"][];
  decisions: AgentDecision[];
  reasoning: string;
  tokens_used: number;
  cost_usd: string;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  simulated: boolean;
}

export interface AgentEvent {
  id: string;
  event_type: string;
  status: string;
  priority: number;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  available_at: string;
  created_at: string;
}

export interface Strategy {
  id: string;
  name: string;
  kind: string;
  description: string;
  params: Record<string, unknown>;
  symbols: string[];
  interval: string;
  is_active: boolean;
  created_at: string;
}

export interface Backtest {
  id: string;
  symbol: string;
  interval: string;
  status: string;
  initial_capital: string;
  final_equity: string;
  bars_processed: number;
  metrics: Record<string, string | number>;
  equity_curve: { timestamp: string; equity: string; cash: string; positions_value: string }[];
  trades: Record<string, unknown>[];
  data_quality: Record<string, unknown>;
  error: string | null;
  created_at: string;
  simulated: boolean;
}

export interface RiskCheck {
  rule: string;
  severity: string;
  message: string;
  observed: string | null;
  threshold: string | null;
  passed: boolean;
}

export interface RiskSummary {
  checks: RiskCheck[];
  open_events: number;
  critical_events: number;
  limits: Record<string, string>;
  as_of: string;
  simulated: boolean;
}

export interface RiskEvent {
  id: string;
  severity: string;
  rule: string;
  message: string;
  observed_value: string | null;
  threshold_value: string | null;
  acknowledged: boolean;
  created_at: string;
}

export interface Analytics {
  metrics: Record<string, string | number>;
  equity_curve: { as_of: string; equity: string; equity_php: string; cash: string; positions_value: string }[];
  allocation: { symbol: string; value: string; weight_pct: string }[];
  period_start: string | null;
  period_end: string | null;
  simulated: boolean;
}

export interface Trade {
  id: string;
  symbol: string;
  side: Side;
  quantity: string;
  entry_price: string;
  exit_price: string;
  realized_pnl: string;
  fees: string;
  return_pct: string;
  opened_at: string;
  closed_at: string;
  notes: string;
  tags: string[];
  simulated: boolean;
}

export interface Notification {
  id: string;
  category: string;
  severity: string;
  title: string;
  body: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
}

export interface Integration {
  id: string;
  provider: string;
  display_name: string;
  status: string;
  scopes: string[];
  enabled: boolean;
  last_sync_at: string | null;
  last_error: string | null;
  /** Present only while a connector is at `pending_oauth`. */
  authorize_url?: string | null;
}

export interface Setting {
  key: string;
  value: unknown;
}

/** Field metadata served by `/settings/fields`, so the UI cannot drift from
 *  the bounds the API actually validates against. */
export interface SettingField {
  key: string;
  label: string;
  kind: "text" | "number" | "int";
  default: unknown;
  minimum: number | null;
  maximum: number | null;
  unit: string;
  help: string;
}

/** Automated paper trading. `live_trading` is always false — the API states it
 *  in the payload so the UI never has to infer it. */
export interface SessionInfo {
  id: string;
  created_at: string | null;
  expires_at: string;
  active: boolean;
}

export interface AutoTradeStatus {
  enabled: boolean;
  interval_seconds: number;
  symbols: string[];
  last_event_status: string | null;
  last_event_at: string | null;
  simulated: boolean;
  live_trading: boolean;
}

export interface AutoTradeResult {
  user_id: string;
  account_id: string;
  ran: boolean;
  reason: string;
  proposals: number;
  executed: number;
  skipped: number;
  errors: string[];
  order_ids: string[];
  simulated: boolean;
  live_trading: boolean;
}

export interface Health {
  status: string;
  version: string;
  environment: string;
<<<<<<< HEAD
  database: { ok: boolean; engine?: string; latency_ms?: number; error?: string };
  market_data: Record<string, unknown>;
  fx: Record<string, unknown>;
  scheduler: { enabled: boolean; tick_seconds: number };
  agent_queue: Record<string, number>;
  uptime_seconds: number;
  trading_mode: string;
=======
  database: Record<string, unknown>;
  market_data: Record<string, unknown>;
  scheduler: Record<string, unknown>;
  agent_queue: Record<string, number>;
  uptime_seconds: number;
  simulated: boolean;
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
}

// -- AI providers -----------------------------------------------------------

export interface AIProvider {
  id: string;
  provider: "openai" | "anthropic" | "openrouter" | "openai_compatible";
  display_name: string;
  base_url: string;
  api_key_secret_ref: string | null;
  api_key_masked: string | null;
  api_key_fingerprint: string | null;
  has_key: boolean;
  model_list: string[];
  enabled: boolean;
  is_default: boolean;
  revoked_at: string | null;
  last_tested_at: string | null;
  last_test_ok: boolean | null;
  last_test_error: string | null;
  created_at: string;
}

export interface AIProviderCatalogEntry {
  provider: AIProvider["provider"];
  display_name: string;
  base_url: string;
  default_models: string[];
  docs: string;
}

export interface AIProviderTestResult {
  ok: boolean;
  status_code: number | null;
  model_count: number;
  models: string[];
  error: string | null;
  latency_ms: number;
  tested_at: string;
}

// -- OAuth ------------------------------------------------------------------

export interface OAuthProvider {
  provider: "google" | "github";
  display_name: string;
  configured: boolean;
  authorize_url: string | null;
}

export interface OAuthAuthorize {
  provider: string;
  authorize_url: string;
  state: string;
  code_challenge: string;
  code_challenge_method: string;
}

export interface OAuthIdentity {
  id: string;
  provider: string;
  provider_email: string | null;
  linked_at: string;
  last_used_at: string | null;
}

// -- MFA --------------------------------------------------------------------

export interface MFAStatus {
  enrolled: boolean;
  required: boolean;
  enrolled_at: string | null;
  recovery_codes_remaining: number;
  role: string;
}

export interface MFAEnrollment {
  secret: string;
  provisioning_uri: string;
  issuer: string;
  digits: number;
  period_seconds: number;
}

export interface MFARecoveryCodes {
  enrolled: boolean;
  recovery_codes: string[];
  message: string;
}

export interface MFAChallenge {
  mfa_required: true;
  mfa_token: string;
  enrollment_required: boolean;
  detail: string;
}

// -- invites ----------------------------------------------------------------

export interface InviteCreated {
  id: string;
  email: string;
  purpose: string;
  expires_at: string;
  token: string;
  delivery: string;
}

// -- Binance Earn (read-only) ----------------------------------------------

export interface EarnBalance {
  asset: string;
  product: string;
  quantity: string;
  apr_pct: string;
  accrued_earnings: string;
  value_usdt: string;
  value_php: string;
  as_of: string;
}

export interface AutoInvestPlan {
  external_id: string;
  source_asset: string;
  target_asset: string;
  amount_per_cycle: string;
  frequency: string;
  status: string;
  created_at: string;
}

export interface AutoInvestExecution {
  plan_external_id: string;
  target_asset: string;
  amount: string;
  price: string;
  quantity: string;
  fee: string;
  executed_at: string;
}

export interface EarnAnalytics {
  read_only: boolean;
  can_trade: boolean;
  can_withdraw: boolean;
  balances: EarnBalance[];
  plans: AutoInvestPlan[];
  executions: AutoInvestExecution[];
  totals: Record<string, string>;
  fees: Record<string, string>;
  earnings: Record<string, string>;
  pnl: Record<string, string>;
  fx_rate: string;
  as_of: string;
  data_source: string;
  notice: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_at: string;
  user: User;
}

// ---------------------------------------------------------------------------
// Agent layer (/agent-layer)
//
// The professional agent layer: providers, knowledge base, memory, skills,
// tools and the self-improvement analyzer. Nothing here can place, modify or
// cancel anything — the API is read/analyse/recommend only.
// ---------------------------------------------------------------------------

export interface AgentLayerProvider {
  id: string;
  provider: string;
  display_name: string;
  base_url: string;
  api_key_secret_ref: string | null;
  api_key_hint: string | null;
  model_list: string[];
  enabled: boolean;
  is_default: boolean;
  last_tested_at: string | null;
  last_test_ok: boolean | null;
  last_test_error: string | null;
}

export interface AgentLayerProviderTest {
  ok: boolean;
  provider_id: string;
  models: string[];
  model_count: number;
  error: string | null;
  simulated: boolean;
}

export interface AgentLayerKnowledge {
  id: string;
  slug: string;
  title: string;
  kind: string;
  tags: string[];
  version: number;
  enabled: boolean;
  body_chars: number;
}

export interface AgentLayerSearchHit {
  citation: string;
  title: string;
  kind: string;
  score: number;
  text: string;
}

export interface AgentLayerSearch {
  query: string;
  hits: AgentLayerSearchHit[];
  simulated: boolean;
}

export interface AgentLayerMemory {
  id: string;
  agent: string;
  kind: string;
  text: string;
  importance: number;
  confidence: number;
  support: number;
  run_id: string | null;
  tags: string[];
  created_at: string;
}

export interface AgentLayerSkill {
  slug: string;
  name: string;
  version: number;
  description: string;
  triggers: string[];
  tags: string[];
  allowed_tools: string[];
  agents: string[];
  enabled: boolean;
  priority: number;
}

export interface AgentLayerTool {
  name: string;
  description: string;
  effect: string;
  required_scopes: string[];
  enabled: boolean;
  tags: string[];
}

export interface AgentLayerInvocation {
  id: string;
  tool: string;
  agent: string | null;
  run_id: string | null;
  ok: boolean;
  refused: boolean;
  error: string | null;
  duration_ms: number;
  created_at: string;
}

export interface AgentLayerFinding {
  id: string;
  agent: string;
  kind: string;
  severity: string;
  title: string;
  detail: string;
  proposal: string;
  status: string;
  run_ids: string[];
  created_at: string;
}

export interface AgentLayerReview {
  runs_analyzed: number;
  findings: AgentLayerFinding[];
  written: number;
  simulated: boolean;
}

export interface AgentLayerRuntime {
  narrator: Record<string, unknown>;
  providers: Record<string, unknown>;
  knowledge: Record<string, unknown>;
  skills: Record<string, unknown>;
  tools: Record<string, unknown>;
  memory: Record<string, unknown>;
  config: Record<string, unknown>;
  simulated: boolean;
}
