# Open Trade Cloudflare Market Monitor

An isolated Cloudflare Worker + D1 market-data service for the current top 10 crypto assets by market capitalization. It collects CoinMarketCap's public top-10 listings and simple-price endpoints every 15 minutes, validates both responses, and stores snapshots in the existing `open-trade-db` database. The migration adds only `monitor_*` tables; it does not alter existing Open Trade tables, Binance integrations, credentials, or production Workers.

## Runtime and scheduling

- **Runtime and storage:** Cloudflare Worker + existing D1 database.
- **Scheduler:** GitHub Actions in this public repository, every 15 minutes. Standard GitHub-hosted runners for public repositories are free and unlimited.
- **Authentication:** GitHub Actions OIDC. The Worker verifies the signed token against GitHub's published JWKS and checks the repository ID, owner ID, workflow path, audience, and event type. No static trigger secret is stored.
- **No new Cloudflare Cron Trigger or paid Workflow schedule is used.** Existing Cloudflare schedules remain unchanged.

GitHub scheduled workflows run from the default branch, so the scheduler starts after this branch is merged to `main`. GitHub documents a five-minute minimum schedule interval; this project uses 15 minutes.

## Read-only endpoints

- `GET /health` — latest collection status
- `GET /api/v1/markets` — latest top-10 snapshot
- `GET /api/v1/history?symbol=BTC&limit=100` — historical snapshots (maximum 500)
- `GET /api/v1/runs?limit=20` — collection audit history
- `GET /api/v1/paper-mode` — explicit paper-only / no-live-execution declaration
- `POST /api/v1/ingest` — protected GitHub Actions OIDC ingestion trigger; it only fetches public market data and writes monitor snapshots

The Worker rejects other non-GET methods. It does not use exchange API keys, wallet keys, signing, order submission, or fund movement. The existing Open Trade paper simulation engine remains in its current app/backend; this Worker supplies a read-only market-data feed and does not migrate or replace that engine.

## Data policy

- Top 10 is recalculated by CoinMarketCap market-cap rank on each successful poll.
- Poll interval: 15 minutes (96 scheduled attempts/day).
- Snapshot retention: 90 days; run-audit retention: 30 days.
- CMC keyless API rate-limit or missing-price responses are recorded as degraded runs; no rapid retry loop is used. The listings response supplies the dynamic top-10 universe, while the public simple-price response supplies the USD quotes.
- The public API exposes only public market data and collection status.

## Deploy and validate

1. Apply `schema.sql` to the existing `open-trade-db` D1 database.
2. Deploy `worker.js`, `market.js`, and `auth.js` with the D1 binding `DB`.
3. Enable the Worker `workers.dev` subdomain.
4. Merge `.github/workflows/market-monitor.yml` to the default branch to activate the 15-minute schedule.
5. Validate `/health`, `/api/v1/markets`, `/api/v1/history?symbol=BTC`, and the GitHub Actions run logs.

All market-data ingestion is read-only with respect to exchanges. Paper simulation remains separate from this Worker; live trading is not implemented here.
