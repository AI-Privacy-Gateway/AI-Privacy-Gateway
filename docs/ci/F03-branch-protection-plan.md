# F03 — Branch Protection Plan

- **Date:** 2026-12-15
- **State:** planning only; no ruleset, branch protection, permission, bypass, merge, or remote-branch changes were made.
- **Repository:** `AI-Privacy-Gateway/AI-Privacy-Gateway` (public)
- **Default branch:** `development`
- **Scope:** read-only governance audit and owner-ready activation/verification instructions following Tasks 01–08, F01, and F02.

## Executive result

The proposed policy is ready for repository-owner review, not activation. Public repository and pull-request pages establish the repository topology, branch flow, hosted aggregate-job labels, and current PR status. GitHub's unauthenticated REST API rate limit was exhausted before rulesets, branch protections, check-run App metadata, or effective organization rules could be read. An HTTP 403 rate-limit response and a sign-in-only Settings page do **not** show that protection is absent.

F02's final hosted evidence at `e6d7a2f` remains valid for that revision. The current open validation PR has since advanced to `4b2752f`: its latest Fast CI run failed (the public run page identifies `website` and `required-checks` as failed); its latest Integration CI run succeeded. The failure cause is not established from the public run page. Keep PR #6 a draft and do not merge it to demonstrate checks.

## 1. Repository and branch topology

Inspection date: 2026-12-15. The configured local remote is `origin` at `https://github.com/RawdaYassin/AI-Privacy-Gateway.git` for fetch and push. GitHub resolves this to the canonical organization repository `AI-Privacy-Gateway/AI-Privacy-Gateway`. The public repository API reports it as public, with default branch `development`; `origin/HEAD` also points to `origin/development`.

| Remote branch | Observed tip | Notes |
|---|---|---|
| `development` | `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8` | Default branch; newer than remote `testing` and `main`. |
| `testing` | `67a3ff164004a295ef32d0b824d8526e3e670205` | Same observed tip as `main`. |
| `main` | `67a3ff164004a295ef32d0b824d8526e3e670205` | Same observed tip as `testing`. |
| `ci/cd-optimization` | `4b2752fa1edc4c797125dc041df7d87d3b7d03c8` | Source of open draft PR #6. |
| `feat/f3-ocr-engine-selection` | `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c` | Source of open PR #4. |
| `fix/ci-gitleaks-testing` | `43de40a7dd9f39344ef5d5e9f72b44208dfc8b70` | Existing remote implementation branch. |
| `fix/ci-trivy-compatibility` | `c2ffc549ce5adcfd071c14952c0587a9d6013010` | Existing remote implementation branch. |
| `fix/cloud-backend-ci` | `485a9f2b9401aefab732fc09252450463da809cf` | Existing remote CI-related branch. |

The remote branch list also included `fix/cloud-backend-ci` at `485a9f2b9401aefab732fc09252450463da809cf`. Local `development` is stale/diverged from `origin/development` (`c71aa54`, ahead 1/behind 2); local `main` and `testing` match their observed remote tips. No fetch or ref update was performed for this audit.

Open pull requests observed:

| PR | State / source → target | Relevance and observed status |
|---|---|---|
| [#6 Integration CI Validation](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/pull/6) | Draft / `ci/cd-optimization` → `testing` | Existing validation PR. Current head `4b2752f`. Latest Fast run [#17](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49431198124) failed at `website` and the `required-checks` aggregate; latest Integration run [#5](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49431198311) succeeded. Do not merge to prove CI. |
| [#4 F3 OCR implementation](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/pull/4) | Open / `feat/f3-ocr-engine-selection` → `development` | Fast CI check succeeded on the observed `e09de0a` head. The PR page states at least one approving review is required. |

### Promotion process

The repository PR template documents `feat/*`, `fix/*`, and `docs/*` → `development`, `development` → `testing` as a release PR, and `testing` → `main` as a sign-off PR. This is the documented normal promotion path. PR #4 follows the feature-to-development path. PR #6 is a direct CI-validation branch to `testing`, is marked draft, and is an observed exception; it does not establish a different normal promotion policy. No open development-to-testing or testing-to-main promotion PR was present in the public open-PR listing at audit time.

## 2. Existing governance state and evidence limits

| Control | Audit finding |
|---|---|
| Repository identity/default branch/visibility | Verified through public GitHub repository API and canonical public pages. |
| Open PRs and remote branch tips | Verified through public repository API/pages; exact tips recorded above. |
| Existing repository rulesets | **Unknown.** `/repos/.../rulesets` returned HTTP 403 after the unauthenticated API rate limit was exhausted. |
| Branch protection for development/testing/main | **Unknown.** Each protection endpoint was rate-limited (HTTP 403). No conclusion that protection is absent is justified. |
| Effective organization-level rulesets | **Unknown.** The current audit could not inspect organization rulesets or their effect on this repository. |
| Required status checks / required check App | Exact hosted aggregate job labels are visible in Actions/PR pages (Section 3). The check-run API, including App metadata, was rate-limited; App identity is not independently verified. |
| PR/review policy | PR #4's public UI says one approving review is required for its `development` target. This is useful PR-visible evidence, not a complete branch-rule export. PR #6 is draft and shows no reviews. |
| Review count by branch, stale-review dismissal, CODEOWNER review, conversation resolution | Unknown, except for the one-review UI statement on PR #4. |
| Force-push/deletion restrictions, administrator enforcement, bypass actors | Unknown. |
| Strict up-to-date requirement | Unknown. |
| Merge methods, auto-merge settings, merge queue | Unknown. Public repository API fields for merge settings were null/omitted; no merge-queue setting was verified. |
| CODEOWNERS | No `CODEOWNERS` file was present in the workspace search. No ownership identities are assigned by this plan. |

`gh` is not installed in the workspace. Unauthenticated public API calls succeeded for basic repository, branch, and open-PR information, then returned the exact rate-limit response `HTTP 403: API rate limit exceeded`. No authenticated credential was requested or exposed. Anonymous access to the repository Rules settings page returned HTTP 404/sign-in-limited content. These are access limitations, not evidence that rules do not exist. An owner with repository/organization settings access must inspect the effective configuration before activation.

## 3. Hosted status-check identities

The F02 hosted run pages and current PR checks page display the aggregate job labels. YAML distinguishes workflow names, job IDs, and job `name` values as follows:

| Workflow file | YAML workflow `name` | Aggregate job ID | Aggregate job `name` | Hosted aggregate label observed | Upstream jobs required by YAML |
|---|---|---|---|---|---|
| `.github/workflows/ci.yml` | `CI` | `required` | `required-checks` | `required-checks` on hosted Fast runs, including F02 run #16 and current PR #6 run #17 | `code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, `website` |
| `.github/workflows/integration.yml` | `Integration CI` | `integration-required` | `integration-required` | `integration-required` on hosted Integration runs, including F02 run #4 and current PR #6 run #5 | `local-integration`, `cloud-integration`, `local-container`, `cloud-container` |

These are the only proposed required check labels. Do not select workflow display titles, individual upstream job labels, or the Testing gate. GitHub's public HTML identifies the aggregate jobs by these exact labels, and the workflow source confirms the stable job `name` values. Check-run App slug/ID and the exact status-check context/App binding are not exposed by the retrieved HTML; API metadata could not be fetched. Before selecting required checks in Settings, an authorized owner must confirm the selector shows each exact label from the expected GitHub Actions App/provider. Do not activate if the names are missing, ambiguous, or associated with an unexpected App.

Both aggregate gates remain fail-closed in the current workflow source:

- Fast aggregate job ID `required` has `if: always()` and exactly the seven upstream jobs listed above in `needs`. It checks every result against `success`.
- Integration aggregate job ID/name `integration-required` has `if: always()` and exactly the four upstream jobs listed above in `needs`. The existing gate verifier rejects missing, malformed, failed, skipped, cancelled, and unexpected results.
- F01's local fixture validation covers failure classification. F02 records successful hosted aggregate jobs on its final tested revision. The current PR #6 Fast aggregate failed alongside its failed upstream website job; the current Integration aggregate succeeded.

Hosted evidence links: [F02 Fast CI #16](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49415347520), [F02 Integration CI #4](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49415347616), current [Fast CI #17](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49431198124), and current [Integration CI #5](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49431198311). Raw logs require sign-in and were not used to infer failure causes.

## 4. Proposed protection matrix

Subject to repository-owner approval and verification of effective existing rules. These are proposals, not active settings.

| Branch | PR required | Required checks | Approvals | Conversation resolution | Stale approval | Strict up-to-date | Force push / deletion | Admin enforcement |
|---|---|---|---:|---|---|---|---|---|
| `development` | Yes | `required-checks` | At least 1 | Required | Recommend dismissing stale approvals after new commits | Evaluate; recommended if the team accepts rerun/update cost | Block both | Enforce; no routine admin bypass |
| `testing` | Yes | `required-checks`, `integration-required` | At least 1 | Required | Recommend dismissing stale approvals after new commits | Evaluate; recommended for release promotion if throughput permits | Block both | Enforce; no routine admin bypass |
| `main` | Yes | `required-checks`, `integration-required` | Propose 2, subject to team capacity and owner approval | Required | Recommend dismissing stale approvals after new commits | Recommend strict up-to-date requirement | Block both | Enforce; no routine admin bypass |

Do not require `.github/workflows/testing-gate.yml` / `evals and red-team gate`: its coverage and acceptance criteria remain undefined and it is not the validated CI contract. Do not require external testing, Deep Testing, release, or deployment checks. No new checks are proposed.

Stale-review dismissal reduces the risk that approvals survive material changes, but causes re-review after new commits. Strict up-to-date requirements ensure the tested PR merge base is current, but can cause repeated runs during active promotion. Owners should decide those costs before activation. A two-review `main` rule depends on there being enough distinct eligible reviewers; confirm capacity before enabling it. This plan does not add a separate CODEOWNER approval count until owners and paths are assigned.

## 5. Trigger compatibility and merge-deadlock analysis

| Proposed check / target | Workflow trigger | Result |
|---|---|---|
| Fast / PR to `development` | `ci.yml` `pull_request.branches: [development, testing, main]` | Compatible. |
| Fast / PR to `testing` | Same Fast PR trigger | Compatible. |
| Fast / PR to `main` | Same Fast PR trigger | Compatible. |
| Integration / PR to `testing` | `integration.yml` `pull_request.branches: [testing, main]` | Compatible. |
| Integration / PR to `main` | Same Integration PR trigger | Compatible. |
| Integration / PR to `development` | No `development` in Integration PR branches | Correctly not proposed/required there. |

There are no workflow-level or job-level path filters in either required workflow. Documentation-only PRs therefore run Fast CI for all three targets and Integration CI for `testing`/`main`. Push triggers cover `development`, `testing`, and `main`, supporting normal post-merge promotion. No new trigger is needed for the proposed policy.

Both workflows use ref-scoped concurrency with `cancel-in-progress: true`. A new commit can cancel an obsolete same-ref run, but a cancelled workflow or aggregate job is not a successful required check. If a latest run is cancelled, missing, or still pending, GitHub should leave the required check unsatisfied; rerun or push a corrected commit and wait for the newest aggregate check to succeed. The `always()` gate runs after upstream failures/skips when the workflow remains active, and its exact `needs` set prevents skipped/missing upstream jobs from producing green. Workflow-wide cancellation can still terminate the gate; that is fail-closed for merge eligibility, not a false pass.

Potential pending/deadlock conditions:

- A check name/App mismatch in a rule leaves the intended check pending indefinitely. Confirm exact hosted label and provider during activation.
- A workflow disabled, renamed, or not triggered for a PR target leaves a required check absent. Recheck triggers and required check names whenever workflow/job names change.
- Strict up-to-date requirements may repeatedly invalidate checks as the target moves. This is operational churn, not a reason to bypass mandatory checks.
- A cancelled or superseded run cannot satisfy the requirement; wait for the replacement run. There are no path filters to silently skip documentation-only changes.
- Neither required workflow declares `merge_group`. Do not enable a merge queue under this plan: queue-generated merge-group commits would not trigger these checks. Any future merge-queue proposal needs separately approved trigger compatibility work and hosted validation.

## 6. Merge governance, bypass, and ownership

- Grant repository administration only to the smallest owner group that must manage repository settings. Avoid routine administrator bypass of mandatory checks; enable administrator enforcement where the selected GitHub mechanism supports it.
- Keep bypass lists empty for normal operation. If GitHub requires a bypass actor for an emergency process, limit it to a tightly controlled owner role and document the exception. No usernames or teams are assigned here.
- Emergency bypass is for a documented production/security incident only: record incident/ticket, reason, affected commit and checks, approver, compensating review/validation, and follow-up remediation; notify owners and review the exception. It is not a means to get PR #6 merged or to skip a failing check.
- Require pull requests, at least one independent approval on `development`/`testing`, and propose two on `main`. Require conversation resolution. Configure stale approval dismissal after owner approval. Do not allow force pushes or deletion of protected branches.
- Establish `CODEOWNERS` only after repository owners confirm real individual/team identities and coverage. It would improve review of `.github/workflows/`, `.github/scripts/`, `.gitleaks.toml`, scanner configuration, and CI dependency manifests (`.github/requirements-ci.txt`, relevant service requirements and lockfiles). Require at least one CODEOWNER approval for those sensitive paths once valid ownership assignments exist; do not invent entries or make the file in this task.
- The pull-request template already asks contributors to identify required CODEOWNERS reviewers and describes the feature → development → testing → main flow. Align any future ownership rules with that process.

## 7. GitHub UI activation runbook

Perform only after written repository-owner approval and a fresh authorized inspection. Prefer the repository's existing governance mechanism. Do not create overlapping rules that combine different review/check requirements unexpectedly.

1. Open the canonical repository and navigate to **Settings → Rules → Rulesets**. Inspect repository rulesets and ask an organization owner to check inherited organization rulesets. Also inspect **Settings → Branches** for existing branch protection rules. Record the effective rules for `development`, `testing`, and `main` before editing anything.
2. Select the existing mechanism and its existing applicable rule if one already governs the branch. If there is no governing rule, owners choose either Rulesets or classic branch protection. Do not add a second overlapping rule as a shortcut.
3. Prepare one independently reviewable rule per branch, because required checks and approval counts differ. Target the exact branch name (`development`, `testing`, or `main`); do not use a broad wildcard unless the owner has reviewed all matching refs.
4. Enable require-a-pull-request-before-merging. Set required approvals to 1 for `development`/`testing`; set `main` to 2 only after owner approval and capacity confirmation. Enable conversation resolution and the owner-approved stale-review dismissal setting.
5. In required status checks, select only the exact hosted aggregate labels: `required-checks` on all three branches; add `integration-required` only on `testing` and `main`. Confirm the listed App/provider is GitHub Actions. If either exact check/provider is unavailable or ambiguous, stop and do not save that branch's rule.
6. Configure up-to-date/strict checks according to the owner decision in Section 4. Do not enable a merge queue: `merge_group` is not supported by these workflows.
7. Block force pushes and branch deletion. Apply rules to administrators/bypass roles as approved; leave routine bypass actors empty. Do not add a named actor without explicit owner approval.
8. Review the full effective rule for accidental overlap, broader branch patterns, required Testing gate, external checks, or unintended bypass. Save only the approved rule and record the actor, timestamp, rule ID/name, target pattern, checks and review settings.
9. Reopen the ruleset/branch-rule page and verify the saved active state and effective target. Verify with a new ordinary PR targeting that branch and the checks listed in Section 8. Do not infer activation from a successful Actions run.

### Incremental activation without blocking current PRs

Rules immediately affect matching open PRs. At audit time, #4 targets `development` and #6 targets `testing`; do not turn on those branch rules while their current review/check state is unresolved unless owners deliberately accept the resulting merge block. Do not add a bypass to accommodate them, and do not merge #6 merely to demonstrate successful checks.

After owner approval, `main` can be considered as a first isolated phase because no open PR targeting `main` was observed. Confirm exact checks/provider and current hosted results for `main` before enabling. Defer `development` until PR #4 is resolved through its normal review process; defer `testing` until draft PR #6 is closed or handled under its intended, separately approved process. Then activate each rule and verify it before proceeding to the next. Until all three phases are completed, explicitly report which branches remain unprotected/unknown; do not call the matrix active.

## 8. Safe verification scenarios

Use existing evidence first. Do not introduce vulnerable changes, real secrets, destructive branch operations, or an unauthorized merge. Do not run these scenarios by changing protected branch configuration during this planning task.

| Scenario | Safe procedure / expected result |
|---|---|
| Successful PR | Use an ordinary PR after activation. Confirm the target-specific aggregate(s) finish `success`, exact upstream jobs are included, required approvals are recorded, conversations are resolved, and GitHub reports mergeable. Use F02 Fast #16 and Integration #4 as historical successful runner evidence, not as proof of current head or current rules. |
| Fast CI failure | Current PR #6 run #17 is existing evidence: `website` and `required-checks` failed. The failure cause is not inferred. Confirm a failed aggregate blocks merge; do not merge this PR. |
| Integration CI failure | Use F02's historical failed Integration runs documented in `F02-hosted-validation-results.md` and the actual failed aggregate behavior; confirm an Integration failure blocks a `testing`/`main` PR. Do not manufacture a failure on protected branches. |
| Missing mandatory check | Review the effective rule and use a disposable, owner-approved sandbox repository/branch if behavioral proof is required. Expected: merge remains blocked while the required context is absent. Do not rename/disable a production workflow to simulate absence. |
| Pending mandatory check | Observe an in-progress ordinary PR run or approved sandbox; expected: merge remains blocked until success. A pending latest check is not a pass. |
| Cancelled mandatory check | Existing F01/F02 gate fixtures cover cancelled upstream results locally; a cancelled hosted check must remain non-successful. If live demonstration is needed, use a sandbox or naturally superseded run and verify the replacement completes; do not cancel required checks on a protected target. |
| Insufficient approvals | Inspect PR #4's visible one-approval requirement as current evidence. After activation, a sandbox/ordinary PR with fewer than the required count must remain blocked; never use bypass to prove it. |
| Unresolved conversation | Resolve all conversations before merge; in a sandbox, confirm an unresolved thread blocks the merge as configured. Do not create test noise in production PRs. |
| Unauthorized bypass | Verify the bypass list and administrator enforcement settings read-only. Do not attempt an unauthorized bypass on a real protected branch; use a separately controlled sandbox if an end-to-end negative test is required. |

For every branch, capture a settings screenshot/export, rule ID/name, target, required check and App identities, approval count, conversation/stale/strict settings, force-push/deletion settings, bypass/admin policy, test PR URL, and verifier/date. Avoid screenshots containing credentials or private data.

## 9. Rollback procedure

Rollback requires repository-owner approval and an authorized operator; none is performed here. If a rule causes a verified policy/configuration deadlock, first identify the exact rule and affected branch. Prefer correcting a mistaken target/check/App binding or temporarily disabling only the affected rule with owner approval; do not remove unrelated or organization-level protections. Record the incident, decision maker, before/after settings, and duration. Re-enable the approved rule after correcting the trigger/name mismatch and verifying a successful ordinary PR. Do not use force-push, branch deletion, check bypass, or PR merge as rollback mechanisms. Keep `main` protected unless an owner-approved incident explicitly requires a narrow temporary change.

## 10. Required owner decisions and outstanding risks

Owner approval is required for:

- confirming canonical repository and normal promotion flow, including treatment of the current exceptional PR #6;
- authorized inspection of repository and inherited organization rulesets/protection, merge queue, merge methods, administrator enforcement, bypass actors, and current required checks;
- confirming the exact check-run App/provider for `required-checks` and `integration-required` in GitHub Settings;
- approval counts (especially proposed two reviews on `main`), independent-reviewer capacity, stale dismissal, and strict up-to-date behavior;
- no routine bypass, emergency exception procedure, admin enforcement, force-push/deletion restrictions;
- whether/when to stage `main`, `development`, and `testing` while PR #4 and #6 are open;
- actual CODEOWNERS identities and sensitive-path ownership before creating that file;
- merge queue decision (not recommended under current workflow triggers).

Outstanding risks: current rules and inherited organization rules remain unknown; required-check App identity is not verified; current PR #6 Fast CI is failing on its latest docs head while Integration CI succeeds; historical F02 success applies to an older source SHA; no CODEOWNERS exists; two reviewers for `main` may exceed capacity; strict checks may add rerun churn; branch settings could change after this point-in-time audit.

## 11. F04 readiness

F03 planning is complete for owner review, but activation is **not ready** until the access-limited settings audit and owner decisions above are resolved, exact status-check Apps are confirmed, the current validation PR state is understood, and staged activation timing is approved. A subsequent F04 activation/verification task can proceed when an authorized owner approves the matrix and provides settings access. It must capture the effective before/after policy and safe verification evidence without merging PR #6 as a demonstration.

## 12. Validation record

Documentation-only checks are to be run for this change: compare documented workflow/job IDs, names, upstream sets and PR branch targets against the three checked-in workflow YAML files; verify documentation links; run `git diff --check`. No application suite, Docker build, vulnerability scan, remote mutation, or branch-protection activation is in scope.
