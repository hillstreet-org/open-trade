# Deployment Runbook

Target architecture:

```
Cloudflare Pages  ──HTTPS──▶  Railway (API + worker)  ──▶  Supabase (Postgres + Auth)
        ▲                              │
        │                              ├──▶ Sentry (errors)
   GitHub Actions ─────────────────────┴──▶ Linear (issues)
   (control plane)
```

Paper trading only. No live order path exists in this codebase.

---

## 1. Prerequisites

| Thing | Where it comes from |
| --- | --- |
| GitHub repo | `hillstreet-org/open-trade` (private) |
| Railway project | `open-trade`, services `api` and `worker` |
| Supabase project | dedicated to Open Trade — **not** `open-platform` / `open-operations` |
| Cloudflare Pages project | `open-trade-web` |
| Sentry project | `open-trade` under the `hillstreet` org |
| Linear team | the Open Trade team |

## 2. Required GitHub configuration

### Repository secrets

| Secret | Used by | Notes |
| --- | --- | --- |
| `RAILWAY_TOKEN` | release, production, rollback | project-scoped Railway token |
| `LINEAR_API_KEY` | incident | Linear personal API key |
| `DATABASE_URL` | maintenance | Postgres connection string (pooler host) |
| `SUPABASE_ACCESS_TOKEN` | maintenance | for backup verification |
| `SENTRY_AUTH_TOKEN` | optional | only if uploading source maps |

`GITHUB_TOKEN` is provided automatically.

### Repository variables

| Variable | Example |
| --- | --- |
| `STAGING_API_URL` | `https://open-trade-api-staging.up.railway.app` |
| `PRODUCTION_API_URL` | `https://api.open-trade.example` |
| `RAILWAY_STAGING_SERVICE` | `api` |
| `RAILWAY_PRODUCTION_SERVICE` | `api` |
| `LINEAR_TEAM_ID` | the team UUID |
| `SUPABASE_PROJECT_REF` | the project ref |
| `NEXT_PUBLIC_API_BASE_URL` | the API origin |

### Environments

Create two GitHub environments:

- **staging** — no protection rules.
- **production** — **required reviewers** (at least one), and restrict
  deployment branches to tags. This is the approval gate for
  `production.yml`; without it the workflow has no human checkpoint.

### Branch protection on `main`

Required status check: **`CI OK`** (the aggregate job in `ci.yml`).
Also enable: require a pull request before merging, require at least one
approval, dismiss stale approvals, and require conversation resolution.

## 3. Railway

Two services in the `open-trade` project, both built from this repository.

**API service**
- Config file: `railway.json`
- Start: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health check: `/api/v1/health`
- Restart policy: `ON_FAILURE`, 5 retries (10 in production)

**Worker service**
- Config file: `railway.worker.json`
- Start: `python -m app.worker`
- No public HTTP; it owns the periodic scheduler work.

**Persistent storage.** Attach a volume to the API service at `/app/var/state`
only if you are running SQLite. With Supabase Postgres (the intended
production setup) no volume is needed — the database is external.

**Environment variables** (both services): everything in `.env.example` that
applies, with real values. At minimum:

```
OPEN_TRADE_ENVIRONMENT=production
OPEN_TRADE_DEBUG=false
OPEN_TRADE_DATABASE_URL=postgresql+psycopg://...   # Supabase pooler
OPEN_TRADE_JWT_SECRET=<48-byte random>
OPEN_TRADE_CORS_ORIGINS=https://<pages-domain>
OPEN_TRADE_TRUSTED_PROXY_COUNT=1
OPEN_TRADE_SENTRY_DSN=https://...
```

The API **refuses to boot** in production if the JWT secret is the development
default, is shorter than 32 characters, if debug is on, or if CORS contains a
wildcard. That is intentional: a misconfigured deploy fails loudly.

### Estimated cost

Railway bills by usage (vCPU-minute, GB-minute) on the Hobby plan, with a
$5/month minimum that includes $5 of usage credit.

| Service | Shape | Est. monthly |
| --- | --- | --- |
| API | 0.5 vCPU / 512 MB, always on | ~$5–8 |
| Worker | 0.25 vCPU / 256 MB, always on | ~$3–5 |
| Volume (only if SQLite) | 1 GB | ~$0.25 |
| **Total** | | **~$8–13 / month** |

These are estimates from Railway's published usage rates, not a quote.
**Provisioning paid resources requires explicit approval** — see
`docs/INTEGRATIONS.md` for the current status of each platform.

## 4. Supabase

1. Create a **new** project (do not reuse `open-platform` or `open-operations`).
2. Copy the connection string. Use the **pooler** host for the API and worker.
3. Apply migrations:

```bash
export OPEN_TRADE_DATABASE_URL="postgresql+psycopg://..."`
alembic upgrade head
```

4. Verify:

```sql
select count(*) from information_schema.tables where table_schema = 'public';
-- expect 21
```

5. Auth: the API issues its own JWTs (`apps/api/app/security.py`). Supabase Auth
   is available for the frontend session layer; the two must not both be treated
   as the source of truth for API authorization. The API validates its own token.

## 5. Cloudflare Pages

- Project: `open-trade-web`
- Root directory: `apps/web`
- Build command: `npm ci && npm run build -- --webpack`
- Build output directory: `out`
- Build variables: `OPEN_TRADE_PAGES_EXPORT=1` and `NEXT_PUBLIC_API_URL` set to the HTTPS API URL including `/api/v1`.

Pages reads `out/_headers`, copied from `apps/web/public/_headers` by Next.js.
The API and scheduler run separately. The Railway web image continues to use
Next.js standalone output by default.

Validate API health and an authenticated dashboard request before switching
traffic. Add the exact Pages origin to `OPEN_TRADE_CORS_ORIGINS` on the API,
and configure the approved OAuth callback before testing Google sign-in.

## 6. Release flow

```
commit ──▶ CI (lint, tests, scans, build, migrations, docker)
              │
              ▼
        pull request ──▶ PR Validation (summary comment, risk label)
              │
        approved merge to main
              ▼
        Release (staging) ──▶ versioned image to GHCR ──▶ deploy staging ──▶ smoke test
              │
        published release tag
              ▼
        Production Release ──▶ preflight (image + checks) ──▶ [human approval] ──▶ deploy ──▶ health
              │
        failure
              ▼
        Rollback ──▶ investigate ──▶ redeploy previous ──▶ verify ──▶ open incident issue
```

## 7. Rollback

Automatic on a failed `Production Release` or `Release (staging)` run, or manual:

```
Actions → Rollback → Run workflow → environment: production
```

It resolves the previous tag, verifies the image exists in GHCR, redeploys,
checks health, and opens an incident issue. It never rewrites history.

## 8. Verification checklist

- [ ] `GET /api/v1/health` returns `{"status":"ok","database":{"ok":true}}`
- [ ] `GET /api/v1/health/live` returns 200 (liveness, no DB dependency)
- [ ] `GET /api/v1/health/ready` returns 200 (readiness, DB dependency)
- [ ] `/docs` is **404** in production
- [ ] A response carries `X-Request-ID` and `X-Open-Trade-Simulated: true`
- [ ] Register → login → `GET /api/v1/auth/me` returns the user
- [ ] A `trader` calling `GET /api/v1/audit` gets **403**
- [ ] 11 rapid login attempts return **429** with `Retry-After`
- [ ] Frontend loads and reaches the API (no CORS error in the console)

## Recover an InsForge Open Trade database

Use a trusted PostgreSQL dump and an empty destination schema. The shared
InsForge dump includes provider and other application schemas. Extract the
Open Trade schema to a private file outside the repository:

```bash
python scripts/extract_open_trade_backup.py /path/to/backup.sql.gz /private/path/open_trade.sql
psql "$OPEN_TRADE_RESTORE_DSN" -X -v ON_ERROR_STOP=1 --single-transaction -f /private/path/open_trade.sql
```

The destination needs the source dump's owner and grant roles, an
`auth.jwt()` function for the imported RLS policies, and `pgcrypto` functions
accessible in `public` for the imported secret resolver. Check the destination
provider's equivalents in a rehearsal first. Keep `open_trade` out of exposed
Data API schemas. The restore creates the schema and fails if it already exists.
The restore DSN uses a PostgreSQL client URL, without the SQLAlchemy
`+psycopg` suffix.

Compare source and restored table counts before applying Alembic through the API
release, using `OPEN_TRADE_DB_SCHEMA=open_trade`. Keep the existing
`OPEN_TRADE_SECRETS_KEY` available for encrypted rows and preserve the
API and worker state volumes if they are recoverable. They contain paper
simulation state outside the PostgreSQL dump.

Validate the API, an authenticated portfolio read, and a single healthy
scheduler against the restored database before updating the dashboard origin.

## Auth0 sign-in

Create or reuse a Regular Web Application in the Auth0 tenant. Enable the
authorization-code grant and RS256 signing. Add the public dashboard's exact
`/login` URL to **Allowed Callback URLs**. The static dashboard returns the
authorization code to FastAPI, which performs the exchange and validates the
Auth0 ID token. Set these API environment variables:

- `OPEN_TRADE_OAUTH_AUTH0_ISSUER` to the tenant's HTTPS issuer, including its trailing slash.
- `OPEN_TRADE_OAUTH_AUTH0_CLIENT_ID` and `OPEN_TRADE_OAUTH_AUTH0_CLIENT_SECRET` from the Auth0 application.
- `OPEN_TRADE_OAUTH_REDIRECT_URI` to the same registered `/login` callback.

Store the client secret on the API server. Use separate Auth0 applications for
local and production callbacks. On an account already restored from backup,
sign in using its existing method, then select **Link Auth0** in the profile.
Auth0 sign-in never attaches a new identity to an existing account by email.
An existing account's app-level MFA requirements still apply. Validate a new
sign-in and an existing-account link on the final dashboard origin before
changing production callbacks.

## Cloudflare migration boundary

Pages serves the static dashboard and R2 can hold objects. The existing
FastAPI process, its PostgreSQL schema, and the standalone scheduler need
a backend runtime and a PostgreSQL database. Hyperdrive can connect to an
existing PostgreSQL server, while D1 uses SQLite semantics. A Workers and
D1 replacement requires porting the database access, transaction behavior,
scheduler and API, then comparing restored data and results against PostgreSQL.
Running the existing containers on Cloudflare requires Workers Paid.

## Run the backend on an existing Docker host

A host you already operate can run PostgreSQL and the API scheduler without
a new hosting subscription. Cloudflare Pages serves the dashboard, and a
named Cloudflare Tunnel routes the API hostname to `http://api:8000`. This
requires an always-on Docker host and a hostname in your Cloudflare account.
The host and any domain registration are separate from Cloudflare's free
Pages and Tunnel tiers.

1. Copy `deploy/self-hosted/compose.env.example` and `api.env.example` to
   `compose.env` and `api.env` in that directory. Use the API image digest
   from a verified Docker Hub release. Supply a URL-safe database password.
   Keep the original encryption key for restored ciphertext. Set CORS to the
   exact dashboard origin, set the Auth0 callback to its `/login` URL, and
   supply the Composio key and Sentry DSN to the API only.
2. Start only PostgreSQL. On a fresh database, stream the initialization SQL
   to create the roles and functions needed by the scoped InsForge dump.

   ```bash
   docker compose --env-file deploy/self-hosted/compose.env -f compose.self-hosted.yml up -d --wait db
   docker compose --env-file deploy/self-hosted/compose.env -f compose.self-hosted.yml exec -T db \
     psql -X -U postgres -d open_trade -v ON_ERROR_STOP=1 --single-transaction \
     < deploy/self-hosted/postgres-bootstrap.sql
   docker compose --env-file deploy/self-hosted/compose.env -f compose.self-hosted.yml exec -T db \
     psql -X -U postgres -d open_trade -v ON_ERROR_STOP=1 --single-transaction \
     < /private/path/open_trade.sql
   ```

   Compare the restored table counts and migrate the saved simulation state
   into the `state` volume before starting the API. The API release applies
   Alembic at startup and runs one scheduler in the API process.

3. Start and verify the API before publishing any hostname.

   ```bash
   docker compose --env-file deploy/self-hosted/compose.env -f compose.self-hosted.yml up -d --wait api
   ```

4. Create a named tunnel with the API hostname routed to `http://api:8000`
   and store its token in `compose.env`. Start the `edge` profile, verify
   public API readiness, and set the Pages build's API URL to that hostname
   with `/api/v1`. Test Auth0 sign-in, the authenticated Composio health
   endpoint, and Sentry event delivery before switching production traffic.
