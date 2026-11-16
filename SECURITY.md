# Security Policy

## Scope and posture

Open Trade is a **paper-trading** system. It is designed to run without any
live-trading capability:

- No real-money order submission.
- No Binance private, trading, or withdrawal API keys. Only public market-data
  endpoints are used.
- Every API response carries `X-Open-Trade-Simulated: true` and every payload
  includes `"simulated": true` so a consumer can never mistake simulated state
  for real state.

Any change that would introduce live order submission, a private exchange key,
or a real-money path is out of scope for this repository and must be rejected in
review.

## Reporting a vulnerability

Do **not** open a public issue for a security problem.

Report privately through GitHub's private vulnerability reporting on this
repository (Security → Report a vulnerability), or email the maintainers listed
in `CODEOWNERS`.

Please include:

- the affected component (API, web, worker, migration, workflow),
- a reproduction or proof of concept,
- the impact you believe it has,
- any suggested remediation.

We aim to acknowledge a report within 3 business days and to provide a
remediation plan within 10 business days. Please allow us that window before
any public disclosure.

## Supported versions

Only the current `main` branch and the most recent tagged release receive
security fixes. Older tags are not patched.

## Secret handling

- **No credentials in the repository.** `.env` files are git-ignored; only
  `.env.example` (names and safe placeholders) is committed.
- Secret scanning and push protection are enabled on the repository. A commit
  containing a recognised credential is rejected at push time.
- Runtime secrets live in the platform secret store (Railway variables,
  GitHub Actions secrets, Supabase project secrets) and are injected as
  environment variables. They are never written to disk or to logs.
- The API refuses to boot in production with a development JWT secret, a
  wildcard CORS origin, or debug mode enabled (see
  `apps/api/app/config.py::validate_for_runtime`).
- Rotate any credential that has ever been shared in a chat, ticket, or commit.
  A previously shared Telegram bot token must be rotated before use and must not
  be added to any credential manager in its current form.

## Controls in place

| Control | Where |
| --- | --- |
| Server-side secret management | platform secret stores; `config.py` validation at boot |
| RBAC | `apps/api/app/security.py`, role → permission map, enforced per route |
| Audit logging | `apps/api/app/audit.py`, append-only `audit_events` table |
| Dependency scanning | `.github/workflows/ci.yml` (pip-audit, npm audit), Dependabot |
| Static analysis | bandit + ruff in CI |
| Secret scanning | GitHub secret scanning + push protection, gitleaks in CI |
| Request validation | Pydantic v2 schemas on every request body and query |
| Rate limiting | `apps/api/app/ratelimit.py` (general + credential buckets) |
| Safe error handling | generic 500 body, detail only to logs/Sentry, request-id correlation |
| Transport | HTTPS terminated at the platform edge; HSTS at the CDN |
| Branch protection | required checks + review on `main` |

## Known limitations

- The rate limiter is **per process**, not distributed. With N replicas a client
  gets roughly N times the configured budget. Move the bucket to Redis before
  scaling past a couple of replicas.
- SQLite is the default local database. Production uses Postgres via Supabase;
  SQLite is not a supported production store.
