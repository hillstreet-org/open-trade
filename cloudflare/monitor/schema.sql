-- Additive, isolated tables for the Cloudflare top-10 read-only market monitor.
-- This migration does not alter or delete existing Open Trade tables.
CREATE TABLE IF NOT EXISTS monitor_assets (
  cmc_id INTEGER PRIMARY KEY,
  symbol TEXT NOT NULL,
  name TEXT NOT NULL,
  slug TEXT NOT NULL DEFAULT '',
  cmc_rank INTEGER NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS monitor_snapshots (
  id TEXT PRIMARY KEY,
  cmc_id INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  name TEXT NOT NULL,
  cmc_rank INTEGER NOT NULL,
  price_usd REAL NOT NULL CHECK (price_usd > 0),
  market_cap_usd REAL,
  volume_24h_usd REAL,
  percent_change_1h REAL,
  percent_change_24h REAL,
  percent_change_7d REAL,
  last_updated TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'coinmarketcap-keyless'
);

CREATE INDEX IF NOT EXISTS idx_monitor_snapshots_symbol_time
  ON monitor_snapshots(symbol, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_monitor_snapshots_observed
  ON monitor_snapshots(observed_at DESC);

CREATE TABLE IF NOT EXISTS monitor_runs (
  id TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('ok', 'degraded')),
  observed_at TEXT NOT NULL,
  asset_count INTEGER NOT NULL DEFAULT 0,
  error TEXT
);

CREATE INDEX IF NOT EXISTS idx_monitor_runs_observed
  ON monitor_runs(observed_at DESC);