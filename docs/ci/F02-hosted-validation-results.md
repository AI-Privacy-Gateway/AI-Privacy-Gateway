# F02 — Final Hosted Validation Results

- **Date:** 2026-12-15
- **Branch:** `ci/cd-optimization`
- **Scope:** close hosted workflow validation for PR #6; no application feature, scanner, dependency, trigger, branch-protection, external-testing, or deployment changes.
- **Final tested source revision:** `e6d7a2ff3ba95ad009665cfd04efac0084781695`
- **Target:** `testing` at `67a3ff164004a295ef32d0b824d8526e3e670205`
- **PR #6 test merge revision:** `f351be291147af91ee57f6c6afb3ce7664c6b33d`; GitHub's commit record confirms parents target `testing` first and the final source revision second.

## Result

Fast CI #16, Integration CI #4, and Testing gate #4 completed successfully for PR #6's `pull_request synchronize` at the final source revision. Public GitHub Actions API records confirm run, job, and step conclusions. Raw downloadable logs returned HTTP 403 for all tested runs, and no screenshots were provided. Therefore this report distinguishes API-confirmed step outcomes from log-derived output that could not be inspected. Exact test counts/skips, scanner summaries, cache-hit flags, and printed image IDs are not asserted.

This closes F02's hosted workflow-status validation with an evidence limitation. It does not verify remote branch protection or imply that report-only vulnerability findings are approved.

## Remediation Timeline

| Date / revision | Change or failure | Evidence and scope |
|---|---|---|
| 2026-12-14, `74d861846a2c77c7087d735ee863191ee8cc7312` | Earlier Gitleaks historical-checksum correction | Added exact `generic-api-key` exceptions for the reviewed public Hadolint/Trivy checksum documentation matches, keyed to immutable commit and path. No rule, directory, or broad pattern was excluded. This changed treatment only for those verified historical records; full-history scanning remained. See [F02-01](F02-01-gitleaks-hosted-failure.md). |
| 2026-12-14, Fast CI #13 / Integration CI #1 | Gitleaks and Trivy hosted failures | The Gitleaks `testing` merge failure was independently reproduced as the existing package-description false positive in a requirements file newly introduced by the synthetic merge. Integration #1 failed both image scans because the Trivy 0.77.0 `--db-repository` option was passed to the root/version command. Hosted logs for those original failures were not accessible; sanitized reproduction evidence is in [F02-02](F02-02-gitleaks-testing-branch-investigation.md) and [F02-03](F02-03-trivy-cli-compatibility.md). |
| 2026-12-15 00:26 +02, PR #9 merge `f1b10ff8376d564006b9ec372fda9b548a00e94a` | Gitleaks remediation merged | Source `fix/ci-gitleaks-testing` at `43de40a7dd9f39344ef5d5e9f72b44208dfc8b70`, based on `74d8618`. Reworded a non-functional requirements comment and added validated, HTML-safe sanitized finding summaries. No allowlist or detection-coverage change; raw reports are temporary and never uploaded. Files: `.github/workflows/ci.yml`, `cloud-backend/requirements.txt`, `docs/ci/05d-security-triage-and-enforcement-policy.md`, `docs/ci/F02-02-gitleaks-testing-branch-investigation.md`, `docs/ci/README.md`. |
| 2026-12-15 00:39 +02, PR #10 merge `f4f73e4f7206675a1f1473fc4627a53c582b8884` | Trivy compatibility remediation merged | Source `fix/ci-trivy-compatibility` at `c2ffc549ce5adcfd071c14952c0587a9d6013010`, based on `f1b10ff`. The version probe now uses only `--version`; image-only flags follow the `image` subcommand. Pin, checksum, database updates, cache, scan scope, report policy and gates were retained. Files: `.github/scripts/container_security_report.py`, `.github/scripts/test_container_security_report.py`, `.github/workflows/integration.yml`, `docs/ci/F02-03-trivy-cli-compatibility.md`. |
| 2026-12-15, Integration CI #2 / #3 | Follow-on hosted failures | #2 still exercised the pre-PR-10 Trivy invocation and both container scan steps failed. After PR #10, #3 passed both Trivy scan steps but cloud container startup failed: the Docker DNS label included the full SHA and run ID and exceeded the 63-character label limit. |
| 2026-12-14 23:03 UTC, `e6d7a2ff3ba95ad009665cfd04efac0084781695` | PostgreSQL Docker hostname correction | Uses only `GITHUB_RUN_ID` in the cloud container's network/service names. This is an infrastructure-name correction; it does not alter validation policy or scope. Only `.github/workflows/integration.yml` changed. |
| 2026-12-14 UTC, Fast CI #15 | Website build failure | API metadata identifies `website (typecheck + lint + build)` and `Run npm run build` as failed. Logs are unavailable; the cause is **not established**. The succeeding #16 tests `e6d7a2f`, whose only change from #15's `f4f73e4` is the Integration CI hostname, so no website fix or causal relationship is claimed. |
| 2026-12-14 23:03 UTC, final runs | Hosted validation succeeded | Fast CI #16, Integration CI #4 and Testing gate #4 passed on final source `e6d7a2f`; run details below. |

## Hosted Evidence

PR [#6](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/pull/6) is from `ci/cd-optimization` to `testing`. The final run's source SHA is `e6d7a2ff3ba95ad009665cfd04efac0084781695`; target SHA is `67a3ff164004a295ef32d0b824d8526e3e670205`; test merge SHA is `f351be291147af91ee57f6c6afb3ce7664c6b33d`.

| Workflow | Run number (ID) | Result | Duration from Actions `run_started_at` | URL |
|---|---:|---|---:|---|
| Fast CI | #16 (`49415347520`) | Success | 110 s | [Run #16](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49415347520) |
| Integration CI | #4 (`49415347616`) | Success | 117 s | [Run #4](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49415347616) |
| Testing gate | #4 (`49415347536`) | Success | 81 s | [Run #4](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49415347536) |

### Mandatory Jobs and Step Results

GitHub's Actions API confirms the exact final mandatory sets and successful aggregate gates:

| Workflow / job | API duration | Conclusion |
|---|---:|---|
| Fast `code-quality` | 26 s | Success |
| Fast `secret-scanning` | 8 s | Success |
| Fast `local-backend` | 98 s | Success |
| Fast `cloud-backend` | 40 s | Success |
| Fast `extension` | 19 s | Success |
| Fast `dashboard` | 21 s | Success |
| Fast `website` | 95 s | Success |
| Fast `required-checks` | 3 s | Success |
| Integration `local-integration` | 73 s | Success |
| Integration `cloud-integration` | 50 s | Success |
| Integration `local-container` | 100 s | Success |
| Integration `cloud-container` | 45 s | Success |
| Integration `integration-required` | 6 s | Success |
| Testing gate `evals and red-team gate` | 74 s | Success |

The job API reports successful final Fast steps for both backend test commands, frontend checks/builds, Actionlint, blocking Ruff, security reporter regression tests, and the full-history Gitleaks scan. Its scan step's successful exit corresponds to the workflow's validated no-finding path; raw output is unavailable. Integration's local/cloud integration tests, PostgreSQL testcase-execution verifier, migration/schema lifecycle, API readiness, both image builds/inspection/Trivy steps, container runtime checks, and aggregate gate all report success. The Testing gate's model/eval and red-team steps report success at the step level, but logs are not available to establish which self-skip paths were taken or how many tests executed.

The final gates still require exactly these upstream jobs:

- Fast CI: `code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, `website`.
- Integration CI: `local-integration`, `cloud-integration`, `local-container`, `cloud-container`.

Both aggregate gates are `if: always()` and require every expected job result to equal `success`. No job was removed, made optional, or skipped in either final run. Earlier failed runs naturally skipped downstream steps after their prerequisite failed; the aggregate gate failed as designed.

### Log Access and Unverified Details

The Actions API endpoints for the latest runs and investigated failures expose job/step statuses and timestamps. The corresponding raw log downloads returned HTTP 403. Therefore:

- Exact pytest counts, skips, and per-test output are unverified. API confirms test-step success only.
- Gitleaks and Trivy step conclusions are verified, but raw scanner summaries/findings and command output are inaccessible. Do not treat successful Trivy execution as a vulnerability-free image.
- Immutable image inspection/reporter steps succeeded, but printed image-ID values cannot be confirmed from logs.
- PostgreSQL readiness, successful migration head/schema checks, and API health are covered by successful named steps; their printed values are unavailable. The PostgreSQL test verifier passed.
- Cleanup traps and service teardown are present in workflow code. API shows successful job completion and successful PostgreSQL service teardown; no raw Docker cleanup output is available. The cloud-container trap suppresses removal errors, so successful completion alone is not proof that every `docker rm`/network removal command succeeded.
- Docker cache-hit output, Trivy database initialization messages, and separate database-download versus scan durations are unverified. The latest Trivy-step durations below include install/checksum/version verification and scan, not scan-only timing.

## Performance

Workflow wall time below is Actions `run_started_at` to completion; job-duration sums overlap because jobs run concurrently. Separately, the execution envelope is earliest upstream job start to final job completion. These are different measurements.

| Comparison | Hosted run | Workflow wall time | Job-duration sum | Job execution envelope |
|---|---|---:|---:|---:|
| Original five-upstream-job Fast CI baseline | CI #6, ID `49042364525` | 85 s | 218 s | 82 s |
| First successful seven-upstream-job Fast CI | CI #12, ID `49363206498` | 103 s | 304 s | 100 s |
| Initial failed Integration CI | Integration #1, ID `49367021607` | 222 s | 415 s | 219 s |
| Latest Fast CI | CI #16, ID `49415347520` | 110 s | 310 s | 105 s |
| Latest Integration CI | Integration #4, ID `49415347616` | 117 s | 274 s | 109 s |

Latest Fast CI #16 step durations: local image build 61 s, cloud image build 5 s; latest Integration #4: local image build 61 s, cloud image build 5 s. The initial failed Integration #1 built local/cloud images in 187/35 s before Trivy failed. Integration #3 (after the Trivy fix, before hostname correction) built local/cloud images in 42/7 s; its Trivy wrapper steps took 26/9 s. In final Integration #4, the Trivy wrapper steps took 1/4 s, and Trivy cache-restore actions took 5/3 s. These are rounded step durations; raw output did not separate scan time from setup or expose cache hits. The timing spread does not establish a cache improvement, and no performance optimization was made.

Configured caching remains: `setup-python` pip caches and `setup-node` npm caches in Fast CI; separate BuildKit `type=gha` scopes for local and cloud images; and a version-prefixed, run-keyed Trivy database cache with a prefix restore key. The API reports successful Trivy cache-restore steps, but without logs it does not establish whether either cache was a hit.

## Security and Validation Guarantees

Verified in the final workflow/reporter code and supported by final job-step conclusions:

- Gitleaks checks out full history (`fetch-depth: 0`) and scans all fetched refs plus merge-parent diffs (`--all -m HEAD`). The `testing` failure was fixed by rewording a non-functional comment, not by suppressing the synthetic merge. Existing exceptions remain exact rule/commit/path tuples. The earlier checksum exceptions cover only verified public checksum text at exact historical locations.
- Gitleaks findings are not emitted as raw values/snippets. The reporter validates metadata, escapes diagnostic fields, writes sanitized metadata only, removes temporary raw reports on exit, and preserves blocking exits for findings and scanner/report failures.
- Actionlint, Hadolint, Gitleaks and Trivy releases remain version-pinned and checksum-verified as configured. Trivy remains 0.77.0.
- Trivy updates its vulnerability database by default from the configured GHCR database repository; no offline or `--skip-update` mode was introduced. The `vuln` scanner covers OS and application package results.
- Trivy validates JSON/report consistency and the immutable inspected image identity. Valid vulnerability findings remain report-only; scanner install/execution, database/network, timeout, malformed/incomplete result, missing-image, or identity failures remain blocking.
- Fast and Integration gates remain fail-closed. No expected job can pass as skipped, missing, cancelled, or failed.
- Local/cloud API readiness, local/cloud container health checks, PostgreSQL test execution, Alembic upgrade/repeat/head verification, schema-vs-model comparison, and cleanup paths remain in the workflows. No such check was intentionally removed or bypassed by the final corrections.
- `.github/workflows/testing-gate.yml` is unchanged. Its successful status is not evidence of comprehensive model evaluation, external testing, Deep Testing, or red-team coverage.

The only intentional historical scan-policy exception change is the narrowly scoped public-checksum allowlist in `74d8618`, documented above. PR #9 changed diagnostics and removed the detector-triggering comment; PR #10 corrected CLI invocation; `e6d7a2f` shortened infrastructure DNS names. No other validation policy was weakened.

## Outstanding Findings, Approvals, and Limitations

The most recent retained vulnerability register is [05d](05d-security-triage-and-enforcement-policy.md), based on earlier point-in-time scans. Hosted logs were unavailable, so no new vulnerability counts can be established. Current Trivy findings remain report-only; lack of a hosted finding summary is not a clean bill of health.

Owner/security approval remains pending for the documented website Critical `next`/`cross-spawn` findings, dashboard High findings, Python package findings, High Trivy findings and fixes, Bandit URL/XML/digest findings, root-running containers, dependency reproducibility, and CPU/GPU Torch requirements. No owner waiver or remediation approval is recorded. Re-scan exact candidate dependencies/images before remediation or enforcement decisions.

Limitations: Actions are referenced by version tags rather than immutable SHAs; checksum files share the release distribution channel; Python service dependencies are not fully locked; mutable base-image tags and root container execution remain; cache completeness/hits are not proven. Remote branch protection was not inspected or changed. External testing remains inactive, its repository/command/acceptance contract is pending, and the dormant XML parser findings need owner review before activation.

## F02 Acceptance and F03 Readiness

**F02 acceptance: hosted workflow-status validation passed, with a documented raw-log limitation.** The final source, target, synthetic merge, exact mandatory job sets, job conclusions and aggregate gate conclusions are verified through the GitHub Actions API. Step conclusions are available; test counts, scanner report contents, cache outcomes and detailed runtime output are not. Remote branch-protection configuration remains outside this validation.

**F03 readiness: ready for scoped planning and owner handoff, not activation.** The hosted CI architecture is validated for this revision, but the external-testing contract, component vulnerability approvals, hardened XML-parser decision, immutable external revision, commands, thresholds and ownership inputs remain pending. No external testing, Deep Testing, release, or deployment work is authorized or implemented here.
