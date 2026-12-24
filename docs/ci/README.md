# CI Guide

This is the single operational reference for the checked-in CI/CD pipeline: what runs, how to reproduce it locally, how to handle failures, and what remains pending. Workflow definitions live in `.github/workflows/`.

## Pipeline at a glance

| Workflow | Triggers | Mandatory jobs | Required aggregate check |
|---|---|---|---|
| Fast CI (`.github/workflows/ci.yml`) | PR and push to `development`, `testing`, `main`; merge queue; manual dispatch | `code-quality`, `secret-scanning`, `local-backend`, `ocr-multimodal`, `cloud-backend`, `extension`, `dashboard`, `website` | `required-checks` |
| Integration CI (`.github/workflows/integration.yml`) | Push to `development`, `testing`, `main`; PR to `testing`, `main`; merge queue; manual dispatch | `local-integration`, `cloud-integration`, `local-container`, `cloud-container`, `ocr-integration` | `integration-required` |
| Testing gate (`.github/workflows/testing-gate.yml`) | PR to `testing`, `main`; manual dispatch | `evals and red-team gate` | None |

A PR to `development` runs Fast CI only. The active `development` merge queue runs Fast CI and Integration CI on queued `merge_group` refs; both required workflows declare `merge_group` so the same mandatory jobs and aggregate gates validate the queued merge. All workflows use read-only permissions, ref-scoped concurrency with cancellation, and bounded job timeouts. Both aggregate gates fail closed: a missing, skipped, cancelled, failed, or malformed upstream result is never a pass. Testing gate is a lightweight placeholder and is not a proposed required check.

Third-party actions are pinned to full commit SHAs. `.github/dependabot.yml` sends weekly updates for GitHub Actions, pip manifests, and npm lockfiles. Downloaded tools (Actionlint, Gitleaks, Hadolint, Trivy) are version-pinned and checksum-verified; Python scanner pins live in `.github/requirements-ci.txt`. Caches are keyed by dependency files, separate BuildKit scopes, and the daily Trivy database key.

## F3 OCR CI records

Records 09–12 are dated audit reports from before the F3 image/visual PII feature commits. Each report starts with a 2026-12-24 amendment summarizing the superseding direct-engine, OpenCV/headless, pinned YuNet, and verifier-inventory changes; use this guide and the amendments for current operational behavior.

| Record | Scope |
|---|---|
| [09-f3-ocr-integration-baseline.md](09-f3-ocr-integration-baseline.md) | Initial F3 OCR integration ancestry, CI preservation, baseline checks, and gaps (historical 2026-12-16 baseline) |
| [10-f3-ocr-dependency-runtime-audit.md](10-f3-ocr-dependency-runtime-audit.md) | OCR-CI-03 Python 3.12 environment, dependency inventory, native Tesseract verification, security audit, and test baseline (historical pre-feature snapshot) |
| [11-f3-ocr-fast-ci-integration.md](11-f3-ocr-fast-ci-integration.md) | OCR-CI-04 Fast CI deterministic dependency install, native marker exclusion, fail-closed JUnit verification, fixtures, and local validation (historical; amended for 166-test deterministic/visual contract) |
| [12-f3-ocr-native-integration-ci.md](12-f3-ocr-native-integration-ci.md) | OCR-CI-05 Integration CI native Tesseract provisioning, runtime preflight, English/Arabic smoke checks, mandatory native test verification, dependency audit, artifacts, and local validation (historical; amended for 5-test native contract and face-model provisioning) |

## What runs where

### Fast CI

- `code-quality`: Actionlint 1.7.12, blocking Ruff correctness lint, report-only Ruff format and mypy, CI-tooling `pip-audit`, report-only Bandit 1.9.4 and Hadolint 2.16.1, and regression tests for the report classifiers.
- `secret-scanning`: checksum-verified Gitleaks 8.30.1 scans all fetched history and merge-parent diffs with `--redact`. The raw report is temporary; only validated, escaped metadata (rule, path, line bounds, commit, fingerprint) is summarized, and raw reports are deleted.
- `local-backend`: Python 3.12 with CPU-only Torch, root requirements plus `local-backend/requirements-ocr.txt` (`Pillow`, `numpy`, `opencv-python-headless`; no `pytesseract`), `pip-audit`, then `pytest -q --strict-markers -m "not postgres and not ocr_native"` with fail-closed JUnit verification of the 166 required deterministic OCR/visual testcases across `tests.test_ocr_scaffold` (10), `tests.test_ocr_pdf` (31), `tests.test_ocr_failclosed` (43), `tests.test_multimodal` (45), `tests.test_ooxml_and_images` (23), and `tests.test_visual_types` (14), while excluding the 5 `ocr_native` tests. Its import check verifies `PIL`, `numpy`, `pymupdf`, `pytest`, and `cv2`. Its `pytest.ini` also collects `../packages/dlp_core`, so there is no separate shared-core job.
- `ocr-multimodal`: Python 3.12 with CPU-only Torch, root requirements plus the OCR extra, native Tesseract with English and Arabic data, pinned `face-yunet` fetch and checksum verification from `scripts/models.json`, then the local suite with real OCR and visual engines; any OCR/visual-engine skip fails the job. The production `TesseractEngine` calls the binary directly over stdin/stdout; there is no `pytesseract` dependency.
- `cloud-backend`: `cloud-backend/requirements.txt` install, `pip-audit`, then `pytest -q --strict-markers -m "not postgres"`.
- `extension`: Node 24, `npm ci`, `npm audit`, `npm test`, `npm run lint`.
- `dashboard`: Node 24, `npm ci`, `npm audit`, `npm run typecheck`, `npm run build`.
- `website`: Node 24, `npm ci`, `npm audit`, `npm run typecheck`, `npm run lint`, `npm run build`.
- `required-checks`: runs the aggregate-gate regression test and fails unless all eight upstream jobs above succeeded.

### Integration CI

- `local-integration`: starts the local API and checks `/health` (`status=ok`, `service=pii-gateway-backend`), then runs local tests selected by `postgres or integration or contract`.
- `cloud-integration`: PostgreSQL 16 service; tests selected by `postgres or integration or contract` with JUnit output; requires exactly one successful, unskipped `test_postgres_end_to_end` testcase; applies fresh and repeated `alembic upgrade head`; checks dynamic Alembic heads, current revision, and PostgreSQL schema against SQLAlchemy metadata; starts the cloud API and checks `/health` (`status=ok`, `service=cloud-control-plane`).
- `local-container`: builds `local-backend/Dockerfile` from the repository root, loads but never pushes it, inspects the image, runs Trivy 0.77.0 against that exact image, then checks `/health` in a disposable container.
- `cloud-container`: builds `cloud-backend/Dockerfile` the same way, scans it, starts a disposable PostgreSQL 16 container and the cloud image on an isolated Docker network, verifies migrations and schema revision, then checks `/health`.
- `ocr-integration`: Ubuntu 24.04 with Python 3.12, root requirements plus the OCR extra (`Pillow`, `numpy`, `opencv-python-headless`; no `pytesseract`), Tesseract 5.3.4 with English and Arabic data and the DejaVu test font, direct-engine runtime preflight (7 checks including engine command/version/languages), English/Arabic smoke checks, pinned `face-yunet` fetch/verify from `scripts/models.json`, mandatory native OCR/visual pytest selection (5 tests across 3 modules) with fail-closed JUnit verification, OCR dependency audit/classification, and diagnostic artifact upload.
- `integration-required`: fails unless all five upstream jobs above succeeded.

Cloud container and network names use only `GITHUB_RUN_ID` to stay under Docker's 63-character DNS label limit. Cleanup uses traps. Local images intentionally use CPU-only Torch; cloud packaging uses cloud requirements without the model runtime. These jobs do not prove production GPU support or migration safety against existing customer data.

### Testing gate

Runs on PRs to `testing`/`main` and manual dispatch. It installs Python dependencies, caches/fetches pinned models if configured, runs `pytest -q --strict-markers -m "model or eval"`, and invokes `python -m dlp_core.eval.redteam --fail-above 0.0` when available. Exit code 5 from pytest means no model/eval tests are selected yet and is reported as an explicit skip; other failures fail the job. Artifacts are uploaded even on failure. This is not comprehensive Deep Testing or a completed red-team gate.

### Test markers

`integration`, `postgres`, `contract`, `security`, `regression`, `model`, `eval`, and `ocr_native` are registered with strict markers in `local-backend/pytest.ini`, `cloud-backend/pytest.ini`, and `packages/dlp_core/pytest.ini`. Fast selects `not postgres and not ocr_native`; Integration selects `postgres or integration or contract`; the native OCR job selects `ocr_native and not postgres`; Testing gate selects `model or eval`. `integration` is reserved for tests needing real infrastructure (currently only the PostgreSQL end-to-end test). Contract tests marked `contract` run in both Fast and Integration selection sets. Five real-engine tests are marked `ocr_native`: `tests.test_ocr_pdf` (2), `tests.test_ocr_failclosed` (2), and `tests.test_multimodal` (1, real Tesseract plus YuNet).

## Security and quality policy

| Tool | Pin / location | Policy |
|---|---|---|
| Actionlint | 1.7.12, checksum-verified | Blocking validation of all workflow YAML. |
| Ruff correctness | 0.17.7 via `.github/requirements-ci.txt` | Blocking `E9`/`F` checks with documented `F401` exceptions. |
| Ruff format / mypy | 0.17.7 / 1.19.1 | Report-only baselines; tool/output failures block. |
| Gitleaks | 8.30.1, checksum-verified, full history | Blocking; redacted scan with sanitized summaries. |
| pip-audit / npm audit | pip-audit 2.9.0 / Node 24 npm | Resolved-environment audits; valid findings report-only, incomplete scans block. |
| Bandit | 1.9.4 | JSON baseline; valid findings report-only, scanner failures block. |
| Hadolint | 2.16.1, checksum-verified | Dockerfile JSON baseline; valid findings report-only, invalid/empty output blocks. |
| Trivy | 0.77.0, checksum-verified | Exact built-image scan; valid findings report-only, CLI/DB/network/image/identity failures block. |

**Blocking:** workflow validation, Ruff correctness, pytest, npm test/lint/typecheck/build, integration/JUnit/migration/API/container checks, aggregate gates, unapproved Gitleaks findings, and any scanner installation, checksum, timeout, advisory/database access, malformed/incomplete output, or result-classification failure.

**Report-only at present:** valid findings from `pip-audit`, `npm audit`, Bandit, Hadolint, Trivy, Ruff format, and mypy. Report-only is not a waiver or remediation, and CI success is not a clean bill of health.

Do not add an exception to make a run green. Exceptions must be narrow, reviewed, time-bounded, and re-evaluated when fixes or exposure change; document the rule/advisory, component, affected versions, evidence, owner, approver, review date, and expiry. `.gitleaks.toml` exceptions are exact rule/path/commit entries for reviewed historical matches, plus two bounded rule/file allowlists for reviewed synthetic evaluation fixtures. A new match or changed path remains blocking; if a real credential is suspected, stop exposing it and assess rotation/revocation. Never print or upload a raw Gitleaks JSON report (it retains a `Secret` field even with `--redact`) or unredacted scanner output containing secrets or PII.

### Known findings and enforcement schedule

The findings below are point-in-time records from prior scans and must be refreshed before remediation or enforcement decisions. All are currently report-only with owner review pending.

| Area | Known findings | Follow-up |
|---|---|---|
| Local Python (`pip-audit`) | `filelock==4.2.4` (30 records; fixes include 4.3.0/4.2.12), `orjson==3.13.0` (4 records; no fix supplied), `setuptools==78.1.0` (3 records; fixes 78.1.1/83.0.0/84.1.0). Cloud and CI-tooling environments had no findings in the recorded baseline. | Confirm dependency edges, compatibility, and owner approval. |
| Dashboard (`npm audit`) | 5 package records: `react-router-dom`, `react-router`, `vite`, `source-map-js`, `esbuild` (3 High / 2 Moderate). | Distinguish production/router exposure from build-time tooling; some fixes require major upgrades. |
| Website (`npm audit`) | `next@16.3.8` and `cross-spawn@7.0.6` (Critical); `zod@4.6.5` (High); `minimatch` and TypeScript ESLint packages (Moderate). | Highest-priority owner triage; refresh advisory IDs and exact fixes. |
| Container images (`Trivy`) | Local image: 289 records (0 Critical, 59 High); cloud image: 254 records (0 Critical, 56 High). Most Debian records had no fix in the scan; Python records had fixes. | Re-scan the exact candidate image; review fixed High records first. Do not combine with `pip-audit` counts. |
| Static analysis (`Bandit`) | `B310` URL open in `local-backend/app/cloud_sync.py`; `B314`/`B405` XML parser in `.github/scripts/external_test_report.py`; `B324` SHA-1 eval deduplication key; baseline about 1,339 findings, mostly Low/test findings. | Review reachability per finding; choose hardened XML parser before external testing; keep SHA-1 use non-security-explicit. |
| Dockerfile (`Hadolint`) | `DL3013` unpinned Torch install in `local-backend/Dockerfile`; cloud Dockerfile clean. | Pin after CPU/GPU and model compatibility approval. |
| Secrets (`Gitleaks`) | 0 residual findings on the configured local history scan; working-tree baseline had 9 reviewed synthetic/public/lexical matches (not confirmed credentials). | Keep allowlists narrow; host a fresh full-history run after branch changes. |

Dated enforcement plan (not yet implemented; requires reviewed changes):

| Effective date | Scope | Enforcement rule | Required before the date |
|---|---|---|---|
| **2027-01-15** | `pip-audit` / `npm audit` | Block new Critical/High advisories with a fix in production/runtime dependencies or lockfiles; approved baseline findings stay report-only. | Record a baseline keyed by component/ecosystem/package/advisory/installed version; add baseline-vs-current classification and tests. |
| **2027-01-15** | Trivy image scans | Block new Critical/High vulnerability records with a fixed version; baseline and unfixed findings stay report-only. | Record per-image baseline keyed by package/advisory/fixed version; preserve exact image identity, DB update, and fail-closed errors. |
| **2027-02-15** | Bandit | Block new High-severity, High-confidence findings after reachability review; existing baseline and explicit narrow exceptions stay report-only. | Record fingerprint baseline, diffing logic, owner/expiry records for existing High findings. |
| **2027-02-15** | Hadolint | Block new Dockerfile warnings/errors beyond the recorded baseline. | Record Dockerfile/rule baseline and nonzero exit for new findings; keep invalid/empty-output rejection. |

Review checkpoints are **2027-01-08** and **2027-02-08**. If a date slips, record the reason, accountable owner, and new date in a reviewed change before the effective date. Incomplete scanner execution remains blocking regardless of enforcement phase.

## Run locally

Fast CI uses Python 3.12, Node 24 LTS, and Ubuntu; local OS/runtime differences can affect reproduction. Run commands from the repository root unless noted.

### Python tests

Install the Fast CI local-backend environment from the repository root:

```sh
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt -r local-backend/requirements-ocr.txt
# Required for the real-engine visual tests (`ocr_native`):
python scripts/fetch_model.py --name face-yunet
python scripts/fetch_model.py --verify
```

Fast selections:

```sh
(cd local-backend && DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
  python -m pytest -q --strict-markers -m "not postgres and not ocr_native")

(cd cloud-backend && python -m pip install -r requirements.txt && \
  python -m pytest -q --strict-markers -m "not postgres")
```

The Fast local selection is expected to execute the 166 deterministic OCR/visual testcases and deselect all 5 `ocr_native` tests. Native OCR tests also need Tesseract with `eng`/`ara` and `DejaVuSans.ttf`; Integration CI's `ocr-integration` job provisions those and runs the 5 native tests with `-m "ocr_native and not postgres"`.

Integration selections:

```sh
(cd local-backend && DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
  python -m pytest -q --strict-markers -m "postgres or integration or contract")

# After starting a disposable, empty PostgreSQL 16 database:
(cd cloud-backend && \
  TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test \
  python -m pytest -q --strict-markers \
  -m "postgres or integration or contract" --junitxml=integration-results.xml)
```

The cloud integration command is only part of the job: CI also verifies the exact JUnit testcase, fresh/repeated migrations, schema consistency, and API readiness. Never point test commands at production or shared data. `scripts/run_all_tests.sh` is a broad local helper, not CI-equivalent (it does not use these marker expressions or set PostgreSQL).

### JavaScript projects

```sh
(cd extension && npm ci && npm test && npm run lint)
(cd dashboard && npm ci && npm run typecheck && npm run build)
(cd website && npm ci && npm run typecheck && npm run lint && npm run build)
```

CI also runs `npm audit` through the reporting wrapper; service failures block while valid findings are report-only.

### Quality and security checks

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

Actionlint, Gitleaks, Hadolint, and Trivy are downloaded by the workflows at the pinned versions with checksum verification. To reproduce their behavior, use the same pinned binary, checksum check, target, and reporter. Gitleaks must scan full fetched history with `--redact`; Trivy needs the online database and exact built-image identity. The container reporter tests optionally use a real Trivy binary via `TRIVY_BINARY`; the compatibility test is skipped without it.

### Container builds

```sh
docker buildx build --load --progress=plain \
  --tag doppel-local-ci:validation -f local-backend/Dockerfile .
docker buildx build --load --progress=plain \
  --tag doppel-cloud-ci:validation -f cloud-backend/Dockerfile .
```

These builds can take substantial time/disk, especially the local CPU-Torch image, and are not needed for every change. Integration CI scans the built images before disposable runtime checks and never pushes them.

## Troubleshooting

Start with the failed run, attempt, full source SHA, target branch, job, first failing step, and sanitized logs. Never post secrets, real PII, raw Gitleaks reports, or unredacted scanner output.

| Symptom | What to do |
|---|---|
| Required aggregate check fails | Inspect the first failed upstream job; fix it and wait for a fresh successful run. Missing, skipped, cancelled, superseded, malformed, or failed upstream jobs fail the gate by design. Do not bypass or rename checks. |
| Gitleaks finding | Use only the sanitized rule/path/line/commit/fingerprint metadata from the step summary. Compare with the exact source/history. Never print or attach the raw JSON report. If a real credential is suspected, notify the owner and assess rotation/revocation. Do not add broad rule/path exclusions or merge-SHA allowlists. |
| Scanner install/checksum/network/advisory/DB failure | Collect URL/asset, pinned version, checksum output, network/service error, runner details, and whether the version probe ran. Retry only after diagnosing transient service issues. Empty/stale cache, unpinned substitutes, or missing scanners are not clean scans. |
| Trivy CLI or DB error | The version probe takes only `--version`; flags such as `--cache-dir` and `--db-repository` follow `trivy image`. Record version, sanitized command, DB/cache/network state. DB updates are mandatory; never add `--skip-update`. |
| PostgreSQL/JUnit/migration failure | Check service/container status, health checks, port/network, and logs. Confirm an empty disposable database and synthetic credentials. JUnit must contain exactly one successful, unskipped `test_postgres_end_to_end`. Verify dynamic Alembic heads, schema vs models, and repeat-upgrade stability instead of hardcoding a head. |
| API readiness failure | Capture bounded startup logs, health status/service identity, port, and environment flags. Optional model/agent/cloud features should be disabled for smoke tests. Keep `/health` identity checks; process-alive alone is not success. |
| Container build/runtime failure | Confirm root build context, CPU-Torch local index, separate cloud requirements, no image push, network/service names using `GITHUB_RUN_ID`, and cleanup. Do not inject credentials or change dependency scope to pass the build. |
| Website production build failure | Capture the first `npm run build` error, Node/npm versions, page/commit, and available cache metadata. Website fonts are self-hosted with `next/font/local` under `website/src/app/fonts/`; do not reintroduce build-time `next/font/google` fetches. Keep `next build` mandatory; do not silently switch bundlers, add retries, or suppress errors. |
| Missing/incorrect required check or testing gate skip | Check trigger filters, workflow enabled state, job labels, run/attempt, and aggregate `needs`. Confirm Testing gate exit code 5 only means no `model`/`eval` tests are registered yet; other errors must fail. A skipped/cancelled required check is not a pass. For queued merges, inspect the `merge_group` run separately from the PR run; Fast CI and Integration CI both declare `merge_group`. |
| Branch protection behavior | Inspect effective repository and inherited organization rulesets plus check-provider identity. Do not infer protection state from YAML or a successful run. See [Branch protection](#branch-protection). |

## Branch protection

Verified against the public GitHub API on 2026-12-22. The repository ruleset `development` (ID `28814765`, enforcement `active`) targets the default branch `development`. No repository ruleset currently applies to `testing` or `main`. Inherited organization rulesets could not be enumerated without authentication and still require an owner check.

Active `development` rules:

- Block force pushes (`non_fast_forward`) and branch deletion, and require linear history.
- Require pull requests: at least 1 approving review, code-owner review, approval of the most recent push, resolution of all review threads, and extra approval for unattributed changes. Merge, squash, and rebase methods are allowed by the rule, but linear history effectively requires squash or rebase.
- Require error-free `code_quality` results and Copilot code review.
- Enable a merge queue (`REBASE`, `ALLGREEN`, up to 5 entries, 5-minute minimum wait). Fast CI and Integration CI declare `merge_group`, so both workflows run for queued entries.
- **No required status checks rule is configured.** `required-checks` and `integration-required` are not yet enforced as required checks by the ruleset.

Remaining GitHub-side rollout (repository owner):

| Branch | Required aggregate checks to add | Approvals |
|---|---|---|
| `development` | `required-checks` (add to active ruleset) | 1 (already enforced) |
| `testing` | `required-checks`, `integration-required` | 1 |
| `main` | `required-checks`, `integration-required` | 2, subject to owner capacity |

1. Inspect **Settings → Rules → Rulesets** (including inherited organization rulesets) and **Settings → Branches** before changing settings. Recent Fast CI check runs report through the `github-actions` app; verify the check provider and exact labels again before binding required status checks.
2. Add only the aggregate labels above to required status checks, not individual upstream jobs, Testing gate, or unvalidated checks. Owner decides strict up-to-date checks, stale-approval dismissal, administrator enforcement, and bypass actors.
3. Replace the placeholder handles in `.github/CODEOWNERS` with real users or teams. The active ruleset enables code-owner review, so placeholders cannot provide the intended ownership enforcement.
4. If adding rulesets to `testing` or `main`, create one exact-branch rule per branch and confirm the effective rules. Avoid changing a branch with active validation PRs if it would block unrelated work.
5. Verify with an ordinary PR that insufficient approvals, unresolved conversations, failed or missing aggregate checks, and merge-queue failures block merge. Do not manufacture failures on protected branches or use bypass for testing.
6. Rollback requires owner approval and an authorized operator. Fix the mistaken target/check/app binding or temporarily disable only the affected rule or check; do not remove unrelated organization rules. Record the decision and before/after settings, then re-enable after verification. Never use force-push, branch deletion, check bypass, or merging a failing PR as rollback.

## Current status and limits

- Hosted workflow-status validation: Fast CI passed all eight jobs, including `required-checks`, on `2f148d8` (run `50934858622`, 2026-12-22). Earlier, Fast CI #16, Integration CI #4, and Testing gate #4 passed at source `e6d7a2f`; Fast CI #18 passed the website job and `required-checks` on `1f4d359`; Integration CI last passed on `1166d0d` (2026-12-16). Raw hosted logs returned HTTP 403, so exact counts, scanner summaries, cache hits, and printed image IDs were not independently verified. Later branch changes (merge-queue triggers, self-hosted website fonts, branch-protection/current-status corrections, CI-script hardening, and the F3 OCR `ocr-multimodal`/`ocr-integration` jobs) plus the latest F3 image/visual PII alignment (direct stdin/stdout `TesseractEngine`, no `pytesseract`, `opencv-python-headless`, pinned `face-yunet` fetch/verify, 166 deterministic/5 native verifier inventories, and updated fixture suites) are locally validated only until a fresh hosted run is recorded.
- The website production build failed in Fast CI #15/#17 and on `63ee9de` (run `50940092815`) and passed in #16/#18, `77781ef`, and `2f148d8` without website source changes. The site now self-hosts its fonts with `next/font/local` in `website/src/app/fonts/`, removing the build-time Google Fonts network dependency; hosted revalidation is pending.
- Repository ruleset `development` is active with the rules in [Branch protection](#branch-protection), but no required status checks rule is configured yet, so aggregate gates are not enforced by GitHub. No repository ruleset covers `testing` or `main`, and inherited organization rulesets are unverified.
- Testing gate remains a placeholder, not comprehensive Deep Testing or a completed red-team gate.
- External testing is not activated: no external repository, revision, authentication, command, or result contract is configured. The dormant `.github/scripts/external_test_report.py` is reserved for fail-closed JUnit verification; activation requires owner-approved repository/command/acceptance/security/artifact inputs, and the job must not join `integration-required` until a real hosted validation passes.
- Known vulnerability/static-analysis findings remain report-only; remediation, enforcement phases, production GPU support, migration safety for existing customer data, release automation, and deployment remain pending.
- Owner follow-ups: replace `.github/CODEOWNERS` placeholders with real handles; add required aggregate status checks to the active ruleset and decide rulesets for `testing`/`main`; decide Ruff format/mypy enforcement policy; confirm website build stability on hosted CI after the self-hosted-font change.
