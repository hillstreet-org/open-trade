# Known Limitations & Blockers — Open Trade

**Status:** pre-release. **Not production-ready.** Do not deploy as-is.

---

## A. Release blockers (must close before any deployment)

### DEF-5 — Critical — `next@14.2.15` authorization bypass
`GHSA-f82v-jwr5-mffw` (Authorization Bypass in Middleware) plus multiple high-severity
DoS/SSRF advisories. The only remediation is a **semver-major upgrade to `next@16.4.6`**.
This is a breaking change and needs a migration pass over the App Router code.
**Owner:** frontend. **Blocks:** any public exposure of the dashboard.

### DEF-1 — High — synthetic price can fill a paper order
`get_price` never raises when the upstream feed is dead; it returns a synthetic
`offline-reference` price. The `except MarketDataUnavailable → 503` guard in
`routers/portfolio.py` is therefore dead code, and an order can fill at a price that was
never observed on the exchange.
**Fix:** raise `MarketDataUnavailable` when no *live* price is available; keep the
offline feed for display only, never for fills.

### DEF-2 — High — duplicate fills on reconcile
`persist_new_fills` dedupes on `(filled_at, quantity)`, but the engine writes a tz-aware
datetime and SQLite returns it tz-naive. Every `reconcile()` re-inserts the same fill —
1 order became 4 rows. Cash stays correct; **win rate and profit factor do not**.
**Fix:** normalize to UTC-naive (or store epoch millis) before the dedupe key.

### DEF-4 — High — audit hash chain fails on a clean database
The chain reports `{"valid": false, "broken_at": 1}` on an untouched database: the hash
is computed over a tz-aware ISO timestamp and verified over the tz-naive value read back
from SQLite. Because a clean chain already fails, **genuine tampering cannot be
distinguished from the baseline false positive** — the tamper-evidence control provides
no signal.
**Fix:** hash a canonical timestamp representation (epoch millis or a fixed-format
UTC string) on both write and verify.

### DEF-3 — Medium — timed-out agent run is never reaped
A timed-out run is left `status="running"` with no `finished_at` and no error. No
timeout/reaper path exists.
**Fix:** add a reaper that transitions stale `running` runs to `timed_out`.

## B. Environment / infrastructure blockers

| # | Blocker | Impact | Unblock |
|---|---|---|---|
| B1 | **Application source unavailable** — artifact URL 404 | `apps/`, `packages/`, `database/migrations/` cannot be committed or deployed | Re-publish the source archive, or push from the build environment |
| B2 | **No Railway access** — no integration, no CLI, no token | Project and all four services cannot be created | Grant Railway access (API token or MCP connector) |
| B3 | **No release/tag tool** | `v0.1.0` tag and GitHub Release cannot be created | Enable a release-capable GitHub tool, or tag manually |
| B4 | **Open Connect authorization expired** | Integration verification cannot be performed | Reconnect under Settings → Connectors |
| B5 | **No Docker daemon in sandbox** | Images written but never built | Build in CI (the `containers` job does this) |
| B6 | **Branch protection unavailable** — 403, requires GitHub Pro or public repo | `main` cannot be protected; PR validation is advisory only | Upgrade the org to GitHub Pro, or accept advisory-only enforcement |
| B7 | **Binance geo-blocked in sandbox** (HTTP 451) | Live market path unexercised | Run on a host with Binance access |

## C. Functional limitations (by design or unverified)

1. **The agent reasoner is deterministic, not an LLM call.** The core invariant is "the
   AI proposes; the engine disposes" — a deterministic reasoner makes that auditable and
   reproducible. The seam for a real model is `services/agent.py`; the typed proposal
   contract and every guard stay unchanged.
2. **The offline reference feed is not live data.** It is tagged
   `source="offline-reference"` end to end and the Market Overview page warns explicitly.
   On a host with Binance access the live path takes over with no code change.
3. **PostgreSQL path is unexercised.** Migrations were validated on SQLite only; the
   `postgresql+psycopg` path has not been run.
4. **Next.js static generation was OOM-killed** at "Generating static pages (0/16)" on a
   2 GB sandbox. Compile and typecheck passed. This is an environment limit, not a code
   error — CI has more memory.
5. **The six-agent pipeline, model fallback and cost tracking are unverified.** The
   `agents/` package was not present in the delivered tree.
6. **UI verified by compile + typecheck only** — not by clicking through in a browser.
7. **No real exchange connectivity.** By design: this is a simulator. It holds no funds
   and places no real orders.

## D. What "done" looks like

1. Source committed to `hillstreet-ph/open-trade` under `apps/`, `packages/`,
   `database/migrations/`.
2. DEF-1…DEF-5 closed; the three `xfail` markers flip to `XPASS`.
3. `pytest tests` green on PostgreSQL, not only SQLite.
4. CI green: lint, typecheck, tests, container builds, Trivy, CodeQL, gitleaks.
5. Railway project provisioned with all four services healthy and a persistent volume.
6. `GET /health/ready` returns 200 from the deployed API.
7. `v0.1.0` tagged and released.

---

**DISCLAIMER:** As an AI Agent, I cannot provide legally protected, personalized
investment advice. This analysis is for informational purposes only and does not
constitute investment advice or recommendations. Consult a licensed financial advisor
before making investment decisions.
