# Open Trade

**Simulated paper-trading platform.** Every balance, order, fill and P&L figure in this
application is **simulated**. No real money, no real exchange orders, no custody.

- Dashboard: Next.js 14 + TypeScript + Tailwind (dark mode)
- Backend: Python 3.11 + FastAPI + SQLAlchemy + Alembic
- Database: PostgreSQL 16
- Market data: Binance public REST + WebSocket (read-only, no API keys)
- Initial virtual capital: **₱500 equivalent**
- Tracked markets: `BTC/USDT`, `ETH/USDT`, `SOL/USDT`

---

## ⚠️ Repository status — read this first

This repository is **not yet a complete, deployable source tree**. It currently contains
the release-engineering layer (CI, security policy, container definitions, env contract,
test suite) plus the verified QA test suite. The application source produced by the
build stage was **not retrievable** — its artifact URL returns HTTP 404.

See [`docs/DEPLOYMENT_VERIFICATION.md`](docs/DEPLOYMENT_VERIFICATION.md) for the exact
blockers, and [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md) for the defect
list that must be closed before any deployment is called production-ready.

**Do not deploy this repository as-is.** `apps/api` and `apps/web` are placeholders.

---

## Repository structure

```
apps/
  api/                  FastAPI backend (placeholder — source unavailable)
  web/                  Next.js dashboard (placeholder — source unavailable)
packages/
  market_data/          Binance REST/WS client, normalization, validation
  simulation/           Order engine, ledger, fees, slippage, FX, backtester
database/
  migrations/           Alembic migrations (21 tables)
tests/                  QA gate suite (210 tests, 7 files)
docs/                   Verification report, known limitations, runbook
.github/workflows/      CI, dependency scanning, PR validation
```

## Local development

```bash
cp .env.example .env          # then fill in real local values
docker compose up --build     # api :8000, web :3000, postgres :5432
```

Backend only:

```bash
cd apps/api
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Frontend only:

```bash
cd apps/web
npm ci
npm run dev
```

## Health endpoints

| Endpoint | Purpose | Expected |
|---|---|---|
| `GET /health` | Liveness — process is up | `200 {"status":"ok"}` |
| `GET /health/ready` | Readiness — DB, market feed, scheduler, queue | `200` when all dependencies healthy, `503` otherwise |
| `GET /health/deps` | Per-dependency detail | `200` with component breakdown |
| `GET /openapi.json` | API contract | `200` |

## Tests

```bash
pip install -r requirements-dev.txt
pytest tests -v
```

The suite is designed to run **without network access** — Binance is geo-blocked in CI
and every market-data test uses a deterministic fake feed.

## Environment

All configuration is environment-driven with the `OPEN_TRADE_` prefix. See
[`.env.example`](.env.example). **No secret is ever committed**; `.env` is git-ignored
and secret scanning with push protection is enabled on this repository.

## Security

See [`SECURITY.md`](SECURITY.md). Report vulnerabilities privately — do not open a
public issue.

## License

MIT — see [`LICENSE`](LICENSE).

---

**DISCLAIMER:** This software is a simulation and educational tool. It is not
investment advice, not a brokerage, and not connected to any exchange order book.
Nothing here constitutes a recommendation to buy or sell any asset.
