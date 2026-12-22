# Developer CI Guide

This guide describes the checked-in workflows and the proposed branch-protection policy. Fast CI and Integration CI are implemented; remote branch protection is still pending owner inspection and approval. See the [README CI/CD section](../../README.md#cicd) for architecture, hosted evidence, and current scope, and [05d](05d-security-triage-and-enforcement-policy.md) for the vulnerability register and dated enforcement plan.

## Branches and Pull Requests

The repository PR template documents this promotion path:

- Create `feat/<short-name>` for feature work or `fix/<short-name>` for a fix from current `development`.
- Open a PR from `feat/*`, `fix/*`, or `docs/*` to `development`.
- Open `development` to `testing` as a release PR; open `testing` to `main` as a sign-off PR.

Example commands (replace the branch suffix with a concise task name):

```sh
git switch development
git pull --ff-only origin development
git switch -c feat/short-name
# or: git switch -c fix/short-name
git push -u origin feat/short-name
```

Use the GitHub pull-request UI and the repository PR template to select the target branch, summarize the change, complete privacy/testing checklists, and request required reviewers. The template describes CODEOWNERS; `.github/CODEOWNERS` currently exists only as a template with placeholder handles, so do not assume automatic owner assignment until real identities are confirmed. No `gh` CLI requirement is established by this repository.

Keep CI changes and documentation changes in reviewable chunks where practical. Workflow, scanner-policy, and helper-script changes should include focused validation and should not mix unrelated application or dependency upgrades.

## Workflow Selection

| Pull request target | Workflows expected from YAML |
|---|---|
| `development` | Fast CI |
| `testing` | Fast CI, Integration CI, existing Testing gate |
| `main` | Fast CI, Integration CI, existing Testing gate |

Pushes to `development`, `testing`, and `main` run both Fast CI and Integration CI. The Testing gate has no push trigger; it runs for PRs to `testing`/`main` and manual dispatch. Both Fast and Integration CI can also be started by `workflow_dispatch`. Integration CI does not run on a PR targeting `development`.

The stable aggregate job names are `required-checks` and `integration-required`. Fast CI has seven mandatory upstream jobs (`code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, `website`); Integration CI has four (`local-integration`, `cloud-integration`, `local-container`, `cloud-container`). The aggregate gates are `if: always()` and fail unless every expected upstream result is `success`. A skipped, cancelled, missing, malformed, or failed result is never a pass. The branch-protection proposal is in [Branch Protection Proposal](#branch-protection-proposal); it is not evidence that checks are currently enforced by GitHub settings.

Third-party actions are pinned to full commit SHAs with version comments. `.github/dependabot.yml` opens weekly update PRs for GitHub Actions, pip manifests/requirements, and npm lockfiles; when merging those, keep action SHA pins/version comments and lockfiles consistent. Downloaded standalone CLI tools are version-pinned and checksum-verified by the workflow steps; do not replace them with unpinned installs.

## Integration CI Infrastructure

- **Pytest markers:** `integration`, `postgres`, `contract`, `security`, `regression`, `model`, and `eval` are registered in all three pytest configurations. Fast selection is `-m "not postgres"`; Integration selection is `-m "postgres or integration or contract"`. `integration` is reserved for tests that require real infrastructure (currently only the PostgreSQL end-to-end test), and `contract` is applied per test to explicit API/data contracts. Fast retains all non-PostgreSQL tests, including security, regression, and contract markers; Integration overlaps Fast only for those per-test contract nodes. `model` and `eval` are reserved for the Testing gate's model-dependent selection and currently select no tests until those features land.
- **Shared package:** `local-backend/pytest.ini` also collects `../packages/dlp_core`; there is no separate shared-core job.
- **PostgreSQL:** Integration CI's cloud pytest job uses PostgreSQL 16 with a service health check and synthetic `doppel` test credentials. `TEST_POSTGRES_URL` points to `localhost:5432` on the runner. The database is disposable and expected empty for the PostgreSQL end-to-end test.
- **JUnit:** after pytest, a parser requires exactly one testcase named exactly `test_postgres_end_to_end`, with no failure, error, or skipped result. Missing, malformed, duplicate, skipped, or failed execution blocks the job.
- **Migrations and schema:** separate Integration steps apply fresh `alembic upgrade head`, derive expected heads from Alembic metadata, verify current heads, compare PostgreSQL schema to SQLAlchemy metadata, repeat the upgrade, and verify revision stability. The container job also migrates against PostgreSQL and checks its head. No hardcoded migration head is the workflow contract.
- **API readiness:** Uvicorn processes and built containers are checked against existing `/health` endpoints and service identity. Readiness loops are bounded. CI uses synthetic keys and disables optional model/cloud features for these checks.
- **Docker:** both builds use repository-root context and the existing backend Dockerfile, load locally, use separate BuildKit cache scopes, and set `push: false`. Local packaging installs CPU-only Torch; cloud packaging uses cloud requirements and excludes the model runtime.
- **Networking:** the cloud container uses an isolated Docker network and reaches PostgreSQL by container DNS name, not `localhost`. Names use only the run ID to stay within Docker DNS label limits. Host-to-container health checks use loopback-published ports.
- **Container scan/runtime:** Trivy scans the exact inspected image after build and before runtime cleanup; no rebuild is done solely for scan and no image is pushed. Runtime health and migration checks follow.
- **Cleanup:** process/container/network cleanup is registered with traps. Some cleanup commands intentionally suppress removal errors; job completion is not independent proof every cleanup command succeeded. Hosted job isolation limits cross-run impact.

Integration limits: Fast and Integration CI do not prove real pinned-model inference, production GPU support, or migration safety against a representative database with existing customer data. The local image's configured Torch wheel is CPU-only and must not be represented as GPU-capable. No production inventory or external-test execution is included.

## Local Reproduction

Run commands in the indicated working directory with the corresponding project dependencies installed. Fast CI uses Python 3.12, Node 24 LTS, and Ubuntu hosted runners; local OS/runtime differences can affect reproduction.

### Python suites

To mirror the Fast CI local-backend install from the repository root, use the same active virtual environment and install commands:

```sh
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
```

From `local-backend/`, the Fast CI pytest selection is:

```sh
DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
  python -m pytest -q --strict-markers -m "not postgres"
```

The local pytest configuration also collects `../packages/dlp_core`; do not run it a second time when reproducing the `local-backend` job.

Install the optimized cloud environment and run Fast CI from the repository root:

```sh
(cd cloud-backend && python -m pip install -r requirements.txt)
(cd cloud-backend && python -m pytest -q --strict-markers -m "not postgres")
```

The cloud environment is installed from `cloud-backend/requirements.txt`. Fast CI deliberately does not set `TEST_POSTGRES_URL` and deselects the PostgreSQL test by marker.

Integration selections are:

```sh
(cd local-backend && DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
  python -m pytest -q --strict-markers -m "postgres or integration or contract")

# after starting a disposable PostgreSQL 16 database
(cd cloud-backend && \
  TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test \
  python -m pytest -q --strict-markers \
  -m "postgres or integration or contract" --junitxml=integration-results.xml)
```

The cloud integration environment requires the optimized `cloud-backend/requirements.txt` install and an empty disposable database. Do not point these commands at production or shared data. CI separately verifies the exact JUnit testcase, fresh/repeated migrations, schema consistency, and API readiness; a bare pytest command does not reproduce all those workflow steps.

The repository helper `scripts/run_all_tests.sh` invokes the two backend pytest suites with its own local `.venv` paths. It is useful for local broad testing but does not pass CI's marker expressions, does not set a PostgreSQL URL, and is not an exact reproduction of either workflow.

### JavaScript projects

Run from the named project directory:

```sh
(cd extension && npm ci && npm test && npm run lint)
(cd dashboard && npm ci && npm run typecheck && npm run build)
(cd website && npm ci && npm run typecheck && npm run lint && npm run build)
```

These commands reflect the current package scripts and CI order. CI also runs the component's dependency-audit wrapper after `npm ci`; advisory service failures are blocking, while valid findings are currently report-only. The website build uses the configured `next build`; do not substitute the successful local webpack diagnostic for the CI build.

### Quality and security checks

Install the exact direct Python quality/scanner pins with:

```sh
python -m pip install -r .github/requirements-ci.txt
python -m ruff check local-backend cloud-backend packages/dlp_core scripts .github/scripts
python .github/scripts/quality_report.py
python .github/scripts/test_quality_report.py
python .github/scripts/test_dependency_report.py
python .github/scripts/test_static_security_report.py
python .github/scripts/test_container_security_report.py
python .github/scripts/test_integration_gate.py
python .github/scripts/test_external_test_report.py
```

The Ruff check is blocking correctness lint. `quality_report.py` checks Ruff formatting and the configured mypy scope as report-only baselines, but fails on tool/execution/output errors. The test scripts above exercise scanner-result classification; they do not rescan dependencies or images by themselves.

Actionlint, Gitleaks, Hadolint, and Trivy are separately downloaded in CI at the versions/checksum procedures in the workflow and reports. To reproduce their full CI behavior locally, use the same pinned binary, checksum verification, target, and reporter invocation. Gitleaks must scan complete fetched history and use `--redact`; never print or attach its raw JSON report. Trivy requires the online vulnerability database and the exact built image identity. The container-security reporter tests optionally use a real binary via `TRIVY_BINARY`; without it, the real-binary compatibility test is skipped.

### Container build diagnostics

The checked-in builds use the repository root as context:

```sh
docker buildx build --load --progress=plain \
  --tag doppel-local-ci:validation -f local-backend/Dockerfile .
docker buildx build --load --progress=plain \
  --tag doppel-cloud-ci:validation -f cloud-backend/Dockerfile .
```

Integration CI then inspects and scans those built images before disposable runtime checks. It does not push them. These build commands can require substantial disk/time, especially for the local CPU Torch image; they are not required for every code change.

## Inspecting Failures and Aggregate Gates

Open the failing workflow run, expand the failed job, then inspect the first failed step and its prerequisite setup. Record the workflow/run number, attempt, source SHA, target branch, job and step names, tool/runtime versions, and sanitized error output. For concurrent work, confirm whether the displayed run is the latest run for the PR/ref.

- A failed upstream job causes its aggregate gate to fail. Fix the underlying step and wait for a fresh successful run.
- A skipped, cancelled, missing, malformed, or unexpected result also fails the aggregate gate by design. Do not treat “no tests collected” or a cancelled job as a pass.
- `required-checks` aggregates the seven Fast jobs. `integration-required` aggregates the four Integration jobs. Upstream green jobs do not replace the aggregate status.
- Both aggregate gates run the same tested script, `.github/scripts/integration_gate.py`, and pass their upstream job IDs with `--expected`. Keep each `--expected` list in sync with that job's `needs` list.
- Report-only means valid findings are summarized without failing the job; it does not mean remediation is approved. Scanner installation, network/advisory or database access, timeout, invalid output, missing image, or result mismatch is an incomplete scan and blocks.
- Ruff correctness lint, pytest, npm test/lint/typecheck/build, JUnit execution verification, migration/schema checks, readiness checks, the aggregate gates, and unapproved Gitleaks detections are blocking.
- Ruff format, configured mypy findings, valid pip-audit/npm-audit findings, valid Bandit findings, Hadolint findings, and valid Trivy vulnerability findings are currently report-only. [05d](05d-security-triage-and-enforcement-policy.md) records the dated plan to begin blocking new Critical/High findings with available fixes.

The complete symptom-by-symptom procedure is in the [troubleshooting runbook](ci-troubleshooting-runbook.md).

## Security Tooling, Exceptions, and Infrastructure Defects

| Tool | Pin / location | Policy |
|---|---|---|
| Actionlint | 1.7.12, checksum-verified release | Blocking validation of all workflow YAML. |
| Ruff correctness | 0.17.7 via `.github/requirements-ci.txt` | Blocking `E9`/`F` correctness checks with exact documented `F401` exceptions. |
| Ruff format / mypy | 0.17.7 / 1.19.1 in the quality environment | Report-only baselines; tool/output failures block. |
| Gitleaks | 8.30.1, checksum-verified release, full history | Blocking; redacted full-history and merge-parent scan with sanitized summaries. |
| pip-audit / npm audit | pip-audit 2.9.0 / npm from configured Node 24 | Resolved-environment audits; valid findings report-only, incomplete scans block. |
| Bandit | 1.9.4 in the quality environment | JSON baseline; valid findings report-only, scanner failures block. |
| Hadolint | 2.16.1, checksum-verified binary | Dockerfile JSON baseline; findings report-only, invalid/empty output blocks. |
| Trivy | 0.77.0, checksum-verified archive | Exact built-image vulnerability scan; valid findings report-only, CLI/DB/network/image/identity failures block. |

Do not add a scanner exception to make a run green. For a proposed exception, first determine the exact rule/advisory, affected file/package/image and immutable revision; document evidence, reachability, mitigation, accountable component owner, security/owner approver, review date, and expiry in a reviewed change. Historical Gitleaks allowlists are exact immutable rule/path/commit entries and do not authorize a new exception; the reviewed synthetic evaluation JWT fixtures are bounded to the exact `jwt` and `generic-api-key` rules and two exact file paths. Any exception must be narrow, time-bounded, and re-evaluated when fixes or exposure change. No vulnerability waiver is currently approved by these CI reports.

For a CI infrastructure defect, capture sanitized run metadata and exact failing command/tool version, runner/runtime details available in the logs, and whether the same revision reproduces locally. Route it to the CI/CD maintainer; involve the relevant backend/frontend/platform/security owner according to the failing component. Never include secret values, raw Gitleaks reports, real PII, production credentials, or raw unredacted scanner output in an issue. Do not bypass, rename, disable, or mark mandatory checks successful by hand.

## Hosted Validation and Current Status

- Fast CI #16, Integration CI #4, and Testing gate #4 passed for source `e6d7a2f` (PR #6 targeting `testing`). GitHub Actions API confirms job/step conclusions, but raw logs returned HTTP 403, so exact test counts, scanner summaries, cache hits, and printed image IDs were not verified.
- Later Fast CI #18 passed the website job and `required-checks` on docs-only source `1f4d359`. Fast CI #15 and #17 failed at `npm run build`; no website source change correlates with the failures, and the hosted root cause remains unresolved. See the [runbook](ci-troubleshooting-runbook.md#known-resolved-and-unresolved-incidents).
- `.github/workflows/testing-gate.yml` remains a lightweight placeholder and is not evidence of comprehensive model evaluation, Deep Testing, or red-team coverage, and it is not proposed as a required check. Its model/eval markers now fail fast on unregistered markers and explicitly report when no model/eval tests are selected yet.
- Report-only vulnerability findings remain unresolved pending component-owner review and the enforcement dates in [05d](05d-security-triage-and-enforcement-policy.md). Successful CI is not a clean bill of health.
- External testing is not activated; the contract of record is [Task 08](08-external-testing-integration-contract.md), which requires owner-approved repository, command, acceptance, security, and artifact inputs before implementation.

## Branch Protection Proposal

Planning is complete for owner review, but branch protection is **not activated** and current remote/inherited rules are **unknown**: the read-only audit was rate-limited and could not inspect rulesets or check-run App metadata. Do not treat HTTP 403 or a sign-in-only settings page as evidence that protection is absent or active. Do not add a bypass or merge the validation PR to demonstrate checks.

| Branch | PR required | Required checks | Proposed approvals | Other proposed settings |
|---|---|---|---|---|
| `development` | Yes | `required-checks` | At least 1 | Conversation resolution; recommend dismissing stale approvals after new commits; block force-push/deletion; enforce for admins; no routine bypass. |
| `testing` | Yes | `required-checks`, `integration-required` | At least 1 | Same as `development`; evaluate strict up-to-date requirements. |
| `main` | Yes | `required-checks`, `integration-required` | Propose 2, subject to capacity/owner approval | Same plus recommend strict up-to-date requirements. |

Additional owner rules:

- Do not require the individual upstream jobs separately, because the aggregate checks are the intended contract. Do not require `testing-gate.yml`, external testing, or any unvalidated check. No new checks are proposed.
- Do not enable a merge queue under this plan: neither required workflow declares `merge_group`, so queue-generated merge-group commits would not trigger the checks.
- Stale-approval dismissal and strict up-to-date checks reduce risk but increase rerun/review churn; owners should decide those costs before activation. A two-review `main` rule depends on enough eligible reviewers.
- `CODEOWNERS` should be established only after owners confirm real identities and coverage. Sensitive paths include `.github/workflows/`, `.github/scripts/`, `.gitleaks.toml`, scanner configuration, and CI dependency manifests.
- Emergency bypass is only for a documented production/security incident with recorded ticket, reason, affected commit/checks, approver, compensating validation, follow-up, and owner notification. It is never a way to skip a failing check for normal delivery.

The activation steps, verification scenarios, and rollback procedure are in the [troubleshooting runbook](ci-troubleshooting-runbook.md#branch-protection-activation-and-rollback). Required owner decisions include effective rule inspection, exact check/App identity, approval counts and capacity, stale/strict settings, bypass/admin policy, staged activation timing, CODEOWNERS identities, and merge-queue confirmation.

## Limits

No comprehensive Deep Testing coverage is established. Real-model inference, production GPU support, representative existing-data migration safety, external testing, active branch protection, remediation of recorded vulnerabilities, release automation, and deployment are separate pending work. See the [README CI/CD section](../../README.md#cicd), [05d](05d-security-triage-and-enforcement-policy.md), and the [troubleshooting runbook](ci-troubleshooting-runbook.md).
