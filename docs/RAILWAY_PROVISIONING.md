# Railway Provisioning Plan — Open Trade

**Status:** ⛔ **NOT PROVISIONED.** Plan only. **Approval requested before any paid
resource is created.** Provisioning is additionally blocked by the absence of Railway
access (see §6).

---

## 1. Target topology

Project name: **`open-trade`**

| # | Service | Type | Source | Public | Persistent volume |
|---|---|---|---|---|---|
| 1 | **Dashboard** | Web (Node) | `apps/web/Dockerfile` | ✅ yes | — |
| 2 | **Backend API** | Web (Python) | `apps/api/Dockerfile` | ✅ yes | ✅ `/data/state` |
| 3 | **Background worker** | Worker (Python) | `apps/api/Dockerfile.worker` | ❌ no | ✅ `/data/state` (shared) |
| 4 | **PostgreSQL** | Database | Railway managed | ❌ private | ✅ managed |

## 2. Health endpoints

| Service | Path | Expectation |
|---|---|---|
| Backend API | `/health` | `200 {"status":"ok"}` — liveness |
| Backend API | `/health/ready` | `200` when DB + feed + scheduler + queue healthy, else `503` |
| Backend API | `/health/deps` | `200` with per-component breakdown |
| Dashboard | `/` | `200` |
| Worker | — | no HTTP port; liveness inferred from process + heartbeat row |

Railway `healthcheckPath` is set to `/health` in `railway.json` with a 60 s timeout.

## 3. Restart policies

| Service | Policy | Max retries |
|---|---|---|
| Backend API | `ON_FAILURE` | 10 |
| Background worker | `ON_FAILURE` | 10 |
| Dashboard | `ON_FAILURE` | 10 |
| PostgreSQL | Railway managed | — |

`ON_FAILURE` (not `ALWAYS`) so a crash-looping service stops instead of burning
metered compute indefinitely.

## 4. Persistent storage

| Volume | Mount | Purpose | Size |
|---|---|---|---|
| `open-trade-state` | `/data/state` | Simulation snapshot + fsynced JSONL journal (restart safety) | 1 GB |

**Critical:** `OPEN_TRADE_STATE_DIR` must point at the mounted volume. If it does not,
restart-safety silently degrades to in-container storage and is lost on redeploy.

## 5. Environment configuration

Set on **Backend API** and **Background worker** (shared):

```
OPEN_TRADE_ENVIRONMENT=production
OPEN_TRADE_DATABASE_URL=${{Postgres.DATABASE_URL}}     # Railway reference variable
OPEN_TRADE_JWT_SECRET=<generated, 48 bytes, never committed>
OPEN_TRADE_STATE_DIR=/data/state
OPEN_TRADE_MARKET_SYMBOLS=BTCUSDT,ETHUSDT,SOLUSDT
OPEN_TRADE_INITIAL_CAPITAL_PHP=500
OPEN_TRADE_BASE_CURRENCY=PHP
OPEN_TRADE_QUOTE_CURRENCY=USDT
OPEN_TRADE_FEE_BPS=10
OPEN_TRADE_SLIPPAGE_BPS=5
OPEN_TRADE_SCHEDULER_ENABLED=false      # API: false
OPEN_TRADE_LOG_LEVEL=INFO
```

Worker overrides: `OPEN_TRADE_SCHEDULER_ENABLED=true`.

Dashboard (build-time, inlined by Next):

```
NEXT_PUBLIC_API_BASE_URL=https://<backend-api-domain>
NEXT_PUBLIC_APP_NAME=Open Trade
NEXT_PUBLIC_SIMULATION_BANNER=true
```

**Note:** `NEXT_PUBLIC_*` is baked in at build time. Changing the API URL requires a
**rebuild**, not just a variable change.

## 6. Blocker — no Railway access

| Check | Result |
|---|---|
| Railway MCP / Composio integration | ❌ none — catalog search for "railway deployment" returned no match |
| `railway` CLI | ❌ not installed |
| `RAILWAY_TOKEN` | ❌ unset |
| `RAILWAY_API_TOKEN` | ❌ unset |

**Nothing in §1–§5 can be executed until Railway access is granted.** No service was
created, so no duplicate service exists.

**To unblock:** either (a) add a Railway MCP server under Settings → Connectors → Add
MCP server with a Railway API token, or (b) provide a `RAILWAY_TOKEN` so the CLI can be
installed and driven from the sandbox.

## 7. Cost estimate

Railway bills a **monthly minimum plus metered usage** (CPU and RAM by the second,
plus volume storage and egress). The minimum is not a bonus on top — the bill is
whichever is larger, the minimum or actual usage.

| Plan | Monthly minimum | Included usage |
|---|---|---|
| Free / Trial | $0 (30-day trial, $5 one-off credit) | 1 vCPU / 0.5 GB RAM per service, 0.5 GB volume |
| **Hobby** | **$5** | **$5 of usage** |
| Pro | $20 | $20 of usage, unlimited seats |

Reference rates: RAM ≈ **$10/GB-month**, vCPU ≈ **$20/vCPU-month**, egress ≈
**$0.05/GB**, volume storage ≈ **$0.25/GB-month**.

### Estimate for this topology (Hobby)

| Service | Assumed footprint | Est. monthly |
|---|---|---|
| Dashboard | 0.25 vCPU / 0.5 GB, mostly idle | ~$5 |
| Backend API | 0.25 vCPU / 0.5 GB | ~$5 |
| Background worker | 0.25 vCPU / 0.5 GB, always on | ~$5 |
| PostgreSQL | small instance + 1 GB volume | ~$5–10 |
| Volume + egress | 1 GB + light egress | ~$1 |
| **Subtotal usage** | | **~$21–26** |
| Hobby minimum | (usage exceeds minimum) | — |
| **Estimated total** | | **≈ $21–26 / month** |

**Range to plan for: $20–30/month.** A quieter configuration (worker scaled to zero
between ticks, smaller DB) lands nearer **$10–15/month**. The floor is **$5/month** —
below that usage, the Hobby minimum still applies.

> ⚠️ **These are estimates from published 2026 rate cards, not a quote.** Railway's
> invoice depends on actual memory held around the clock, which cannot be known before
> the services run. Set a **usage limit / spend cap** in the Railway dashboard before
> provisioning to prevent an unbounded bill.

## 8. Approval request

**Requested:** approval to provision the four services above on the **Hobby** plan, with
a **$30/month spend cap**.

**Not yet done, pending approval:**
- ❌ Railway project `open-trade` created
- ❌ Dashboard service created
- ❌ Backend API service created
- ❌ Background worker service created
- ❌ PostgreSQL service created
- ❌ Volume `open-trade-state` created
- ❌ Environment variables applied
- ❌ Health endpoints verified live

**Also required before provisioning is worthwhile:** the application source must be
committed (blocker B1) and DEF-1…DEF-5 closed. Provisioning now would deploy
placeholders.

---

**DISCLAIMER:** As an AI Agent, I cannot provide legally protected, personalized
investment advice. This analysis is for informational purposes only and does not
constitute investment advice or recommendations. Consult a licensed financial advisor
before making investment decisions.
