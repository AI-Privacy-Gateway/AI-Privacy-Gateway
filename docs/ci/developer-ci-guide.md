# Developer CI Guide

This guide describes the checked-in workflows, not active branch-protection settings. Fast CI and Integration CI are implemented; remote protection is still pending owner inspection and approval. See [F04](F04-final-engineering-handover.md) for scope and evidence limits.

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

Use the GitHub pull-request UI and the repository PR template to select the target branch, summarize the change, complete privacy/testing checklists, and request required reviewers. The template describes CODEOWNERS, but F03 found no CODEOWNERS file in the audited workspace; do not assume automatic owner assignment. No `gh` CLI requirement is established by this repository.

## Workflow Selection

| Pull request target | Workflows expected from YAML |
|---|---|
| `development` | Fast CI |
| `testing` | Fast CI, Integration CI, existing Testing gate |
| `main` | Fast CI, Integration CI, existing Testing gate |

Pushes to `development`, `testing`, and `main` run both Fast CI and Integration CI. The Testing gate has no push trigger; it runs for PRs to `testing`/`main` and manual dispatch. Both Fast and Integration CI can also be started by `workflow_dispatch`. Integration CI does not run on a PR targeting `development`.

The stable aggregate job names are `required-checks` and `integration-required`. The branch-protection proposal is in [F03](F03-branch-protection-plan.md); it is not evidence that checks are currently enforced by GitHub settings.

## Local Reproduction

Run commands in the indicated working directory with the corresponding project dependencies installed. Fast CI uses Python 3.12, Node 20, and Ubuntu hosted runners; local OS/runtime differences can affect reproduction.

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
python -m ruff check local-backend cloud-backend packages/dlp_core scripts
python .github/scripts/quality_report.py
python .github/scripts/test_quality_report.py
python .github/scripts/test_dependency_report.py
python .github/scripts/test_static_security_report.py
python .github/scripts/test_container_security_report.py
```

The Ruff check is blocking correctness lint. `quality_report.py` checks Ruff formatting and the configured mypy scope as report-only baselines, but fails on tool/execution/output errors. The test scripts above exercise scanner-result classification; they do not rescan dependencies or images by themselves.

Actionlint, Gitleaks, Hadolint, and Trivy are separately downloaded in CI at the versions/checksum procedures in the workflow and reports. To reproduce their full CI behavior locally, use the same pinned binary, checksum verification, target, and reporter invocation. Gitleaks must scan complete fetched history and use `--redact`; never print or attach its raw JSON report. Trivy requires the online vulnerability database and the exact built image identity.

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
- Report-only means valid findings are summarized without failing the job; it does not mean remediation is approved. Scanner installation, network/advisory or database access, timeout, invalid output, missing image, or result mismatch is an incomplete scan and blocks.
- Ruff correctness lint, pytest, npm test/lint/typecheck/build, JUnit execution verification, migration/schema checks, readiness checks, the aggregate gates, and unapproved Gitleaks detections are blocking.
- Ruff format, configured mypy findings, valid pip-audit/npm-audit findings, valid Bandit findings, Hadolint findings, and valid Trivy vulnerability findings are currently report-only.

The complete symptom-by-symptom procedure is in the [troubleshooting runbook](ci-troubleshooting-runbook.md).

## Security Exceptions and Infrastructure Defects

Do not add a scanner exception to make a run green. For a proposed exception, first determine the exact rule/advisory, affected file/package/image and immutable revision; document evidence, reachability, mitigation, accountable component owner, security/owner approver, review date, and expiry in a reviewed change. Historical Gitleaks allowlists are exact immutable rule/path/commit entries and do not authorize a new exception. No vulnerability waiver is currently approved by these CI reports.

For a CI infrastructure defect, capture sanitized run metadata and exact failing command/tool version, runner/runtime details available in the logs, and whether the same revision reproduces locally. Route it to the CI/CD maintainer; involve the relevant backend/frontend/platform/security owner according to the failing component. Never include secret values, raw Gitleaks reports, real PII, production credentials, or raw unredacted scanner output in an issue. Do not bypass, rename, disable, or mark mandatory checks successful by hand.

## Limits

No comprehensive Deep Testing coverage is established. Real-model inference, production GPU support, representative existing-data migration safety, external testing, active branch protection, remediation of recorded vulnerabilities, release automation, and deployment are separate pending work. See the [F04 handover](F04-final-engineering-handover.md) and [F03 protection plan](F03-branch-protection-plan.md).