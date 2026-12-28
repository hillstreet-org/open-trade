# Open Trade Cloudflare Market Monitor

An isolated Cloudflare Worker + Workflow that collects CoinMarketCap's keyless public top-10 listings every 15 minutes and stores validated snapshots in the existing `open-trade-db` D1 database. It only adds `monitor_*` tables and does not modify existing application tables, integrations, credentials, or the Binance companion package.

## Read-only endpoints

- `GET /health` — latest collection status
- `GET /api/v1/markets` — latest top-10 snapshot
- `GET /api/v1/history?symbol=BTC&limit=100` — historical snapshots (maximum 500)
- `GET /api/v1/runs?limit=20` — collection audit history
- `GET /api/v1/paper-mode` — explicit paper-only / no-live-execution declaration

All non-GET methods are rejected. No exchange API keys, wallet keys, signing, order submission, or fund movement are used. The existing Open Trade paper simulation engine remains in its current app/backend; this Worker supplies a read-only market-data feed and does not migrate or replace that engine.

## Deploy

1. Apply `schema.sql` to the existing `open-trade-db` D1 database.
2. Deploy `worker.js` with the D1 binding `DB`.
3. Register Workflow `open-trade-market-ingest` against Worker `open-trade-monitor`, class `MarketMonitorWorkflow`, with schedule `*/15 * * * *`.
4. Smoke-test `/health`, `/api/v1/markets`, `/api/v1/history?symbol=BTC`, and `/api/v1/paper-mode`.

The Workflow schedule is used instead of a sixth Worker Cron Trigger so existing Cron Trigger schedules remain untouched. Workflow is included in Workers Free; the schedule is 96 runs/day and uses two workflow steps per run in the normal path.