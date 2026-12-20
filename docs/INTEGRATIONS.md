# Integration Map

What each integration is for, how it authenticates, and its **verified** state.

> "Verified" below means a real API call was made and returned success. Anything
> not verified is marked as such — it is not assumed to work.

---

## Summary

| Integration | Purpose | Auth method | Verified |
| --- | --- | --- | --- |
| GitHub | source, CI/CD control plane | OAuth app connection | ✅ repo read + admin confirmed |
| Supabase | Postgres + Auth | OAuth app connection | ✅ org + project list confirmed |
| Sentry | error tracking | OAuth app connection | ✅ org reachable |
| Linear | issue tracking | OAuth app connection | ✅ team reachable |
| Railway | API + worker hosting | project token (secret) | ❌ no connector available |
| Cloudflare Pages | frontend hosting | API token (secret) | ❌ no connector available |
| Databricks | optional analytics | — | ⬜ not configured (optional) |

---

## GitHub

- **Repository:** `https://github.com/hillstreet-org/open-trade` (private)
- **Access:** admin confirmed on the authenticated account
- **Security posture already enabled on the repo:** secret scanning, push
  protection, secret scanning validity checks, Dependabot security updates,
  code security.
- **Used by:** every workflow in `.github/workflows/`.
- **Credentials:** the platform's OAuth connection. No personal access token is
  stored in this repository.

## Supabase

- **Organization:** `Kobeplay` (`qbromdeoidotfakgtsvj`)
- **Existing projects:** `open-platform`, `open-operations` — both healthy.
- **Open Trade project:** **not yet created.** These shared projects are *not*
  Open Trade databases and their schemas must not be modified.
- **Isolation requirement:** Open Trade gets its own project. Sharing a database
  with `open-platform` would couple two systems' migration histories and blast
  radius.
- **Used by:** `OPEN_TRADE_DATABASE_URL`, the maintenance workflow's backup and
  health checks.

## Sentry

- **Organization:** `hillstreet`
- **Wiring:** `apps/api/app/observability.py`. Optional — with no
  `OPEN_TRADE_SENTRY_DSN` the module is inert and the API boots normally.
- **Privacy:** `send_default_pii=False` and `max_request_body_size="never"`.
  Request bodies and headers are never sent, because this API handles
  credentials.
- **Release tagging:** `OPEN_TRADE_SENTRY_RELEASE` is set from the image version
  at build time.

## Linear

- **Used by:** `.github/workflows/incident.yml`, which creates an issue via the
  Linear GraphQL API when a runtime exception is reported.
- **Requires:** `LINEAR_API_KEY` secret and `LINEAR_TEAM_ID` variable. If either
  is missing the workflow warns and skips — it does not fail the run.

## Railway — blocked

No Railway connector exists in the available integration catalog, and no
Railway token is present in the environment. The repository is fully prepared
(`railway.json`, `railway.worker.json`, Dockerfile, health checks, restart
policies), but **the project cannot be created from here**.

To unblock: provide a project-scoped Railway token as the `RAILWAY_TOKEN`
secret, or connect Railway under Settings → Connectors.

## Cloudflare Pages — blocked

Same situation: no Cloudflare connector and no API token. `apps/web/wrangler.toml`
is ready, but the Pages project cannot be created from here.

To unblock: provide `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.

## Databricks — optional, not configured

Listed in the target architecture as an optional analytics sink. Nothing in the
codebase depends on it. No action taken.

---

## Credential policy

- No credential is committed to the repository. `.env` is git-ignored; only
  `.env.example` with placeholders is tracked.
- Runtime secrets live in platform secret stores and are injected as environment
  variables.
- **The previously shared Telegram bot token must be rotated before use and must
  not be added to any credential manager in its current form.** It is not
  present anywhere in this repository (verified by scan).
- Prefer OAuth connections or narrowly scoped service credentials. Do not use
  unrestricted personal tokens.
