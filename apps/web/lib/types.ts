export type Side = "buy" | "sell";

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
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
  fx: { php_per_usdt: string; observed_at: string; source: string; is_live: boolean; note: string };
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
}

export interface Setting {
  key: string;
  value: unknown;
}

export interface Health {
  status: string;
  version: string;
  environment: string;
  database: Record<string, unknown>;
  market_data: Record<string, unknown>;
  scheduler: Record<string, unknown>;
  agent_queue: Record<string, number>;
  uptime_seconds: number;
  simulated: boolean;
}
