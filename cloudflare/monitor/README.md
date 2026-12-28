# Open Trade Cloudflare Market Monitor

An isolated Cloudflare Worker + D1 market-data service for the current top 10 crypto assets by market capitalization. It collects CoinMarketCap's public top-10 listings every 15 minutes and stores the USD quotes already included in that listings response. The migration adds only `monitor_*` tables; it does not alter existing Open Trade tables, Binance integrations, credentials, or production Workers.

## Runtime and scheduling

- **Runtime and storage:** Cloudflare Worker + existing D1 database.
- **Scheduler:** GitHub Actions in this public repository, every 15 minutes. Standard GitHub-hosted runners for public repositories are free and unlimited.
- **Authentication:** GitHub Actions OIDC. The Worker verifies the signed token against GitHub's published JWKS and checks the repository, owner, workflow path, audience, and event type. No static trigger secret is stored.
- **No Cloud Run, Railway, paid Workers plan, or new Cloudflare Cron/Workflow schedule is used.** Existing Cloudflare schedules remain unchanged.

## Read-only endpoints

- `GET /health` — latest collection status
- `GET /api/v1/markets` — latest top-10 snapshot
- `GET /api/v1/history?symbol=BTC&limit=100` — historical snapshots (maximum 500)
- `GET /api/v1/runs?limit=20` — collection audit history
- `GET /api/v1/paper-mode` — explicit read-only mode declaration
- `POST /api/v1/ingest` — protected GitHub Actions OIDC ingestion trigger; it only fetches public market data and writes monitor snapshots

The Worker rejects other non-GET methods. It does not use exchange API keys, wallet keys, signing, order submission, or fund movement. It does not simulate account activity or connect to a wallet. Existing Open Trade trading-related components remain untouched.

## Data policy

- Top 10 is recalculated by CoinMarketCap market-cap rank on each successful poll.
- Poll interval: 15 minutes (96 scheduled attempts/day).
- Snapshot retention: 90 days; run-audit retention: 30 days.
- The collector uses the USD quote embedded in the public listings response. It deliberately does not call the separate keyless simple-price endpoint, which omitted BTC in the prior production attempt.
- Provider errors, rate limits, and incomplete data are recorded as degraded runs; no rapid retry loop is used.
- The public API exposes only public market data and collection status.

## Deploy and validate

1. Apply `schema.sql` to the existing `open-trade-db` D1 database.
2. Deploy `worker.js`, `market.js`, and `auth.js` with the D1 binding `DB`.
3. Enable the Worker `workers.dev` subdomain.
4. Merge `.github/workflows/market-monitor.yml` to the default branch to activate the 15-minute schedule.
5. Validate `/health`, `/api/v1/markets`, `/api/v1/history`, and `/api/v1/runs`.
6. Confirm a successful run contains exactly 10 assets and a non-null USD price for every asset.

A deployment is not considered operational until the first successful ten-asset snapshot is persisted and read back from the public endpoint.
