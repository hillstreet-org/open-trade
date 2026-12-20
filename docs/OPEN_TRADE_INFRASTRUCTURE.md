# Open Trade infrastructure inventory & acceptance report

Scope: **open-trade only** (`hoopstreet.space`). Other projects are untouched.
Standard: Multi-Project Autonomous Setup Master Prompt (canonical naming,
free-first, verify-before-claim). Date basis: 2026-12-13 (Asia/Manila).

## Inventory (verified by tool output, not assumed)

| Area | Existing resource | Canonical name check |
|---|---|---|
| GitHub | `hillstreet-org/open-trade`, default `main`, CI workflows active | correct org/repo |
| Domains | `hoopstreet.space` (apex CNAME Railway), `www` → apex 301, `app.hoopstreet.space` CNAME Railway, `clerk.`/`accounts.` Clerk | retained, unchanged |
| Hosting | Railway project `open-trade`: `open-trade-web`, `open-trade-api` (online) | services match `{project}-web`/`{project}-api`; no Workers needed |
| D1 | `open-trade-db` (`35828bcc…`) in use by API | `{project}-db` ✓ preserved |
| R2 (app) | bucket `open-trade-os` exists canonical, but **no R2 env vars on the API** → storage disabled in prod | `{project}-os` ✓ exists, wiring pending (see Blockers) |
| R2 (backups) | `master-backups-os/open-trade/…` with D1 dump + sha256 manifest | checksum **verified** 2026-12-13 (266,825 bytes, sha256 match) |
| KV / Workers / AE / Artifacts | none for open-trade | NOT REQUIRED (app does not use them; do not create for symmetry) |
| Clerk | app `app_3N95Km45RkMHA9de5ozsvq8RlOs`, prod `ins_3N95KhCPMy3kFKTZSCmBTN7SpOz`, frontend `clerk.hoopstreet.space`, JWKS RS256 3072-bit both instances | single app, no duplicates |
| AI providers | OpenRouter free rotation code deployed; secret resolution exact-ref → conventional env (`OPENROUTER_API_KEY`, `NVIDIA_API_KEY`) | keys must be set by operator in Railway (see Blockers) |
| Paper automation | scheduler on (tick 60s), agent Enabled/auto, auto-trade on, analytics jobs off | simulated fills only |

## Naming drift (recorded, not renamed)

- Prod R2 bucket env default in examples (`open-trade-storage`) differs from
  the real canonical bucket (`open-trade-os`). Fix by setting the env var to
  the existing bucket — never rename the production bucket blindly.
- Railway service names (`open-trade-web/-api`) are the deployed truth;
  Cloudflare Worker naming (`{project}-app` etc.) is NOT REQUIRED here.

## Acceptance (§13) for open-trade

| Area | Status | Evidence |
|---|---|---|
| GitHub | COMPLETE | PRs #168/#170/#172/#174/#176/#178 merged; #183 open |
| Cloudflare | COMPLETE | DNS/TLS verified for apex/www/app/clerk; D1+R2 inventoried |
| Clerk | BLOCKED (partial) | Email auth verified live; prod Google needs custom OAuth credentials in dashboard |
| DNS | COMPLETE | records above; `app.` cert VALID |
| Application | COMPLETE | apex landing + app served, screenshot-verified |
| API | COMPLETE | health 200, scheduler on, CORS includes app origin |
| MCP | IN PROGRESS | hsorg main has MCP routes; prod original source does not (port pending) |
| Database | COMPLETE | D1 in use, integrity via backup checksum |
| Storage | BLOCKED (partial) | bucket exists; API R2 env vars unset → storage off until operator sets endpoint+keys |
| Docker | COMPLETE | images build/deploy via Railway (npm ci pinned) |
| Integrations | BLOCKED (partial) | Clerk ✓; OpenRouter/NVIDIA keys pending operator-set vars |
| CI/CD | IN PROGRESS | PR #183 CI queued at report time |
| Deployment | COMPLETE | Railway web+api SUCCESS, prod curl/browser verified |
| Backups | COMPLETE | D1 dump + manifest in `master-backups-os`, sha256 verified |
| Janitor | NOT REQUIRED (fleet) | central bucket exists; retention policy is fleet-level, no auto-delete enabled here |
| Security | COMPLETE | no-live tests pass; no secrets in repo; pasted secrets flagged for rotation |
| Documentation | COMPLETE | naming, designs, this inventory |
| Cleanup | COMPLETE | merged duplicate worktrees/branches removed; historical `pr_*` scratch kept (unmerged work) |

Completion is **not** claimed as 100%: Clerk Google credentials, R2 env
wiring, AI provider keys, MCP port, and PR #183 CI are the open items above.
