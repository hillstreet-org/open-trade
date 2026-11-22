export interface Health {
  status: string;
  version: string;
  environment: string;
  database: { ok: boolean; engine?: string; latency_ms?: number; error?: string };
  market_data: Record<string, unknown>;
  fx: Record<string, unknown>;
  scheduler: { enabled: boolean; tick_seconds: number };
  agent_queue: Record<string, number>;
  uptime_seconds: number;
  trading_mode: string;
}
