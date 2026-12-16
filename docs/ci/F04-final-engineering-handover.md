# F04 — Final Engineering Handover

- **Date:** 2026-12-15
- **Scope:** consolidate Tasks 01–08, F01, F02, F02-01 through F02-04, and F03 into an operationally useful handover.
- **Implementation status:** Fast CI and Integration CI implementation are complete within the approved scope.
- **Operational status:** governance activation, owner approvals, remediation, and external testing remain separate and pending.
- **Change boundary:** documentation only. No application, workflow, dependency, scanner configuration, Dockerfile, feature default, or testing-gate change is included.

## Executive Summary

The original `CI` workflow combined five mandatory jobs: local and cloud Python suites, extension tests/lint, and dashboard and website build checks. The cloud job provisioned PostgreSQL even though most cloud tests used per-test SQLite, while the sole real PostgreSQL test was mixed into the broad cloud suite. There was one aggregate `required-checks` gate. The separate `Testing gate` existed, but its model/eval selection and red-team CLI did not establish comprehensive Deep Testing coverage.

The implementation split Fast and infrastructure-backed Integration CI, optimized cloud dependency installation, classified pytest coverage with registered markers, and strengthened fail-closed gates. It added workflow and Python correctness checks, report-only formatting/type and security baselines, full-history secret scanning with narrow historical exceptions, database/migration/schema/readiness assurance, and build/runtime/container scanning for the two backend images. F02 corrected hosted Gitleaks and Trivy invocation failures; F02-04 records the website investigation without claiming a hosted root cause.

The current Fast CI has seven mandatory upstream jobs and one aggregate gate. Integration CI has four mandatory upstream jobs and one aggregate gate. Hosted Fast CI #16 and Integration CI #4 passed with the documented job sets; a later Fast CI #18 also passed the website and aggregate checks. Hosted job conclusions are available, but raw logs were inaccessible for the F02 runs. Hosted workflow status is not proof that branch protection is active.

Known vulnerability findings have **not** been remediated by this implementation. Report-only findings are not owner-approved exceptions. Remote branch protection, external testing, operational security remediation, Deep Testing, release automation, and deployment remain out of scope and pending.

## Original and Final Architecture

### Original architecture

The baseline `CI` workflow ran on pull requests and pushes to `development`, `testing`, and `main`, plus manual dispatch. Five jobs ran concurrently; `required-checks` aggregated them. The cloud job started PostgreSQL alongside the fast suite, and dependency installation in the cloud environment included unnecessary model-runtime packages. The separate `testing-gate.yml` ran for pull requests to `testing`/`main` and manual dispatch, not pushes.

### Current workflow contract

| Workflow | Pull request targets | Push branches | Manual | Concurrency | Permissions |
|---|---|---|---|---|---|
| Fast CI (`.github/workflows/ci.yml`, display name `CI`) | `development`, `testing`, `main` | `development`, `testing`, `main` | `workflow_dispatch` | `fast-ci-${{ github.workflow }}-${{ github.ref }}`; cancel prior same-ref run | `contents: read` |
| Integration CI (`.github/workflows/integration.yml`, display name `Integration CI`) | `testing`, `main` | `development`, `testing`, `main` | `workflow_dispatch` | `integration-ci-${{ github.workflow }}-${{ github.ref }}`; cancel prior same-ref run | `contents: read` |
| Existing Testing gate (`.github/workflows/testing-gate.yml`) | `testing`, `main` | None | `workflow_dispatch` | No concurrency group | `contents: read` |

Both primary workflows use `ubuntu-latest`. Python is configured as 3.12; Fast CI Node is configured as 20. The Node/npm patch versions are not pinned in workflow configuration. No job widens the primary workflows' read-only permission. Job timeout limits are specified in the workflow files.

```mermaid
flowchart LR
  PRDev[PR to development] --> Fast
  PRTest[PR to testing or main] --> Fast
  PRTest --> Integration
  Push[Push to development testing or main] --> Fast
  Push --> Integration
  Manual[Manual dispatch] --> Fast
  Manual --> Integration

  subgraph Fast[Fast CI: seven mandatory jobs]
    F1[local-backend]
    F2[cloud-backend]
    F3[extension]
    F4[dashboard]
    F5[website]
    F6[code-quality]
    F7[secret-scanning]
    F1 --> FG[required-checks]
    F2 --> FG
    F3 --> FG
    F4 --> FG
    F5 --> FG
    F6 --> FG
    F7 --> FG
  end

  subgraph Integration[Integration CI: four mandatory jobs]
    I1[local-integration]
    I2[cloud-integration]
    I3[local-container]
    I4[cloud-container]
    I1 --> IG[integration-required]
    I2 --> IG
    I3 --> IG
    I4 --> IG
  end

  PRTest --> TestingGate[Existing Testing gate: evals and red-team]
  Manual --> TestingGate
```

Integration CI's PR target filter intentionally excludes `development`, even though pushes to `development` run it. Concurrency applies within each workflow/ref group; Fast CI and Integration CI do not cancel each other through their distinct group names.

### Fast CI jobs and gate

| Job ID | Hosted check name | Responsibility |
|---|---|---|
| `local-backend` | `local-backend (pytest)` | Python 3.12, CPU-only Torch install, root requirements, local tests and shared `packages/dlp_core` tests; excludes only `postgres`. |
| `cloud-backend` | `cloud-backend (pytest)` | Python 3.12, `cloud-backend/requirements.txt`, no model runtime or PostgreSQL service; excludes `postgres`. |
| `extension` | `extension (test + lint)` | Node 20, `npm ci`, dependency audit, Node tests, and syntax lint. |
| `dashboard` | `dashboard (typecheck + build)` | Node 20, `npm ci`, dependency audit, TypeScript typecheck, Vite build. |
| `website` | `website (typecheck + lint + build)` | Node 20, `npm ci`, dependency audit, typecheck, ESLint, Next production build. |
| `code-quality` | `code-quality (quality + security)` | Actionlint, blocking Ruff checks, report-only Ruff format/mypy, pip-audit CI tool scan, Bandit, Hadolint, and reporter fixture tests. |
| `secret-scanning` | `secret-scanning (Gitleaks)` | Checksum-verified Gitleaks over full fetched history and merge-parent diffs. |
| `required` | `required-checks` | `if: always()`, five-minute timeout, requires all seven upstream results to equal `success`. |

### Integration CI jobs and gate

| Job ID | Hosted check name | Responsibility |
|---|---|---|
| `local-integration` | `local-integration (pytest)` | Local API readiness smoke and `postgres or integration or contract` pytest selection; shared core remains collected through local pytest configuration. |
| `cloud-integration` | `cloud-integration (pytest + postgres)` | PostgreSQL 16-backed cloud selection, exact JUnit execution verification, fresh/repeated Alembic migration and schema checks, and cloud API readiness smoke. |
| `local-container` | `local-container (docker build + smoke)` | Root-context local backend image build, image identity, Trivy scan, and container `/health` smoke. |
| `cloud-container` | `cloud-container (docker build + postgres + smoke)` | Root-context cloud image build, image identity, Trivy scan, disposable PostgreSQL network, migration, and container `/health` smoke. |
| `integration-required` | `integration-required` | `if: always()`, five-minute timeout, requires all four upstream results to equal `success`. |

Both gates parse the `needs` object and fail for failed, cancelled, skipped, missing, malformed, or unexpected job results. Local fixture tests cover those outcomes. A cancelled workflow may terminate before its aggregate job runs; cancellation is not a successful check.

### Existing Testing gate, separately

`testing-gate.yml` remains unchanged. It has one `evals` job named `evals and red-team gate`, a 90-minute timeout, and no aggregate gate. It runs only for PRs targeting `testing`/`main` and manual dispatch. The workflow currently allows pytest exit code 5 (no selected tests), and the red-team implementation is documented as a successful scaffold skip. A successful hosted job status therefore does **not** demonstrate comprehensive model, evaluation, or Deep Testing coverage. Do not add this workflow as a required branch check under this handover.

## Improvements Implemented

- Split broad Fast tests from real PostgreSQL/API and container integration checks while preserving shared-core collection and marker coverage.
- Use cloud-specific dependencies for the cloud test environment; avoid Torch and model-runtime dependencies there.
- Add exact, fail-closed upstream aggregation for seven Fast and four Integration jobs.
- Add blocking workflow lint and Ruff correctness checks; retain formatter and selected type-analysis baselines as report-only.
- Add checksum-verified Gitleaks, Actionlint, Hadolint, and Trivy binaries; pin Python scanner/tool direct versions.
- Add report classification and redacted/sanitized summaries. Valid historical vulnerability findings remain report-only; incomplete scanner execution is blocking.
- Add PostgreSQL 16 readiness, exact JUnit testcase verification, dynamic Alembic head/schema consistency, repeat migration, API readiness, Docker builds, image identity checks, Trivy scans, and cleanup attempts.
- Correct hosted-observed Gitleaks false-positive behavior without weakening full-history scanning, correct Trivy 0.77.0 argument placement, and shorten cloud-container DNS names to valid label lengths.

## Security Tooling and Policy

| Tool | Installed/runtime version | Location | Responsibility and policy |
|---|---|---|---|
| Actionlint | 1.7.12 | `code-quality`; release archive checksum verified | Validates all workflow YAML; blocking. |
| Ruff correctness | 0.17.7 | Python 3.12 `code-quality` environment via `.github/requirements-ci.txt` | `ruff check local-backend cloud-backend packages/dlp_core scripts`; blocking E9/F policy with exact documented F401 exceptions. This is not the formatter. |
| Ruff format | 0.17.7 | Same quality environment | `quality_report.py` runs format check over the Python components; the existing 168/174 unformatted-file baseline is report-only. Unexpected tool/output failures block. |
| mypy | 1.19.1 | Same quality environment; `.mypy.ini` five-module scope | Type findings are report-only; invalid output, missing tool, timeout, or execution failures block. |
| Gitleaks | 8.30.1 | `secret-scanning`; full-history checkout (`fetch-depth: 0`) | Redacted full fetched history and merge-parent scanning. Findings and scan/report failures block. Summary output omits matched values and source snippets. |
| pip-audit | 2.9.0 | Local backend, cloud backend, and CI tooling Python environments | Audits resolved environments. Valid vulnerability findings are report-only; installation, advisory/network, timeout, malformed output, or incomplete scan blocks. |
| npm audit | npm supplied with configured Node 20; npm CLI patch is not pinned | Extension, dashboard, website jobs after `npm ci` | Lockfile-resolved dependency audit via `.github/scripts/dependency_report.py`; valid findings report-only, incomplete/invalid scan blocks. |
| Bandit | 1.9.4 | `code-quality`; Python source and CI scripts | JSON baseline; valid findings report-only. Scanner errors, malformed output, missing targets, timeout, and unexpected results block. |
| Hadolint | 2.16.1 | `code-quality`; both backend Dockerfiles | JSON report-only baseline. Empty/malformed output or scanner failure blocks. The local Dockerfile has a recorded `DL3013` warning. |
| Trivy | 0.77.0 | `local-container` and `cloud-container`, after build and image inspection | Vulnerability scan of exact local image identity with database updates enabled. Valid findings report-only; CLI, install/checksum, DB/network, timeout, JSON, missing-image, or image-identity failures block. |

The release checksum is verified before use for downloaded standalone tools. This detects mismatch with the downloaded checksum file; the checksum and artifact are fetched from the same release distribution channel, so this is not independent publisher provenance. npm audit uses npm's advisory service; pip-audit and Trivy use their respective advisory sources. Do not publish raw scanner reports, secrets, source snippets, or unredacted Gitleaks values.

**Vulnerability result versus scanner failure:** a valid parsed report with vulnerability findings means the scan completed; its historical findings are summarized and do not by themselves fail CI under the current report-only policy. A missing scanner, failed download/checksum, unavailable advisory/database service, network/TLS/DNS error, timeout, malformed or contradictory report, missing image, or unexpected exit means the result is untrustworthy and the mandatory job fails closed. Never interpret an unavailable scan as zero findings.

**Historical Gitleaks exceptions:** existing allowlists are narrow rule/path/immutable-commit tuples for verified historical synthetic, public, or lexical matches. The F02 synthetic merge duplicates were resolved by evidence and comment wording; an unstable synthetic merge SHA was not added as a broad exception. Do not copy these approvals to new findings. Any proposed security exception must name the exact component, rule/advisory and affected version or immutable occurrence, evidence and reachability assessment, mitigation, accountable owner, approving security/owner reviewer, review date, and expiry. It must be narrow, time-bounded, recorded by reviewed change, and must not mask scanner execution failures. No new exception or owner approval is created by F04.

Known vulnerability findings remain pending review in [05d-security-triage-and-enforcement-policy.md](05d-security-triage-and-enforcement-policy.md). In particular, do not claim the website, dashboard, Python, or container findings are resolved.

## Integration Infrastructure

- **Pytest markers:** `integration`, `postgres`, `contract`, `security`, and `regression` are registered in all three pytest configurations. Fast selection is `-m "not postgres"`; Integration selection is `-m "postgres or integration or contract"`. Fast retains security, contract, regression, and local/mock integration tests. Integration deliberately overlaps selected tests; marker selection is not a claim that every test is unique to one lane.
- **Shared package:** `local-backend/pytest.ini` also collects `../packages/dlp_core`; no duplicate shared-core job is added.
- **PostgreSQL:** Integration CI's cloud pytest job uses PostgreSQL 16 with a service health check and synthetic `doppel` test credentials. `TEST_POSTGRES_URL` points to `localhost:5432` on the runner. The database is disposable and expected empty for the PostgreSQL end-to-end test.
- **JUnit:** after pytest, a parser requires exactly one testcase named exactly `test_postgres_end_to_end`, with no failure, error, or skipped result. Missing, malformed, duplicate, skipped, or failed execution blocks the job.
- **Migrations and schema:** separate Integration steps apply fresh `alembic upgrade head`, derive expected heads from Alembic metadata, verify current heads, compare PostgreSQL schema to SQLAlchemy metadata, repeat the upgrade, and verify revision stability. The container job also migrates against PostgreSQL and checks its head. No hardcoded migration head is the workflow contract.
- **API readiness:** Uvicorn processes and built containers are checked against existing `/health` endpoints and service identity. Readiness loops are bounded. CI uses synthetic keys and disables optional model/cloud features for these checks.
- **Docker:** both builds use repository-root context and the existing backend Dockerfile, load locally, use separate BuildKit cache scopes, and set `push: false`. Local packaging installs CPU-only Torch; cloud packaging uses cloud requirements and excludes the model runtime.
- **Networking:** the cloud container uses an isolated Docker network and reaches PostgreSQL by container DNS name, not `localhost`. Names use the run ID to stay within Docker DNS label limits. Host-to-container health checks use loopback-published ports.
- **Container scan/runtime:** Trivy scans the exact inspected image after build and before runtime cleanup; no rebuild is done solely for scan and no image is pushed. Runtime health and migration checks follow.
- **Cleanup:** process/container/network cleanup is registered with traps. Some cleanup commands intentionally suppress removal errors; job completion is not independent proof every cleanup command succeeded. Hosted job isolation limits cross-run impact.

### Integration limitations

- No real pinned-model inference or model-dependent behavior is proven by Fast CI or the API smoke checks. The local image's configured Torch wheel is CPU-only.
- Production GPU support is not established by this CI work. The CPU-only image should not be represented as GPU-capable; owners must decide whether a separate production GPU packaging contract is needed.
- Migrations are tested against fresh/disposable databases and existing test fixtures, not a representative production database with existing customer data. Data-preservation and upgrade/downgrade guarantees require separate owner-led tests.
- PostgreSQL hosted execution and exact test output were not visible in raw logs; hosted API step conclusions are documented in F02.

## Hosted Validation and Performance

F02's final combined-validation source was `e6d7a2ff3ba95ad009665cfd04efac0084781695`, PR #6 targeting `testing`. GitHub Actions API records show successful conclusions for all named jobs and both aggregate gates. Raw downloadable logs returned HTTP 403; exact test counts, scan output, cache hits, and printed image IDs are therefore not asserted. F02-04 later records Fast CI #18 passing the website job and `required-checks` on docs-only source `1f4d359f27e151cea834a5c6d05bcc9006027ad6`.

| Hosted measurement | Run | Workflow wall-clock | Sum of job durations | Job execution envelope | Evidence note |
|---|---|---:|---:|---:|---|
| Original five-upstream-job Fast CI | CI #6 | 85 s | 218 s | 82 s | Original architecture baseline. |
| First successful seven-upstream-job Fast CI | CI #12 | 103 s | 304 s | 100 s | First recorded success at the expanded Fast topology. |
| Successful combined-validation Fast CI | Fast #16 | 110 s | 310 s | 105 s | All seven upstream jobs and `required-checks` succeeded. |
| Successful Integration CI | Integration #4 | 117 s | 274 s | 109 s | Four upstream jobs and `integration-required` succeeded. |
| Successful Testing gate | Testing #4 | 81 s | Not retained | Not retained | Job status only; not evidence of comprehensive Deep Testing. |
| Latest observed successful Fast CI | Fast #18 | Full workflow duration not retained | Not retained | Not retained | Website job reported as 1m 36s; website and `required-checks` passed. |

Workflow wall-clock is elapsed run time; jobs overlap, so the sum of job durations can be larger. The execution envelope is earliest upstream job start to final job completion and is distinct from both. The #18 website job duration is not a full workflow duration. No cache improvement is inferred from timing differences; cache hit output was unavailable.

## Website Investigation Handover

- Fast CI #15 and #17 passed checkout, Node setup, `npm ci`, dependency audit, typecheck, and lint, then failed at `npm run build`.
- Fast CI #16 and #18 passed the website job. #18 also passed `required-checks` in the later report.
- Website source/config/lockfile and the Fast workflow were unchanged across investigated revisions.
- Running the configured Turbopack production build locally reproduced a Google Font module resolution error in `next/font/google`; a webpack diagnostic completed successfully. Webpack is not the configured CI build.
- The exact hosted #15/#17 error output and runner details were unavailable. The local reproduction does not prove that hosted failures had the same cause. Do not call this a confirmed Turbopack defect or confirmed infrastructure flakiness.
- No website/workflow remediation is included. Website-owner review of the local reproduction remains required; CI owner should collect sanitized failed-step output and runtime details if the failure recurs.

See [F02-04-website-build-investigation.md](F02-04-website-build-investigation.md) for revisions, run identifiers, and evidence limits.

## Security Remediation Handover

The existing register is [05d-security-triage-and-enforcement-policy.md](05d-security-triage-and-enforcement-policy.md); this handover does not reprioritize by assigning people or grant waivers. Pending review includes:

- Website critical `next` and `cross-spawn` findings.
- Dashboard high-severity dependency findings.
- Python dependency findings in the local environment, including filelock, orjson, and setuptools.
- Container OS/Python vulnerability findings from the recorded Trivy scans.
- Bandit B310 cloud-sync URL/redirect/DNS/TLS review; B314/B405 XML parser review before external report input is enabled; and evaluation digest context review.
- Hadolint's local Dockerfile Torch pin warning.
- Container non-root execution and writable-directory ownership; Docker `HEALTHCHECK`; base-image digest pinning; reproducible Python dependency resolution; and compatible Torch pinning.
- Immutable GitHub Actions SHA pinning.
- Any future security exception approval, owner, mitigation, review date, and expiry.

The records are point-in-time scanner evidence. Refresh scans and assess component reachability before selecting remediation. No dependency or image finding is declared fixed or safe based only on report-only CI.

## External Testing Handover

The [Task 08 external testing contract](08-external-testing-integration-contract.md) remains the contract of record. External testing is **not activated**. The testing engineer must provide, and owners must review, all of the following before implementation:

- Repository owner/name, visibility, approved access policy, authentication requirements, and an approved immutable commit SHA/release; compatible Doppel revision policy and repository ownership/review policy.
- Supported OS, Python/Node versions, dependency installation commands, lockfiles/hashes, system packages, Docker/PostgreSQL/application-service requirements, immutable model resources, CPU/memory/disk requirements, and network policy.
- Service base URLs and health expectations, API authentication, feature flags, synthetic environment and synthetic PII-safe fixtures.
- Fixed entry point and argument vector, supported test profiles and selection, expected duration and timeout, exit-code/retry/cleanup rules, minimum execution and required-testcase guarantees, and failure/skip/partial/infrastructure acceptance criteria.
- JUnit or equivalent schema/path, execution summary and failed/skipped ID format, optional coverage/security/model outputs, artifact paths/retention, redaction requirements, and exception/approval/ownership requirements.
- Security review and disposition for the dormant external-result XML parser findings B314/B405; decide on a hardened parser (for example, `defusedxml`) before parsing untrusted external reports.
- Explicit testing, repository, security, and CI/CD owner approval of trust boundaries, secrets, fork/PR eligibility, network access, thresholds, and artifact lifecycle.

No repository identity, immutable revision, authentication, install/test command, profile, acceptance threshold, or owner identity is invented here. The external verifier scaffolding does not execute external code or make the contract complete.

## Branch Protection Handover

F03 is the completed planning record: [F03-branch-protection-plan.md](F03-branch-protection-plan.md). The proposed required-check policy is:

| Target branch | Proposed aggregate checks |
|---|---|
| `development` | `required-checks` |
| `testing` | `required-checks`, `integration-required` |
| `main` | `required-checks`, `integration-required` |

Remote protection/ruleset state is **unknown, not verified active or absent**. The unauthenticated settings/API audit was rate-limited. Before activation, authorized repository/organization owners must inspect effective inherited and repository rules, approve the branch policy and review/bypass settings, confirm exact status-check labels and GitHub Actions App identity, save the approved rules, reinspect effective policy, and verify with ordinary PR runs. F03 proposes at least one approval for development/testing and two for main subject to owner approval and reviewer capacity; this is not activated policy. Do not require the existing Testing gate, external testing, or an unvalidated check.

## Final Acceptance Matrix

| Category | Status | Evidence / boundary |
|---|---|---|
| Implemented | Complete within approved scope | Fast CI, Integration CI, security reporting and gates as described in existing reports and checked-in workflows. |
| Locally validated | Complete for documented checks | Workflow parsing/lint, reporter/gate fixtures, pytest marker and PostgreSQL checks, API/container validations are recorded in Tasks 01–08/F01/F02-03. Not repeated for this documentation handover. |
| Hosted validated | Partial, revision-specific | Fast #16 and Integration #4 all required jobs/gates passed; Testing gate #4 status passed. Fast #18 later passed website and `required-checks`. Raw logs and some detailed outputs are unavailable. |
| Documented | Complete for F04A deliverables | This handover, [developer guide](developer-ci-guide.md), [troubleshooting runbook](ci-troubleshooting-runbook.md), and updated index. |
| Pending owner approval | Pending | Security register, website owner review, external testing trust/contract, branch protection, reviewer/App identity, and any exceptions/remediations. No owner identities are assigned. |
| Pending external dependency | Pending | Testing engineer's complete external testing handoff and immutable source revision; GitHub settings access for effective protection inspection. |
| Known unresolved issue | Open | Hosted website #15/#17 root cause remains unresolved; security findings remain; raw hosted logs and latest full #18 timing unavailable. |
| Deferred | Not activated | Deep Testing coverage, external testing, security remediation/enforcement, release automation, deployment, and branch protection activation. |

**F04A documentation handover:** complete when these files pass the documented link, content, and whitespace validation. **F04B operational acceptance:** pending owner review, hosted validation of the handover revision as required by the team, effective branch-protection activation/verification, security triage approvals, and external testing ownership inputs. This does not mark the entire CI/CD lifecycle complete.

## References

- [CI documentation index](README.md)
- [Hosted results](F02-hosted-validation-results.md)
- [Security register](05d-security-triage-and-enforcement-policy.md)
- [External testing contract](08-external-testing-integration-contract.md)
- [Branch protection plan](F03-branch-protection-plan.md)
- [Website investigation](F02-04-website-build-investigation.md)