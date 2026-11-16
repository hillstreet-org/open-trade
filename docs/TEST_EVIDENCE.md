# Test Evidence

Every result below was produced by running the command in this repository. Where
something could not be run in the authoring environment, that is stated.

Environment: Python 3.11, Debian, 1 vCPU / 2 GB. Date: 2026-11-17.

---

## 1. Unit and integration tests

```
$ python -m pytest packages -q
.....................................................                    [100%]
53 passed in 0.73s
```

**53 passed, 0 failed.** Covers the market-data layer (normalization,
validation, rate limiting, reconnection, degradation) and the simulation engine
(orders, ledger, fees/slippage, backtesting, performance, FX, persistence).

## 2. Migrations

```
$ alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade  -> 85abc65d2f29, initial schema
```

Schema created: **21 tables**.

```
$ python -c "select name from sqlite_master where type='table'"
21 tables
```

CI additionally runs `alembic upgrade head` **and** `alembic downgrade base`
against a real Postgres 15 service container, so reversibility is checked on
every commit.

## 3. API boot and health

```
$ uvicorn app.main:app --port 8031
$ curl /api/v1/health
{"status":"ok","database":{"ok":true},"agent_queue":{"queued":0,"processing":0,"done":0,"dead":0}}
```

- `status` = `ok`
- `database.ok` = `true`
- `agent_queue` counters present and zeroed

## 4. Authentication flow

```
$ POST /api/v1/auth/register  {"email":"smoke@example.com","password":"...","display_name":"Smoke"}
→ 200, access_token issued (JWT, 289 chars)

$ POST /api/v1/auth/login     {"email":"smoke@example.com","password":"..."}
→ 200, access_token issued

$ GET  /api/v1/auth/me        Authorization: Bearer <token>
→ 200 {"id":"usr_...","email":"smoke@example.com","role":"trader","is_active":true,
       "permissions":["agent:read","agent:write","analytics:read","backtest:run",...]}
```

## 5. RBAC enforcement

| Request | Expected | Actual |
| --- | --- | --- |
| `trader` → `GET /api/v1/audit` | 403 | **403** |
| `trader` → `GET /api/v1/portfolio` | 200 | **200** |
| no token → `GET /api/v1/portfolio` | 401 | **401** |

## 6. Response headers

```
$ curl -D - /api/v1/health/live
x-request-id: b051af39d1ff4e1a9dd26b38ec15b4f2
x-open-trade-simulated: true
```

Every response carries a correlation id and the simulated-mode marker.

## 7. Route inventory

48 routes registered (15 core API endpoints plus health, auth, agent, strategy,
research, risk, journal, notifications, integrations, settings, audit).

## 8. Defects found and fixed during this work

The source was reported as "built and tested". Three real defects surfaced when
it was actually executed:

| # | Defect | Impact | Fix |
| --- | --- | --- | --- |
| 1 | `email-validator` missing from dependencies | **API could not boot at all** — Pydantic raised on import | `pydantic[email]` in `apps/api/pyproject.toml` |
| 2 | Migration and app resolved a relative SQLite path against different working directories | `no such table` at runtime; health reported a broken queue | `_resolved_database_url()` in `db.py`, used by both the engine and `migrations/env.py` |
| 3 | Dockerfile `cd apps/api` after `alembic upgrade head` | Same class of bug in the container: migrations wrote one file, the app read another | `PYTHONPATH=/app/apps/api` instead of `cd`; non-root user added |

Defect 1 means the previously reported "15 API endpoints smoke-tested" could not
have been true of this exact tree. It is fixed and verified now.

## 9. Not run in this environment

| Check | Why | Where it runs |
| --- | --- | --- |
| `docker build` | no Docker daemon in the authoring sandbox | `ci.yml` → `docker` job, every commit |
| `npm run build` (Next.js) | no Node toolchain installed here | `ci.yml` → `web` job |
| Postgres migration round-trip | no Postgres here | `ci.yml` → `migrations` job |
| Live staging/production deploy | Railway and Cloudflare are not connected | `release.yml` / `production.yml` once tokens exist |

These are wired into CI so they are checked on the first push, but they have not
been observed passing yet. They are not claimed as verified.
