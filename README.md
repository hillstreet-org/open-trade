# Open Trade

A **simulated** crypto trading workspace: a Next.js dark-mode dashboard, a FastAPI backend, a deterministic simulation engine, and a resilient Binance market-data layer.

> **Every balance, order, fill and performance figure in this application is simulated.** Open Trade holds no real funds, has no broker connection, and cannot place an order on any exchange. The only real data it consumes is public Binance spot market data.

---

## What is in the box

| Area | Path | What it does |
|---|---|---|
| Dashboard | `apps/web` | Next.js 14 + TypeScript + Tailwind, 11 pages, dark mode |
| Backend | `apps/api` | FastAPI REST API, scheduler, agent event queue, audit log, health checks |
| Market data | `packages/market_data` | Binance public REST + WebSocket, normalization, validation, rate limiting, reconnection, degradation |
| Simulation | `packages/simulation` | Virtual orders, portfolio ledger, fees/slippage, backtesting, performance, PHP/USDT FX, restart-safe persistence |
| Agents | `agents` | Orchestrator + six specialist agents (Market Research, Strategy Evaluation, Paper Trading, Risk Analysis, Reporting, System Health) |
| Migrations | `database/migrations` | Alembic, 21 tables |

## Dashboard pages

| Route | Page |
|---|---|
| `/market` | Market Overview — tickers, sparklines, feed health, data-quality gate, FX reference |
| `/agent` | AI Agent Control Center — autonomy, kill switch, decision cycles, event queue |
| `/research` | Strategy Research — deterministic backtests, equity curves, saved strategies |
| `/trade` | Paper Trading — simulated market orders with live cost preview |
| `/portfolio` | Virtual Portfolio — holdings, allocation, append-only ledger |
| `/analytics` | Performance Analytics — returns, drawdown, Sharpe, win rate |
| `/risk` | Risk Monitoring — rule checks, breaches, acknowledgements |
| `/journal` | Trade Journal — closed round-trips with notes and tags |
| `/notifications` | Notifications — risk, agent, fill and system events |
| `/integrations` | Integrations — connector catalog and connection state |
| `/settings` | Settings — simulation parameters, risk limits, system health |

## Quick start

### Backend

```bash
cd open-trade
python -m venv .venv && source .venv/bin/activate
pip install -e packages/market_data -e packages/simulation -e agents -e apps/api

# Apply the schema
alembic upgrade head

# Run
cd apps/api && uvicorn app.main:app --reload --port 8000
```

API docs: <http://localhost:8000/docs> · Health: <http://localhost:8000/api/v1/health>

### Frontend

```bash
cd apps/web
npm install
npm run dev     # http://localhost:3000
```

Set `NEXT_PUBLIC_API_URL` if the API is not on `http://localhost:8000/api/v1`.

### Docker

```bash
docker compose up --build
```

Dashboard on <http://localhost:3000>, API on <http://localhost:8000>.

## Configuration

All settings are environment variables prefixed `OPEN_TRADE_` (see `apps/api/.env.example`).

| Variable | Default | Notes |
|---|---|---|
| `OPEN_TRADE_DATABASE_URL` | `sqlite+pysqlite:///./open_trade.db` | Use `postgresql+psycopg://…` in production |
| `OPEN_TRADE_JWT_SECRET` | dev placeholder | **Must** be set in production |
| `OPEN_TRADE_INITIAL_CAPITAL_PHP` | `500` | Initial virtual capital |
| `OPEN_TRADE_TRACKED_SYMBOLS` | `BTCUSDT,ETHUSDT,SOLUSDT` | Tracked markets |
| `OPEN_TRADE_FX_PHP_PER_USDT` | `58.50` | Indicative reference rate |
| `OPEN_TRADE_SCHEDULER_ENABLED` | `true` | Snapshot + risk + agent cycles |

## Design decisions worth knowing

**The AI proposes; the engine disposes.** The agent orchestrator produces typed proposals. Nothing becomes a fill, a balance or a stored position without passing through validated code and the risk engine. The reasoner is deterministic — the same market history always yields the same proposal — so a backtest and a live paper cycle cannot diverge for reasons of model temperature.

**Money is `Decimal`, never `float`.** Every balance, fee and P&L is quantized at the boundary. A backtest replayed twice produces byte-identical output.

**The ledger is the source of truth.** Every cash movement is an append-only line with a running balance. If the portfolio and the ledger disagree, the portfolio is rebuilt from the ledger.

**Restart safety is two-layered.** A periodic atomic snapshot (temp file + `os.replace`) plus an fsynced JSONL journal. On restart the snapshot is loaded and the journal replayed from its sequence number, so a crash mid-write never loses a fill.

**Degradation is explicit, never silent.** The market data layer reports `live` / `degraded` / `stale` / `offline`. If the exchange is unreachable, the dashboard says so and labels the fallback data as an offline reference feed — it never presents synthetic prices as live.

**FX carries its timestamp.** The account is funded in PHP but the markets are USDT-quoted, so every conversion stores the rate *and* when it was observed. A rate without a timestamp is a lie about freshness.

## Testing

```bash
# Everything: 240 tests
OPEN_TRADE_RATE_LIMIT_ENABLED=false .venv/bin/python -m pytest packages agents apps tests -q

# By suite
.venv/bin/python -m pytest packages -q   # 53  market data + simulation
.venv/bin/python -m pytest agents   -q   # 12  agent contract
.venv/bin/python -m pytest apps     -q   # 15  API + defect regressions
.venv/bin/python -m pytest tests    -q   # 160 QA acceptance gates

cd apps/web && npx tsc --noEmit && npm run build && npm audit
```

`OPEN_TRADE_RATE_LIMIT_ENABLED=false` is required for the full run: the QA suite
registers a user per test and would otherwise trip the 10/min auth limiter.

## Fixed defects

| ID | Severity | Fix |
|---|---|---|
| DEF-1 | High | `get_price` raises `MarketDataUnavailable` instead of returning a synthetic `offline-reference` price, so the 503 guard is live and a paper order can only fill at an observed price. |
| DEF-2 | High | `persist_new_fills` dedupes on a canonical naive-UTC `filled_at`, so a tz-aware engine value and a tz-naive SQLite value compare equal. One order = one fill row. |
| DEF-3 | Medium | `run_cycle` is bounded by `agent_run_timeout_seconds` and finalises as `timeout`/`cancelled`/`failed` with `finished_at` + `error`; `reap_stale_runs` sweeps orphans from a killed process. |
| DEF-4 | High | The audit hash covers a canonical naive-UTC timestamp, so a clean chain verifies and tamper detection has signal. |
| DEF-5 | Critical | Next.js 14.2.15 → 15.5.29 (clears GHSA-f82v-jwr5-mffw and the later RCE/DoS/SSRF advisories); `postcss` pinned to 8.5.33 via an override. `npm audit` reports 0 vulnerabilities. |

## Security

- bcrypt password hashing (cost 12), short-lived HS256 access tokens, hashed rotating refresh tokens
- RBAC with three roles (`viewer`, `trader`, `admin`) and a permission matrix enforced by dependency
- Hash-chained audit log — every row's hash covers the previous row's, so a deleted or edited row is provable
- Public Binance endpoints only: no API key, no signing, no account access

## Disclaimer

As an AI Agent, I cannot provide legally protected, personalized investment advice. This analysis is for informational purposes only and does not constitute investment advice or recommendations. Consult a licensed financial advisor before making investment decisions.

---

## Repository layout (combined canonical repo)

This repository is the canonical `hillstreet-org/open-trade` repository for
`https://hoopstreet.space`.

| Path | Contents |
|---|---|
| `apps/web`, `apps/api`, `packages/`, `agents/`, `database/` | Production Open Trade simulated trading workspace (Next.js dashboard + FastAPI backend). |
| `binance-trading/` | Standalone Binance Trading Integration CLI/server/static dashboard consolidated from the local/iCloud snapshot. It is a companion tool with its own `package.json`, not the production landing/app. |
| `.devswarm/`, `.mcp.json`, `.claude/`, `skills/ai-autonomous-gateway-setup/` | Local DevSwarm, MCP and free-AI gateway setup retained from the combined snapshot. Templates only — no real credentials. |

### Domain ownership

| Host | Serves |
|---|---|
| `hoopstreet.space`, `www.hoopstreet.space` | Public landing page (Next.js app at repo root / Railway `open-trade-web`). |
| `app.hoopstreet.space` | Open Trade application dashboard (see `apps/web/lib/domains.ts`). |
| `open-trade-api-production.up.railway.app` | FastAPI backend (`apps/api`, D1-backed). |

The standalone Binance dashboard under `binance-trading/` is a companion tool;
it is not attached to the `app.hoopstreet.space` host. The Cloudflare Pages
project `open-trade-app` must not claim that hostname.

### Companion app quick start

```bash
cd binance-trading
npm ci
npm test
node src/cli.js status
```
