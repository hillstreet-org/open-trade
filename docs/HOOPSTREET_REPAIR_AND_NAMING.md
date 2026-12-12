# HoopStreet / Open Trade: repair and naming standard

Status: DRAFT. No DNS, storage, database, billing or production deployment has
been changed. A desired name is not evidence that a resource already exists.

## Identity

- GitHub remains `hillstreet-org/open-trade`; the supplied old/new organization
  URLs are identical. No organization transfer or duplicate repository is needed.
- Open Trade's domain is **hoopstreet.space**, not hillstreet.space.
- Public: `hoopstreet.space`; application: `app.hoopstreet.space`.
- Proposed API alias: `api.hoopstreet.space`. Until DNS/TLS and CORS are verified,
  preserve the existing `open-trade-api-production.up.railway.app` backend.
- `mcp`, `hooks`, `docs` and `status` subdomains are optional, only when a real
  service requires them. Never create empty services just to populate a template.
- Double dots are invalid hostnames. Normalize examples such as `mcp..example`
  to `mcp.example`. Never edit Google's provider-owned sign-in hostname.
- `/signin`, `/signup`, and `/api/auth/callback` are application routes, not DNS
  resources. Preserve the existing Clerk callback contract and registered URLs;
  validate state/PKCE and allowlist callback destinations before any route change.
- A commercial owner console (`admin.open-connect.site`) belongs to Open Connect.
  Do not create an admin deployment for every personal project by default.

## Existing evidence (2026-12-12; read-only audit)

- Cloudflare returned nine active zones, all on Free Website plans, including
  hoopstreet.space, hillstreet.space, open-connect.site, open-box.space,
  open-teleset.site, fsmarketing.pro and masterkanorcase.online.
- Account discovery failed with an authentication-header error. Worker/Pages,
  D1, KV, R2 inventories and account-level billing are NOT yet verified.
  A free zone does not prove that every account product or usage is free.
- Two Railway projects are named open-trade. The running HoopStreet services
  belong to project b3b14308-133e-4144-a459-a3714384f355. Existing repository
  Actions variables target the older project 0f26d620-b999-4158-b976-1641b685be93.
- The old API/worker fail during migration with a PostgreSQL SSL connection
  error; changing names or retrying the same deployment is not a database repair.
- The running HoopStreet API uses D1 and Clerk configuration absent from this
  repository's backend. Do not overwrite it until its source, identity handling,
  persistence and migrations are reproduced and restore-tested.

`deploy/hoopstreet.production.json` records verified Railway IDs, not credentials.
Its `source_parity_verified` remains false. Both deployment scripts must call
`hoopstreet_target.verify_target()` before any network mutation. It rejects
stale IDs, the legacy worker, missing runtime support and missing exact-SHA
approval. This is a protective repair, not a claim that deployment is ready.

## Resource names (desired; inventory before creation)

| Purpose | Name |
|---|---|
| App (Workers OR Pages, according to architecture) | open-trade-app |
| Worker, only if separately required | open-trade-worker |
| R2, only if needed | open-trade-os |
| KV, only if needed | open-trade-wk |
| D1 | open-trade-db |
| Artifact label, only if the actual product supports it | open-trade-af |

`deploy/open-trade.standard.json` is declarative policy, not provisioning code.
Keep stable resource IDs and bindings where possible. A similarly named resource
is not automatically a duplicate; inspect bindings, data, routes and consumers.
Do not move a Python/FastAPI workload to Workers merely to rename it.

## Backups and janitor

- Proposed shared R2 bucket: `master-backups-os`, with per-project prefixes such
  as `open-trade-os/`, `open-box-os/`, and `open-connect-os/`.
- R2 supports object prefixes. KV supports key prefixes, not folders. D1 has no
  database folders: store database exports in the project's R2 backup prefix.
- Do not create `master-backups-db` or `master-backups-wk` as pretend folder
  containers. Retain only products actually required by the architecture.
- Backups need checksums, encryption/access isolation, completion markers,
  tested restoration and a recorded source database/resource ID.
- Janitor is disabled and dry-run by default. Retention duration and spend caps
  require owner approval. Never delete pinned, unverified or incomplete copies,
  or the last two verified restore points. Suspend cleanup after backup failures.
- Artifact retention is configured on the actual CI/registry product; do not
  assume a Cloudflare product named Artifacts exists with folder semantics.

## Migration and deletion gate

1. Finish account/resource inventory and map old IDs to desired names.
2. Export data and configuration; verify checksums and restore in isolation.
3. Reconcile production source, Clerk, D1 schema, secrets and callbacks.
4. Validate app/API health, authenticated reads, CORS, DNS/TLS, binding IDs,
   row/object counts, callback flows and rollback. Use a representative soak.
5. Get explicit approval for the exact cutover actions; deploy gradually.
6. After successful validation and rollback window, list exact obsolete IDs and
   obtain separate deletion confirmation. No deletion in this PR.

## Cost boundary

Free-first; no new paid AI, Images/Stream, Analytics Engine, Basin or compute
products without a demonstrated need and approval. Existing storage/database/KV
exceptions still need budgets. Do not cancel shared plans before dependency and
impact review. Usage, limits and charges must be measured, never called free
merely because a zone is Free Website.

## Rollout to other projects

Use the same suffix convention for open-connect, open-box, open-teleset,
hillstreet and fsmarketing, but preserve each existing project's actual domain
and resource IDs until inventoried. Resolve `master-kanoe-case` against the real
repository/domain before renaming anything. This PR changes Open Trade only.

## Trading boundary

This naming/deployment repair does NOT implement exchange execution or private
account sync, and must never relabel paper balances or fills as real. Live
trading requires a separate reviewed adapter, approved risk limits, verified
credentials, exchange reconciliation and explicit activation approval.
