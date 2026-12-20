# Open Trade — Agent Knowledge Base

Durable lessons extracted from the repository's merged PRs, fixed defects and incident history.
Scope: `hillstreet-ph/open-trade`, main branch, PRs #63–#82 (2026-11-17 → 2026-11-19).

**Boundary reminder for every entry below:** paper trading only. No live orders, no real funds,
no withdrawals, no transfers, no leverage, no exchange private key. Never revoke, rotate or delete
a credential. Never modify the Railway projects `open-box` or `open-system`.

**No secret values appear in this document.** Where a credential shape is discussed (e.g. a token
prefix), only the public prefix is named, never a value.

---

## 1. `ci-ok-gate-must-match-its-needs-list`

**Title:** An aggregate gate must be derived from its `needs` list, not hand-written beside it.

`ci-ok` in `ci.yml` is the single required status check for branch protection. It declared
`needs: [python, python-security, workflows, web, secrets, migrations, docker, container-smoke]`
and echoed every result — but its failure condition omitted `python-security`. A bandit (SAST)
failure therefore left `ci-ok` green: the required check passed while a security scan was red.
Fixed in PR #74 by adding the missing clause.

**Rule:** when a job aggregates other jobs, the failure condition must be generated from the same
list as `needs`, or a test must assert the two agree. A gate that names a job it does not check is
worse than no gate, because it reports success.

---

## 2. `deploy-must-wait-for-ci-on-the-exact-sha`

**Title:** A deploy that runs in parallel with CI ships unverified commits.

`docker-publish.yml` triggered on push to `main` at the same time as CI, so it could deploy a
commit whose checks were still running or had already failed. PR #81 added a `verify` job that
waits for the `CI OK` check run on `${{ github.sha }}` and fails on red, missing or timeout;
`deploy` now `needs: [meta, build, verify]`.

**Rule:** deployment is downstream of verification, never a sibling of it. Gate on the exact SHA,
and re-read that SHA immediately before the irreversible step — a green result on a moved head is
not a green result.

---

## 3. `missing-configuration-must-fail-not-warn`

**Title:** A gate whose input is absent must fail, never exit 0.

The post-deploy health probe treated an unset `PUBLIC_API_URL` as a warning and exited 0, so the
only verification of a production release could silently not run. `production.yml` did the same
with `PRODUCTION_API_URL`. Both were made hard failures in PRs #78 and #81.

**Rule:** "I could not check" and "the check passed" must never produce the same exit code. If a
gate cannot run because its configuration is missing, that is a failure of the gate.

---

## 4. `a-gate-must-be-proven-to-fail`

**Title:** Every gate needs a negative test — feed it a bad payload and watch it go red.

Two shell gates were dead for their entire lives. `docker-publish.yml` ran
`python3 -c "..." x| { ...; continue; }` — `x|` is not `||`, so bash parsed a pipeline into a brace
group and `continue` outside a loop is fatal; the step printed "Health OK" and exited 0 whatever
the payload said. `production.yml` had no `set -e` and ran the probe as a bare command, so a
degraded service passed. Both fixed in PR #78.

**Rule:** extract the gate's shell block and run it against a healthy *and* a degraded payload
before merging. A check that has never been observed failing is an assumption, not a check.

---

## 5. `use-the-checks-api-not-combined-status`

**Title:** `getCombinedStatusForRef` cannot see GitHub Actions results.

`production.yml`'s preflight called `repos.getCombinedStatusForRef` and failed only on
`failure`/`error`. That endpoint returns *legacy commit statuses*; Actions reports through the
Checks API, so for a commit whose only results are check runs it returns `state: "pending"` with an
empty `statuses` array — neither failure nor error. The gate passed without verifying anything.
PR #75 replaced it with `checks.listCheckRunsForRef`, requiring the `CI OK` run to be present and
successful.

**Rule:** require the named check to be *present and successful*. Absence of a result is not a
pass, and "pending" is not "fine".

---

## 6. `migrated-targets-leave-stale-references`

**Title:** When a registry or deploy target moves, grep every workflow for the old one.

`production.yml` still set `REGISTRY: ghcr.io` and inspected `ghcr.io/.../api:<tag>` long after
`release.yml` and `docker-publish.yml` had migrated to Docker Hub (`hillstreet/open-trade`). The
preflight could never have passed. Fixed in PR #75.

**Rule:** a migration is not done when the new path works — it is done when no file still names the
old one. Grep the whole `.github/` tree for the retired host, image name or service id.

---

## 7. `normalise-base-urls-before-appending-paths`

**Title:** Never assume a configured base URL lacks the path you are about to add.

`PUBLIC_API_URL` already ends in `/api/v1` in this repo. `production.yml` hardcoded
`"$PRODUCTION_API_URL/api/v1/health"`, producing `/api/v1/api/v1/health` → HTTP 404 against the
live backend. `docker-publish.yml` and `release.yml` already normalised it with a
`case "$API" in */api/v1)` guard; `production.yml` did not. Fixed in PR #76.

**Rule:** normalise with a `case` guard before appending a path, and reuse the same helper in every
workflow. A doubled path fails as a 404, which reads like "service down" and sends you debugging
the wrong thing.

---

## 8. `railway-cli-rejects-workspace-tokens`

**Title:** Deploy through the Railway GraphQL API, not the CLI.

`production.yml` was the only workflow still calling `railway up`. Both scripts in
`.github/scripts/` document in their own docstrings that the CLI rejects a workspace token
(prefix `rlwy_wksp_`) with "Invalid RAILWAY_TOKEN", while the public GraphQL API accepts the same
token — which is why `railway_deploy.py` and `railway_point_tag.py` talk to the API directly. The
deploy step would have failed on the first published release, *after* the preflight had passed.
Fixed in PR #76 by calling the existing tag-based script.

**Rule:** when a tool's own scripts document why they avoid a CLI, do not reintroduce the CLI. And
prefer failing in preflight over failing after preflight.

---

## 9. `optimisations-must-not-gate-the-build`

**Title:** A cache write is an optimisation; it must never turn a produced artifact into a red check.

Run 44607250211: the Docker image built fine — all 13 Dockerfile steps `DONE`, image exported to
the local store — then the job failed in the post-build step with
`ERROR: failed to solve: error writing layer blob: not_found` while exporting to the GitHub Actions
cache. PR #79 set `cache-to: type=gha,mode=max,ignore-error=true`.

**Rule:** anything that is not the deliverable (cache export, telemetry upload, artifact retention)
must be non-fatal. Read the failing step's name before believing the build failed.

---

## 10. `never-mix-shallow-and-full-fetches`

**Title:** A `--depth=1` fetch of the base branch destroys the merge base.

`pr-validation.yml` checked out with `fetch-depth: 0`, then re-fetched `origin/main` with
`--depth=1`. Grafting a shallow boundary onto the base severs the common ancestor, so
`git diff origin/main...HEAD` died with `fatal: origin/main...HEAD: no merge base` (exit 128) —
after lint and all 470 tests had passed. PR #79 dropped the shallow fetch and added a two-dot
fallback with a `::warning::`.

**Rule:** pick one history depth per job. If a three-dot diff is needed, the base must be fetched
at full depth; if a merge base is genuinely absent, degrade loudly rather than crash.

---

## 11. `convert-floats-to-decimal-at-the-boundary`

**Title:** Money arithmetic stays `Decimal`; convert where the float enters, not inside the maths.

`Candle.close` is a float (it arrives as JSON), but `buy_low_sell_high_signal` did its arithmetic
in `Decimal` and started with `sum(window, Decimal("0"))`. The first candle raised
`TypeError: unsupported operand type(s) for +: 'decimal.Decimal' and 'float'`. Six
`agent.auto_trade` events exhausted all five retries and went `dead`. **The automated paper-trading
loop had never placed a single simulated order.** Fixed in PR #66 with
`Decimal(str(c.close))` at the boundary.

**Rule:** convert at the edge with `Decimal(str(x))` — never `Decimal(float)`, which carries the
binary error in. Keep the signal function Decimal-only so the type error cannot hide inside it.

---

## 12. `health-green-is-not-work-happening`

**Title:** Process health does not prove the loop is doing anything.

For the entire life of the auto-trade defect above, the scheduler was enabled and reporting
healthy, `/api/v1/health` returned 200, and the WebSocket feed was live. The only place the failure
was visible was the agent event queue: `done` climbing while `dead` accumulated.

**Rule:** every background loop needs a liveness signal that proves *work happened* — last
successful cycle timestamp, orders placed in the window, dead-event count — not just "the process
is up". Check the queue, not only the health endpoint.

---

## 13. `every-required-permission-must-be-held-by-a-role`

**Title:** A route guarded by a permission no role holds is unreachable for everyone, including admin.

`/profile/login-activity` required `profile:read` and `/profile/sessions/{id}/revoke` required
`profile:write`, but neither string appeared in `ROLE_PERMISSIONS` for any role. Both answered 403
to every account. CI missed it because the suite tested `/profile/sessions`, which uses the plain
`CurrentUser` dependency. PR #69 added the permissions and a test that walks every router, extracts
each `require_permission("...")` argument, and fails when a permission is held by no role.

**Rule:** keep that catalogue test. It also guards its own premise (that routers actually declare
permissions) so a refactor of the helper cannot make the scan pass vacuously.

---

## 14. `commit-before-raising-when-the-record-is-the-point`

**Title:** `flush()` then `raise` discards the row you just wrote.

`login()` wrote the failed-sign-in row with `db.flush()` and then raised `401`. `get_db` rolls the
session back on any exception, so both the login-activity row and the audit row were discarded —
password guessing was invisible to the account owner. A disabled-account attempt took the identical
path. Fixed in PR #67 by committing before raising.

**Rule:** when the record *is* the security control (failed logins, denials, lockouts), commit it
before the exception unwinds the session. `flush` is not persistence.

---

## 15. `column-width-must-fit-every-literal`

**Title:** A `varchar(16)` column and a 23-character outcome is a 500 with no audit trail.

`audit_logs.outcome` was `varchar(16)` while the login path wrote `mfa_enrollment_required`
(23 chars). The insert raised `StringDataRightTruncation` inside `record_audit` and surfaced as a
bare HTTP 500 — with no audit row, because that insert was what failed. Migration `a9c3e7f10b52`
widened it to 32. Truncating the value would have silently turned one distinct state into another.

**Rule:** a test must compare every outcome literal the code writes against the column width. Widen
the column; never truncate a state name, because the truncated value is a *different* state.

---

## 16. `every-issued-credential-needs-a-route-that-accepts-it`

**Title:** A challenge token no endpoint accepts is a hard lockout.

`login` refused to issue a session to an MFA-mandatory account that had not enrolled — correct —
but `/mfa/enroll` required a normal session, so the only credential such a user could obtain (the
short-lived challenge token) was accepted by no enrollment route. The dashboard sent them to
`/settings/profile`, where every call answered 401. There was no way out through the UI at all.
PR #70 made `/mfa/enroll` and `/mfa/enroll/confirm` accept either a bearer token or the
`X-MFA-Challenge` token, on those two routes only.

**Rule:** for every credential you can issue, name the route that consumes it and the state it
resolves. A token that unlocks nothing is a dead end, not a security control.

---

## 17. `translate-ids-at-the-persistence-boundary`

**Title:** Two id schemes in one system means every cross-reference is silently wrong.

The simulation engine mints `ord-<hex>`; the ORM mints `ord_<hex>`. `persist_ledger` copied the
engine id straight through, so **no ledger reference had ever matched a row in `orders`** — a cash
movement could not be joined back to the order that caused it. `persist_new_fills` already solved
this by matching on `client_order_id`; `persist_ledger` did not. Fixed in PR #68.

**Rule:** translate at the boundary through the natural key, and add a test asserting the two id
schemes really do differ — otherwise the translation can become a no-op and the other tests pass
for the wrong reason.

---

## 18. `one-serialiser-per-payload-shape`

**Title:** Never `getattr` a field that does not exist; reuse the model's own `to_dict()`.

The inbound MCP `get_risk` tool built each check with `getattr(c, "code", None)`, but `RiskCheck`
has no `code` field — it has `rule`, `severity`, `message`, `observed`, `threshold`, `passed`. Every
check an external agent received was `{"code": null, "severity": ..., "message": ...}`: `rule` and
`passed` silently dropped, so the agent could not tell which rule fired or whether it passed.
PR #82 routed both the MCP tool and `/risk/summary` through `RiskCheck.to_dict()`.

**Rule:** one serialiser per payload shape, shared by every surface. `getattr(obj, "x", None)` on a
field you have not verified exists is a silent data-loss bug, not defensive coding.

---

## 19. `every-state-machine-state-needs-an-exit`

**Title:** A status you can enter but never leave is a lie on the page.

`connect` set a connector to `pending_oauth` and returned. There was no authorize route to send the
user anywhere and no callback to receive the code, so the Composio connector could never leave that
state and the Integrations page showed "last sync never" forever. PR #80 added
`GET /{provider}/authorize`, `POST /{provider}/callback` (checking the `state` issued at connect
time), a `sync` that refuses on a non-connected connector, and a `probe` that really calls an
outbound server's `tools/list`.

**Rule:** for every state a record can enter, name the transition out of it. Report an unconfigured
provider as `not_configured` with a reason — never as a connection that does not exist, and never
stamp a sync time on a dead connector.

---

## 20. `major-dependency-bumps-land-with-their-code-changes`

**Title:** A Dependabot major bump is a code change, not a version string.

Three bumps each broke the build differently: `lucide-react` 1.x dropped brand icons
(`TS2305: no exported member 'Github'`); `typescript` 7.0 rejected the side-effect
`import './globals.css'` without a prior `next build`; `next` 16.4 fell outside `@sentry/nextjs` 8's
peer range and Sentry 11 moved `withSentryConfig` to a subpath. PR #63 applied all of them
*together with* the code changes they required (inline SVG mark, `types/css.d.ts`, Sentry 11.13).

**Rule:** never merge a major bump on the strength of the version number. Land it with the code it
forces, in one PR, verified by `tsc --noEmit` and a real `npm run build`.

---

## 21. `stale-dependabot-prs-after-a-build-config-move`

**Title:** When the build config moves, the bot's PRs point at a file that no longer exists.

PR #2 was permanently `mergeable: false` / `dirty` because it edited `apps/api/requirements.txt`,
which returns 404 on `main` — the project had moved to `apps/api/pyproject.toml`. It was stale, not
broken, and no agent tool could comment or close it.

**Rule:** after moving a dependency manifest, sweep open Dependabot PRs for the retired path and
have a maintainer comment `@dependabot recreate` or close them. A permanently red PR trains people
to ignore red.

---

## 22. `surgical-diffs-avoid-false-security-findings`

**Title:** A whole-file rewrite re-attributes old findings as new alerts.

The first attempt at removing the two-factor prompt rewrote `app/login/page.tsx` entirely, shifting
every line. CodeQL then reported a *pre-existing* OAuth `sessionStorage` finding as a new
high-severity alert on that PR. PR #77 rebuilt the change as a surgical edit — 71 deletions,
8 additions, OAuth lines byte-identical to `main`.

**Rule:** edit the lines you mean to change. A rewrite is not a style choice when a scanner
attributes findings by line; it manufactures review noise and can block a correct fix.

---

## 23. `the-paper-boundary-is-a-test-not-a-promise`

**Title:** Dead code that violates the stated boundary is still a violation.

`binance_spot_orders.py` merged to `main` from `feature/binance-spot-execution`: it held an API key
and secret, HMAC-SHA256 signed the query string, and POSTed to `/api/v3/order`. Nothing imported it
— no router, no service, no worker — but the repo's own `test_gate8_security_deploy.py` caught it
and failed the suite. PR #73 removed the module; the branch still exists, so the work was not lost.

**Rule:** keep the source-scanning safety test and treat its failure as a real defect, not a false
positive. "Unreachable" is not "harmless" when the product's claim is that the capability does not
exist. Enforce the boundary declaratively at every new ingress — the MCP gateway's `_assert_safe`
(every tool declares `read` or `paper`, live-sounding names refused) is the pattern to copy.

---

## 24. `tests-must-not-depend-on-a-live-vendor`

**Title:** A test that quotes a live rate fails for reasons unrelated to the code.

Registration funds `PHP 500 / fx_rate`. The default provider is `live`, so funded capital drifted
with the real PHP/USDT rate — 8.547 USDT at a static 58.50 versus 7.866 at a live 63.56 — and two
`gate3` assertions failed for reasons unrelated to any change. The app already ships a `static`
provider; the harness now pins `OPEN_TRADE_FX_PROVIDER=static`.

**Rule:** pin every external provider in the test harness. A test whose result depends on the
market, the clock or a third-party API is a flaky test wearing a deterministic costume.

---

## 25. `distinguish-infrastructure-failure-from-code-failure`

**Title:** A red build is not automatically a code defect — and a green one is not automatically a pass.

Red builds on this repo were attributed to GitHub Actions billing exhaustion (61,106 minutes used
against a 2,000-minute free allowance; every job failed before starting). That was correct at the
time. Once billing was restored, CI actually executed — and a real defect surfaced immediately:
`ModuleNotFoundError: No module named 'pyotp'`, which killed pytest during *collection*, so no test
in the suite had ever run.

**Rule:** read the failure's first line before diagnosing. "Job failed before starting" is infra;
"collection error" is a dependency; "assertion failed" is code. After infra is fixed, re-run
everything — the outage may have been masking real defects.

---

## 26. `declare-test-dependencies-where-the-tests-live`

**Title:** A dependency that exists only as a CI one-liner is a local-development trap.

`tests/test_mfa_enrollment_lockout.py` imported `pyotp` at module level, but the CI install line
never provided it. PR #73 added it to `ci.yml` **and** to the `dev` extra in
`apps/api/pyproject.toml`, so `pip install -e apps/api[dev]` works too. PR Validation had its own
separate install line with the same gap and needed the same fix.

**Rule:** declare test dependencies in the manifest's dev extra, then let every workflow install
from the manifest. Two workflows with two hand-maintained install lines will drift.

---

## 27. `a-gate-that-has-never-passed-is-not-a-gate`

**Title:** Verify each check can succeed, not only that it exists.

The web typecheck step ran `nxp tsc --noEmit` — a typo for `npx`. It exited 127
("nxp: command not found") and could never have passed, so the typecheck gate had been dead since
it was written. `actions/upload-artifact@v2` targeted the retired Node 12 runner and failed
actionlint for the same reason: nobody had run it. Both fixed in PR #73.

**Rule:** when CI starts executing after a long outage, expect to find gates that were never
functional. Fix the gate, then confirm it goes green on a known-good commit.

---

## 28. `the-build-must-report-its-own-version`

**Title:** If `/health` cannot name the deployed SHA, you cannot prove what is live.

The Dockerfile never declared `APP_VERSION` and `app/__init__.py` hard-coded `0.1.0`, while the
deploy actually ran `1.1.0-sha.8a8816d`. PR #78 made the image stamp and report its real build
version.

**Rule:** stamp the version at build time and expose it from `/health`. Every "is the fix live?"
question is unanswerable without it, and a hard-coded version string is worse than none because it
looks like an answer.

---

## 29. `label-claims-verified-inspected-or-not-run`

**Title:** Say which claims you executed and which you only read.

Nearly every PR in this window carries an explicit split: *verified* (actionlint exit 0 on the
committed bytes, the shell condition exercised against both payloads, `pytest` 467 passed,
`tsc --noEmit` clean, `npm run build` 24 routes), *inspected only* (a workflow that has never run
because it needs a published release), *not run* (no local Postgres, no live Railway deploy, no
browser render). That discipline is why the latent defects above were findable at all.

**Rule:** never call an unexecuted workflow, an unrendered page or an unqueried table "verified".
State the boundary of the check next to the claim it limits. A PR that says "inspected only" is
more trustworthy than one that says "done".

---

## 30. `prefer-failing-in-preflight-over-failing-after-it`

**Title:** Move every cheap check ahead of the expensive, irreversible step.

`production.yml`'s deploy step would have failed on the first published release — *after* the
preflight had already passed, which is the worst place to discover a defect. The same shape appears
in PR #76 (CLI vs API) and PR #75 (wrong registry): the preflight was checking a target that no
longer existed, so the real failure waited until deploy.

**Rule:** order checks cheapest-and-most-likely-to-fail first, and make the preflight exercise the
same mechanism the deploy will use. A preflight that tests a different path than the deploy is
theatre.

---

## Cross-cutting rules (apply to every run)

1. **Paper only.** No live order path, no exchange private key, no signed trading request, no
   withdrawal, no transfer, no leverage. If a change would create that capability, it does not
   belong on `main` — see entry 23.
2. **Never touch credentials.** No create, revoke, rotate or delete. Never print a secret value,
   and never write one into a document, a test or a log.
3. **Never touch `open-box` / `open-system`.** This repo's workflows use only
   `RAILWAY_ENVIRONMENT_ID` / `SVC_*` for the open-trade project.
4. **A gate is only a gate if you have seen it fail.** Entries 1, 4, 5, 27.
5. **Health is not work.** Entries 11, 12.
6. **One serialiser, one id scheme, one source of truth per fact.** Entries 17, 18.
7. **Say what you did not check.** Entry 29.

---

*Compiled 2026-11-20 from merged PRs #63–#82 and the incident history of `hillstreet-ph/open-trade`.
No secret values are included. Paper trading only.*
