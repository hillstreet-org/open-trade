# Open Trade — Agent Knowledge Base (Part 2)

Durable lessons extracted from the repository's merged PRs, fixed defects and incident history.
Continues `docs/AGENT_KNOWLEDGE_BASE.md` (entries 1–30, PRs #63–#82).

Scope of this file: `hillstreet-ph/open-trade`, main branch, PRs #83–#107 (2026-11-19 → 2026-11-22).

**Boundary reminder for every entry below:** paper trading only. No live orders, no real funds,
no withdrawals, no transfers, no leverage, no exchange private key. Never revoke, rotate or delete
a credential. Never modify the Railway projects `open-box` or `open-system`.

---

## 31. `verify-the-api-method-exists-in-the-pinned-action`

**Title:** A gate that calls a method Octokit does not have fails unconditionally.

`docker-publish.yml`'s `verify` job and `production.yml`'s preflight both called
`github.rest.checks.listCheckRunsForRef`, which does not exist in Octokit. Every run died with
`TypeError: github.rest.checks.listCheckRunsForRef is not a function`, so the "CI OK" gate never
waited for or evaluated CI, and `deploy` (which `needs: verify`) was skipped on every push. The
correct method is `checks.listForRef` (GET `/repos/{owner}/{repo}/commits/{ref}/check-runs`).
Fixed in PR #84.

**Rule:** before relying on a client method, confirm it exists in the exact bundle the action pins
(grep the `actions/github-script@v9` bundle). A gate that throws on its first call is not a gate —
it is a permanent red.

## 32. `health-probe-must-follow-redirects`

**Title:** A probe that requires exactly 200 without `-L` reports a healthy app as down.

The web health gate fetched `${PUBLIC_APP_URL%/}` with plain `curl` (no `-L`) and required the
status code to be exactly `200`. The dashboard redirects `/` → `/market` with **307**, so the app
was healthy and the gate reported it down — `deploy` failed at "Verify web health" on every push.
PR #85 followed up to 3 redirects and kept the gate strict: final status `200` **and** a non-empty
body.

**Rule:** follow redirects in a health probe, and still require a real page (200 + non-empty body)
so a redirect to an error page cannot pass.

## 33. `http-200-is-not-health-gate-on-the-payload`

**Title:** `/health` answers 200 even when the service is degraded.

The post-rollback gate gated on `curl -fsS` alone (HTTP 200). `/api/v1/health` returns 200 even
when `status` is `degraded` or `database.ok` is `false`, so a rollback that left the service broken
would have been reported "Health OK after rollback". PR #87 gated on the payload instead:
`status == "ok"` **and** `database.ok == true`.

**Rule:** gate on the payload's own health fields, not the transport status code. A 200 is a fact
about the socket, not about the service.

## 34. `normalise-base-urls-everywhere-they-recur`

**Title:** The doubled `/api/v1` path recurred in a third workflow.

`rollback.yml` built `"$API_URL/api/v1/health"` while `vars.PUBLIC_API_URL` already ends in
`/api/v1`, producing `/api/v1/api/v1/health` → 404 (verified live). A *successful* rollback would
exhaust all 20 retries and open a false incident. PR #87 normalised it; PR #88 fixed the same class
in `maintenance.yml`'s drift check. This is the third occurrence of the defect first recorded in
entry 7.

**Rule:** when a defect class is found once, grep every workflow for the same pattern in the same
change. A fix in one file that leaves the same bug in two others is not a fix.

## 35. `pin-the-vendor-contract-and-raise-on-retirement`

**Title:** A retired vendor API version must raise, not return an empty list.

The Integrations page returned Composio's HTTP 410 "upgrade to v3 APIs" verbatim because the client
still called the retired v1 REST surface (`/api/v1/apps`, `/api/v1/connectedAccounts`, the v1
`/auth/authorize` URL). PR #96 rewrote the client against v3 (`/api/v3`, snake_case paths, the
`{items, next_cursor, total_pages}` envelope), made a missing key raise `ComposioNotConfigured`
(→409) instead of sending an empty credential, and made a non-2xx or malformed body raise
`ComposioError` (→502) rather than be swallowed into an empty list. Tests now pin the v3 base URL
and the 410 regression.

**Rule:** pin the vendor's version and response envelope with tests; a retired endpoint is an error,
never an empty result. Never echo a vendor error body — it can carry account identifiers.

## 36. `a-renamed-field-leaves-stale-consumers`

**Title:** Renaming a response field silently breaks every consumer that still reads the old name.

PR #96 replaced the `simulated: true` flag with `trading_mode: "paper"` across the API, the MCP
tools and the snapshot. But `maintenance.yml`'s drift gate still asserted `d.get("simulated") is not
True`, so it could never pass — every scheduled run would open a false "Configuration drift" issue
against a healthy paper-only service (fixed in PR #99). The Settings page read
`health.database.status` and `health.scheduler.running`, neither of which the API returns (it
returns `database.ok` and `scheduler.enabled`), so it showed "—" and "stopped" for a healthy system;
the frontend `Health` type still declared `simulated` and missed `fx`/`trading_mode` (PR #107).

**Rule:** a field rename is a cross-cutting change. Grep every consumer — workflows, tests,
frontend types, MCP payloads — for the old name in the same PR, and pin the frontend type to the
API schema so it cannot drift silently.

## 37. `ci-must-run-on-stacked-prs`

**Title:** Filtering `pull_request` by base branch leaves stacked PRs with no CI at all.

`ci.yml` had `pull_request: branches: [main, develop]`, which filters the **base** branch. PR #97's
base was PR #96's feature branch, so no CI workflow ever triggered: the 7 tests it fixed were never
executed, and the `CI OK` check run both merge paths require could never be produced. PR #98 dropped
the `branches:` filter from `pull_request` (keeping `push` limited to main/develop).

**Rule:** a stacked PR is where a fix gets the least review, so it is the last place to skip the
gate. Never filter CI by base branch.

## 38. `two-workflows-one-policy-the-actor-wins`

**Title:** When two workflows enforce the same policy, the one that performs the action wins.

`auto-merge.yml` merged any same-repo, non-draft PR into `main` as soon as a `CI OK` check run was
green — no risk assessment, no label. `pr-validation.yml` documented and enforced the opposite
(high-risk paths need human review; low-risk needs the `automerge-approved` label). Because
`auto-merge.yml` is the workflow that actually merges, its looser policy won in practice. PR #100
made `auto-merge.yml` apply the same risk+label policy, and the merge step now also requires
`steps.policy.outputs.proceed == 'true'` so a refusal cannot fall through.

**Rule:** one policy, one implementation. If two workflows state the same rule, make them share it —
and make the gate strictly stricter, never looser.

## 39. `a-pipeline-reports-its-last-command`

**Title:** `| tee` swallows the exit status of the command that matters.

`maintenance.yml` piped every real check into `tee -a "$GITHUB_STEP_SUMMARY"`. A shell pipeline
reports the exit status of its **last** command, and `tee` exits 0 — so `raise SystemExit("DRIFT:
...")` in `config-drift` and a failing `alembic` in `database-health` both reported success. The
drift gate and the migration check could never fail. PRs #101 and #102 added `set -o pipefail`;
where the step's last command was an `echo`, they captured `rc` and ended with `exit "$rc"`.

**Rule:** `set -o pipefail` in any step that pipes a check into `tee`, and when the step's last
command is not the check, capture its status and `exit` it explicitly.

## 40. `know-the-payload-shape-before-counting`

**Title:** `jq 'length'` on an object counts keys, not array elements.

The `backups` job read the Supabase backups API with `jq 'length'`. That endpoint returns an
**object** (`{"region":..., "backups":[], ...}`), so `jq 'length'` returned the number of keys (5)
for a project with zero backups — the "No backups reported" warning could never fire. The same line
masked a second failure: `curl` had no `-f`, so a 401 body was parsed as a payload. PR #103 counted
`.backups` explicitly, added `curl -f`, and treated any unexpected shape as an error rather than as
"0 backups".

**Rule:** know the payload shape before counting it; count the array explicitly; use `curl -f`; and
treat an unexpected shape as an error, never as zero.

## 41. `a-freshness-audit-must-install-first`

**Title:** `npm outdated` with no `node_modules` reports every package as MISSING.

The `dependencies` job ran `npm outdated` in `apps/web` without ever installing the tree.
`npm outdated` compares the **installed** tree against the registry, so with nothing installed it
reported all 14 packages as `MISSING` with an empty `Location` — the weekly freshness report could
never show real drift. PRs #104 and #105 added `npm ci --no-audit --no-fund` before the audit.

**Rule:** an audit that compares against the installed tree must install first. A report that can
only ever print MISSING is not a report.

## 42. `never-interpolate-untrusted-data-into-script-source`

**Title:** A multi-line stack trace interpolated into a JS step is a SyntaxError.

`incident.yml`'s `github-script` step interpolated the incident payload directly into the script
source (`'${{ steps.p.outputs.detail }}'`). `detail` is a stack trace, so it is multi-line — a
newline inside a single-quoted JS string is a `SyntaxError`, and any quote, backtick or `${...}` in
the payload is evaluated as code. The step died before it could file the issue. PR #106 passed the
payload through the step's `env:` and read it with `process.env`/`fs.readFileSync`, flattened
single-line outputs, and ensured the `incident` label exists before `issues.create` (which returns
422 if it does not).

**Rule:** never interpolate untrusted data into script source. Pass it through `env:` and read it as
data. Flatten values that go into `$GITHUB_OUTPUT` so they cannot split a `key=value` line.

## 43. `a-guard-on-an-undefined-variable-is-always-wrong`

**Title:** A typo'd credential guard silently disables the job it protects.

A commit on PR #101's branch mistyped the backups job's credential guard to `$SUPABASH_ACCESS_TOKEN`
— a variable that is never defined. The test was therefore always true, so the job skipped with
"Supabase credentials are not configured" **even when the secrets were present**: backup
verification never ran. The next commit restored `$SUPABASE_ACCESS_TOKEN`.

**Rule:** test a credential guard with the secret present *and* absent. A guard that references a
variable nothing defines is not a guard — it is a silent off switch.

## 44. `never-commit-a-placeholder-as-file-content`

**Title:** A 21-byte placeholder replaced a 203-line workflow and failed the run.

Run 45021165830 failed because commit `9c88129f` replaced `maintenance.yml` with a 21-byte
placeholder (`__CONTENT_FROM_FILE__`); the next commit restored the real body. The failure had zero
jobs — it was a broken file, not a broken check.

**Rule:** verify the committed blob is the real file (size, line count, `git hash-object`) before
pushing. A template token committed as content is a red run with no useful signal.

## 45. `startup-failure-is-not-a-code-failure`

**Title:** `startup_failure` means the workflow never started.

PR #107's runs concluded `startup_failure` with path `BuildFailed` — the workflow never began
executing. That is a workflow-file, billing or permissions problem, not a failing test.

**Rule:** read the conclusion before diagnosing. `startup_failure` (never started) is infra;
`failure` (a step went red) is code. Do not debug application code for a run that never ran.

## 46. `never-hardcode-a-measurement`

**Title:** A hardcoded `latency_ms = 0` reports a slow database as perfect.

`/health` set `database.latency_ms = 0` unconditionally, so a slow or degraded database was reported
as a perfect 0 ms round-trip. PR #107 timed the `SELECT 1` with `time.perf_counter()` and reported
the measured value, and the health contract test now asserts `latency_ms` is a measured number.

**Rule:** measure, never hardcode. A metric that is a constant is worse than a missing metric
because it looks like a healthy reading.

## 47. `check-for-an-existing-pr-before-opening-one`

**Title:** Two PRs fixing the same defect add merge conflicts, not coverage.

PRs #104 and #105 both added `npm ci` before `npm outdated` in the same job — duplicates. PRs
#101–#105 all edit `maintenance.yml` and are each `mergeable: clean` against `main` today, but they
will conflict with each other once the first one merges.

**Rule:** search open PRs for the defect before opening a new one. When several PRs touch one file,
merge them one at a time and rebase the rest.

## 48. `a-workflow-file-change-never-auto-merges`

**Title:** Every PR that edits `.github/workflows/` needs a human, by design.

All of PRs #101–#106 edit workflow files, which the repo's own policy classifies as high risk, so
auto-merge refuses them by design and each needs human review and merge. Until they merge, the first
scheduled `maintenance.yml` run (2026-11-23T02:00Z) still hits all four defects.

**Rule:** plan for human review on any workflow-file change; do not wait for auto-merge. And note
that a fix is not live until it is merged — an open PR does not change the scheduled run.

## 49. `a-scheduled-workflow-is-latent-until-it-fires`

**Title:** A workflow that has never run has never been tested.

`maintenance.yml` was added 2026-11-16 and its first scheduled fire was 2026-11-23T02:00Z, so all
four of its defects were latent — found by reading the code, not by a red run. `incident.yml` only
triggers on `repository_dispatch`/`workflow_dispatch`, so its defect could not be observed on a PR
either.

**Rule:** for a workflow that has never executed, verify by reading the code and reproducing the
step body locally; label the result "inspected only", never "verified". Do not wait for a red run to
find a defect you can read.

## 50. `a-skipped-job-is-not-a-passing-check`

**Title:** A job that skips when its configuration is missing verifies nothing.

`DATABASE_URL`, `SUPABASE_ACCESS_TOKEN`/`SUPABASE_PROJECT_REF` and `PRODUCTION_API_URL`/
`PUBLIC_API_URL` are unset in this repo, so the `database-health`, `backups` and `config-drift` jobs
skip. A skipped job is not a green check — it is an unrun check. An agent cannot set repo variables
or secrets through the GitHub MCP.

**Rule:** distinguish "skipped" from "passed" in every report, and name the configuration a
maintainer must set for the check to actually run.

## 51. `enforce-the-paper-boundary-at-every-ingress`

**Title:** Declaring the boundary at each new ingress is what keeps it true.

The MCP gateway's `_assert_safe` refuses to register any tool whose effect is not `read` or `paper`,
and refuses live-trading-sounding names; the live-trading denylist is imported from one source of
truth. PR #96 kept that guarantee while renaming the `simulated` flag to `trading_mode`, and the
source-scanning boundary test (`test_gate8_security_deploy.py`) stayed the strictest check in the
suite.

**Rule:** enforce the paper-only boundary declaratively at every new ingress (MCP tools, new routes,
new providers), and keep the source-scanning test. A boundary stated in prose drifts; a boundary
asserted by a test does not.

## 52. `read-only-providers-fail-loudly-not-silently`

**Title:** An unconfigured provider is disabled, never a fabricated value.

The CoinMarketCap and CoinGecko price providers (PR #96) report `configured: false` when their key
is unset rather than inventing a price, raise `ProviderError` on a non-2xx or malformed body rather
than swallowing it into a zero, and stamp every quote with its source and observation timestamp.
Both are quote-only public endpoints with no order, transfer or signing path.

**Rule:** an unset key is a disabled provider, not a fake value; a failure is raised, not returned
as an empty list; every quote carries its source and time.

---

## Cross-cutting rules added in this window

8. **A gate must be proven to fail, and a pipeline must report the right command.** Entries 39, 40.
9. **A renamed field is a cross-cutting change.** Entry 36.
10. **A workflow that has never run has never been tested.** Entries 44, 45, 49.
11. **One policy, one implementation.** Entry 38.

---

*Compiled 2026-11-23 from merged PRs #83–#107 and the incident history of
`hillstreet-ph/open-trade`. No secret values are included. Paper trading only.*
