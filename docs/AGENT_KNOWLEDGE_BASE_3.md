# Open Trade — Agent Knowledge Base (Part 3)

Durable lessons extracted from the repository's merged PRs, fixed defects and incident history.
Continues `docs/AGENT_KNOWLEDGE_BASE.md` (entries 1–30, PRs #63–#82) and
`docs/AGENT_KNOWLEDGE_BASE_2.md` (entries 31–52, PRs #83–#107).

Scope of this file: `hillstreet-ph/open-trade`, main branch, PRs #108–#125
(2026-11-23 → 2026-11-29), plus the Actions outage that spans the whole window.

**Boundary reminder for every entry below:** paper trading only. No live orders, no real funds,
no withdrawals, no transfers, no leverage, no exchange private key. Never revoke, rotate or delete
a credential. Never modify the Railway projects `open-box` or `open-system`.

---

## 53. `a-default-value-is-not-a-measurement`

**Title:** A field that Pydantic fills in from a default can never disagree with the gate that reads it.

`maintenance.yml`'s `config-drift` job asserted that the deployed service reports
`trading_mode == "paper"`. `health()` never passed `trading_mode` at all — `HealthOut` declared
`trading_mode: str = "paper"`, so Pydantic supplied the default and the endpoint reported `"paper"`
no matter how the service was configured. The gate was asserting a constant against itself and
could never fail. PR #109 added a real `trading_mode` setting (env `OPEN_TRADE_TRADING_MODE`),
passed it from `settings` in `health()`, and added a regression test that a deployment configured
to something else is reported as such.

**Rule:** before trusting a gate that compares a response field to an expected value, confirm the
field is *sourced* from configuration or a probe — not from a schema default. A default is a
constant; a gate over a constant is decoration.

## 54. `assert-every-field-you-print`

**Title:** A drift check that prints `status` and `database.ok` but asserts only `trading_mode` reports green on a dead database.

Production was `status=degraded`, `database.ok=False` (SSL connection closed by the server) while
`trading_mode` was `paper`. The `config-drift` step printed all four fields into the run summary and
then asserted only `trading_mode`, so it exited 0 and reported green. PR #110 made it assert
`status == "ok"` **and** `database.ok is True`, and ran the assertion without a pipeline so the exit
status survives.

**Rule:** every field a check prints as evidence must also be asserted, or it is decoration. If a
field is not worth asserting, do not print it as if it were checked.

## 55. `a-recurrence-means-the-fix-was-not-generalised`

**Title:** The stacked-PR trigger bug came back in a second workflow because the first fix was local.

PR #98 removed `branches: [main, develop]` from `ci.yml`'s `pull_request` trigger, because on a
`pull_request` event `branches:` filters the **base** branch — so a stacked PR (base = another
feature branch) triggered no CI at all. `pr-validation.yml` kept the identical filter, so stacked
PRs got the CI gate but silently skipped ruff, pytest, risk assessment and the review comment.
PR #111 removed it there too, and added `base.ref == 'main'` to the automerge job's `if:` so
widening the trigger could not widen where a merge lands.

**Rule:** when a defect is found in one workflow, grep every workflow for the same construct in the
same change. A fix that leaves the identical bug in a sibling file is not a fix — it is a note that
the bug is still there. (This is the second occurrence of the class recorded in entry 37.)

## 56. `a-registry-ordering-assumption-is-a-silent-false-success`

**Title:** A manual rollback with a blank target re-deployed the image that was already live.

`rollback.yml` selected its target with `good = [t for t in api if not short or short not in t]`.
On `workflow_dispatch`, `short` (derived from `workflow_run.head_sha`) is empty, so the filter was a
no-op and `good[0]` was simply the newest published tag. Docker Hub returns `ordering=last_updated`
**newest-first**, so the newest tag is the image deployed right now: a manual rollback re-deployed
the same build, the post-rollback health probe passed on that same build, and the job reported a
successful rollback while nothing had been rolled back. PR #112 split the two cases — failed SHA
known → newest tag that is not that commit; blank target → skip the newest tag and take the next.

**Rule:** never rely on an implicit ordering from a registry or list API. State the ordering you
assume, and make the "previous" case explicitly skip the current one. A rollback that silently
re-deploys the current build is worse than a rollback that fails.

## 57. `a-skipped-deploy-is-not-a-green-deploy`

**Title:** `docker-publish.yml` reported success on every push while never deploying anything.

The `deploy` job's credential gate wrote `enabled=false` and a `::warning::` when `RAILWAY_TOKEN`
was unset; all four later steps were gated on `enabled == 'true'`, so they were **skipped** and the
job concluded **success**. The run went green while the commit it exists to ship was never
point-deployed. `production.yml` and `rollback.yml` already treated a missing token as a hard
`::error::` + `exit 1`; `docker-publish.yml` — the workflow that actually deploys on every push to
main — was the one that did not. PR #113 made it fail loudly and removed the now-dead `if:` guards.

**Rule:** a missing credential is a failure, not a skip, in any job whose whole purpose is the
action the credential enables. And delete the `if:` guards once the gate can no longer produce the
value they test — a dead conditional is a second silent off-switch. (Recurrence of entry 50.)

## 58. `verify-the-build-not-just-the-service`

**Title:** A job named "Verify released image" that only checks `/health` verifies whatever happens to be live.

`release.yml`'s `deploy-staging` job asserted `status == "ok"` and `database.ok is True`. Both are
properties of **whatever build is currently serving** — a stale deployment from an earlier commit
answers 200 with a healthy database, so the check passed on every run whether or not the image this
run built was the one deployed. `/health` does report build identity (`HealthOut.version` resolves
from the `APP_VERSION` build-arg, `${BASE}-sha.${GITHUB_SHA::7}`), so PR #114 required the commit's
short SHA to appear in the reported `version` in addition to the health assertions.

**Rule:** a post-deploy verification must tie the live service to the artifact under test. Health is
a property of the process; identity is a property of the build. Check both, or you are verifying
the previous release.

## 59. `a-preflight-must-read-the-commit-it-promotes`

**Title:** On `workflow_dispatch`, `context.sha` is the branch tip — not the image being promoted.

`production.yml`'s `preflight` gated a production promotion on the `CI OK` check run read from
`context.sha`. On the documented `workflow_dispatch` path (promote an already-published tag),
`context.sha` is main HEAD at dispatch time, which has nothing to do with the image being promoted:
the gate verified that **main's tip** was green, not that the promoted build was. PR #115 resolves
the commit from the version being promoted (short SHA → `repos.getCommit`; `v<semver>` → the tag's
commit, handling lightweight and annotated tags) and fails closed when it cannot resolve.

**Rule:** a preflight must resolve the identity of the thing it is about to promote, from the
promotion input, and fail closed on an unresolvable identity. Never inherit an ambient SHA.

## 60. `wait-for-the-new-deployment-not-the-newest-one`

**Title:** Polling `deployments(first: 1)` right after a trigger returns the *previous* deployment.

`railway_deploy.py` and `railway_point_tag.py` both polled the newest deployment and settled on the
first terminal status they saw. Right after `serviceInstanceDeployV2`, Railway has not created the
new deployment yet, so the early polls still return the previous one — normally `SUCCESS` — and the
script exited 0 while the deployment it triggered went on to `FAILED`/`CRASHED` seconds later. The
deployment gate could not fail on the most common deploy failure. PRs #117 and #118 record the
deployment id that exists **before** triggering and ignore it while waiting.

**Rule:** when you trigger an async job and then poll for its result, capture the pre-existing
identity first and ignore it. "Newest" is not "mine" during a creation lag. And when the same
script exists in two forms (forward deploy, tag-based rollback), fix both in the same sweep.

## 61. `an-env-var-the-app-never-reads-is-a-no-op-gate`

**Title:** CI's web build set `NEXT_PUBLIC_API_BASE_URL`; the app reads `NEXT_PUBLIC_API_URL`.

`NEXT_PUBLIC_*` is inlined at build time. `apps/web/lib/api.ts` resolves its origin from
`NEXT_PUBLIC_API_URL`, and `apps/web/Dockerfile` passes that same name as a build arg — but
`ci.yml`'s Build step set `NEXT_PUBLIC_API_BASE_URL`. So the CI build **always** compiled in the
hardcoded `http://localhost:8000/api/v1` fallback, whatever the repository variable said: the one
thing the step exists to prove — that the app builds against the configured API origin — was the
one thing it could not exercise. PR #119 set the name the app actually reads, from the same
`vars.PUBLIC_API_URL` that `docker-publish.yml` feeds into the image build.

**Rule:** an env var is only wired if the consumer reads that exact name. Grep the consumer
(`process.env.X`, `ARG X`, `ENV X`) before trusting a CI step that sets it — and prefer one
canonical variable name shared by CI and the image build so they cannot diverge.

## 62. `ensure-the-label-before-creating-the-issue`

**Title:** `issues.create` returns 422 when a label in the list does not exist — and it fails exactly when the alert matters.

`rollback.yml`'s `alert` job created an incident issue with `labels: ['incident', 'deployment']`.
GitHub returns **422** for an unknown label, so the step threw and the job failed — precisely on the
run where a deployment failed and the incident issue is the one thing that must be filed. PR #106
fixed this in `incident.yml` and PR #110 in `maintenance.yml`; `rollback.yml` was the last unguarded
`issues.create` in the repo. PR #120 added `getLabel` / `createLabel`-on-404 before creating, and
re-throws a non-404 error so a real permissions problem still surfaces.

**Rule:** any `issues.create` with labels must ensure the labels exist first, and must not swallow
non-404 errors. When you fix this in one workflow, grep for every other `issues.create` in the repo
— this was the third occurrence of the same defect.

## 63. `a-check-that-cannot-fail-is-not-a-check`

**Title:** `npm audit --audit-level=high || true` discards the exit status, so a high-severity advisory still reports success.

`ci.yml`'s `web` job ran `npm audit --audit-level=high || true`. The `|| true` made the step
unconditionally green: a high-severity advisory in a production dependency could never fail the
build. PR #122 dropped the `|| true` after proving the gate passes on today's real tree
(`npm ci` then `npm audit` → 0 vulnerabilities, exit 0) and can now fail (a scratch package pinned
to a known-vulnerable `lodash@4.17.15` → exit 1).

**Rule:** `|| true`, `| tee`, `2>/dev/null` and `continue-on-error` on a *check* are all the same
defect: they make the gate unable to report the thing it exists to report. Prove a gate can fail
before you trust it, and prove it passes on the current tree before you make it blocking.

## 64. `a-readiness-probe-is-consumed-by-its-status-code`

**Title:** `/health/ready` returned 200 with `{"status": "not_ready"}` when the database was down.

Railway, Kubernetes and load balancers treat any 2xx as "ready". A database-less instance was
therefore reported as ready and kept receiving traffic — the endpoint could never signal not-ready
to anything that actually gates traffic. PR #123 made `readiness()` return a `JSONResponse`:
`200 {"status":"ready"}` when up, **`503 {"status":"not_ready"}`** when down. The probe was made
stricter, not weaker.

**Rule:** a readiness/liveness endpoint must encode its verdict in the status code, because that is
the only part the consumer reads. A body field is for humans and dashboards; the code is for the
load balancer. (Companion to entry 33: `/health` may legitimately answer 200 while degraded, but
`/health/ready` may not.)

## 65. `a-risk-gate-must-know-the-order-side`

**Title:** Gating a SELL on gross notional blocks the only order that can reduce exposure.

`RiskEngine.pre_trade_check` applied the concentration and position-count limits to the **gross
order notional**, with no notion of side. Two traps followed: a position that had grown past
`max_position_pct` could never be sold down (selling it was itself over the cap), and at
`max_open_positions` a sell that would free a slot was refused by the position-count limit. Both
the manual order endpoint and the automated loop called the gate without a side. PR #124 added
`side` and `current_position_notional`: a sell is gated on the position that *remains*
(`max(0, held - order)`) and is never gated on the position count; a buy, or an unknown side, is
gated exactly as before.

**Rule:** a risk limit must be evaluated on the exposure the order *leaves behind*, not on the
order's size. Never let a gate refuse a risk-reducing action — and keep the unknown-side path on
the old, stricter behaviour so the change cannot loosen anything.

## 66. `a-wiring-bug-survives-because-nothing-tests-the-caller`

**Title:** `Scheduler._evaluate_risk` loaded the real book, priced it, then passed `positions=[]` to the engine.

`RiskEngine.evaluate` emits `position_concentration` **per position** and counts
`max_open_positions` from the list. With `positions=[]` those loops had nothing to iterate, so on
the scheduled path they could never fire: a book 99% in one symbol recorded no `RiskEvent` at all,
while `GET /risk/summary` — which does pass the positions — reported the breach. The dashboard's
risk history therefore looked clean for an account over its limit, and the scheduled pass is the
only thing that writes risk history over time. The rules themselves were well covered by
`test_risk_hardening.py`; nothing exercised the scheduler's call into them. PRs #121 and #125 pass
the real list (the simulation `Position` carries exactly `symbol`, `quantity`, `last_mark`) and add
`tests/test_scheduler_risk_evaluation.py`, which fails on the pre-fix code.

**Rule:** unit-testing a rule engine does not test its callers. Every scheduled/background path
that assembles inputs for a rule engine needs a test that drives *that method* and asserts the
event is recorded — plus a negative case (an all-cash account records nothing) so the fix cannot
become a false-positive stream.

## 67. `a-test-that-passes-on-the-bug-is-not-a-regression-test`

**Title:** `isinstance(latency_ms, (int, float)) and >= 0` passes against a hardcoded `0`.

PR #107 replaced `latency_ms = 0` with a measured value, but the first test asserted only that the
value was a number `>= 0` — which the old constant satisfies. Verified by running it against
`main`'s `health.py`, where it passed. The corrected test requires a **float** (the measured value
comes from `round(..., 2)`; the old constant was the int `0`) and adds a test that stubs the clock
inside the health module and requires the probe to report the exact delta — a constant cannot follow
a clock you control.

**Rule:** run every new regression test against the *unpatched* code and confirm it fails. A test
that passes both before and after the fix documents nothing. Prefer an assertion the bug cannot
satisfy (a type, an exact injected value) over a range check.

## 68. `unverified-is-not-green`

**Title:** `main` HEAD had zero check-runs for a week; "main is green" was unverifiable, not confirmed.

From 2026-11-22T22:08Z every workflow run repo-wide was a zero-job `startup_failure` at the GitHub
Actions account level (billing / spending limit / org policy / platform incident). `main` HEAD
`97622e57` had **0 check-runs**. Several sweeps in this window correctly reported "nothing on main
is red — but nothing on main is running either", and every PR opened in the window is
`mergeable: clean` but **cannot be merged under the "every required check green" rule** until
Actions is restored. The fix is an org-admin action (billing/spending limit/org policy/incident),
not a repo change.

**Rule:** distinguish three states — green, red, and **unverified**. Zero check-runs is unverified.
Report it as such, name the human blocker, and validate locally (extract the step body, run it,
`actionlint`, byte-compare the committed blob) while labelling the result "inspected/verified
locally, not by CI". Never let "no red runs" become "green". (Extends entries 45 and 50.)

## 69. `a-knowledge-base-that-is-not-merged-is-not-retrievable`

**Title:** Entries 31–52 live only on `docs/agent-knowledge-base-2`; `docs/AGENT_KNOWLEDGE_BASE_2.md` 404s on main.

PR #108 added 22 entries and is `mergeable: clean`, but it is unmerged — so a future agent run
reading `main` cannot retrieve any of them, and the loop keeps re-learning the same lessons. The
same is true of this file. The entries exist on the branch and in the delivered markdown artifact,
and that is all.

**Rule:** a knowledge base is only durable once it is on the branch agents actually read. When you
add entries, say plainly whether they are live on `main` or only on a branch, and treat "merged"
as the completion condition — not "PR opened". Until then, deliver the entries as a markdown
artifact so they are at least retrievable out of band.

## 70. `check-for-an-existing-pr-before-opening-one` (recurrence)

**Title:** #121 and #125 are the same scheduler fix; #104/#105 were the same npm fix.

Two PRs in this window fixed `Scheduler._evaluate_risk` passing `positions=[]` — #121
(`fix/scheduler-risk-sweep-passes-positions`) and #125 (`fix/scheduler-risk-empty-positions`), both
based on `97622e57`, both touching `apps/api/app/scheduler.py`. They will conflict once the first
merges. This is the second occurrence of the class recorded in entry 47.

**Rule:** before opening a PR, list open PRs and grep their titles/bodies/files for the defect you
are about to fix. When duplicates exist, close one and say which — do not leave two mergeable PRs
for one line.

---

## Cross-cutting rules added in this window

12. **A gate must be proven to fail, and must assert every field it prints.** Entries 53, 54, 63, 67.
13. **A verification must name the artifact it verifies.** Entries 58, 59, 60.
14. **A skipped or unrun check is not a passing check.** Entries 57, 68.
15. **A risk limit is evaluated on the exposure left behind, never on the order's size.** Entry 65.
16. **A fix is not generalised until every sibling file is grepped.** Entries 55, 60, 62, 70.

---

*Compiled 2026-11-30 from PRs #108–#125 and the incident history of `hillstreet-ph/open-trade`.
No secret values are included — only variable names and prose. Paper trading only.*
