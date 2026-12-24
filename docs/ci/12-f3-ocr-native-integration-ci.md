# 12 — F3 OCR Native Integration CI

> **Historical record (2026-12-20, OCR-CI-05).** Sections below document the original native OCR job (1 mandatory native test, `pytesseract` wrapper preflight, 8 preflight checks, 114-package audit snapshot). The F3 feature commits and follow-up CI alignment superseded those details; see the amendment below and `docs/ci/README.md` for current behavior.

## Amendment — F3 visual PII and direct-engine alignment (2026-12-24)

- **Python dependencies and imports:** `ocr-integration` installs `local-backend/requirements-ocr.txt` (`Pillow`, `numpy`, `opencv-python-headless`; no `pytesseract`) and verifies imports `PIL`, `numpy`, `pymupdf`, `pytest`, and `cv2`.
- **Runtime preflight:** `ocr_runtime_preflight.py` now has 7 checks: `tesseract_executable`, `tesseract_version_policy`, `english_language_data`, `arabic_language_data`, `required_font`, `engine_initialization`, and `ocr_execution_both_languages`. It validates the production `TesseractEngine`'s direct `cmd`, version, `langs="eng+ara"`, and availability; it neither imports `pytesseract` nor includes it in the package summary (which records `opencv-python-headless` instead). Fixture coverage remains 13 tests (wrapper cases removed; direct-command-missing and engine-version-mismatch cases added).
- **Face model provisioning:** after the smoke checks and before native tests, the job runs `python scripts/fetch_model.py --name face-yunet` then `python scripts/fetch_model.py --verify`, enabling `test_real_tesseract_and_yunet_mask_a_rendered_card` to execute rather than skip. The pinned manifest entry is revision `48b10fa505aeb51fbd127fc60a5c660040e823b7`, sha256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`, destination `local-backend/models/face-yunet`.
- **Mandatory native inventory:** `-m "ocr_native and not postgres"` now collects 5 tests across three modules, and `REQUIRED_NATIVE_OCR_TESTS` requires all 5: `tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan`, `tests.test_ocr_pdf::test_real_tesseract_arabic_scan_end_to_end`, `tests.test_ocr_failclosed::test_real_tesseract_writes_nothing_to_the_temp_dir`, `tests.test_ocr_failclosed::test_real_tesseract_timeout_raises`, and `tests.test_multimodal::test_real_tesseract_and_yunet_mask_a_rendered_card`. Extra passing native tests remain accepted; any skip/failure/error/collection issue still fails closed. The native verifier fixtures remain 16 tests and now cover the five-test inventory.
- **Smoke and workflow details:** smoke fixtures remain 8 tests with production-engine invocation wording; preflight, smoke, native test, verifier, audit/classifier, manifest, upload, and five-job `integration-required` gate ordering are preserved. `ocr-integration` still runs on `ubuntu-24.04` and pins `TESSERACT_VERSION: "5.3.4"`.
- **Validation status:** updated fixture suites pass locally (`test_ocr_runtime_preflight.py`: 13; `test_ocr_runtime_smoke.py`: 8; combined runtime fixtures: 21; `test_ocr_native_test_report.py`: 16; `test_local_backend_test_report.py`: 17). The host workspace has no native Tesseract, Pillow, or OpenCV, so real-engine tests and the face-model download were not executed locally; the historical timings and 114-package audit snapshot below were not re-measured, and no hosted run is claimed.

- **Date:** 2026-12-20
- **Scope:** OCR-CI-05 only: native Tesseract provisioning and preflight, English/Arabic runtime smoke checks, mandatory native OCR test execution and fail-closed JUnit verification, dependency audit classification, artifacts, required-gate integration, local validation, performance review, and documentation.
- **Integration branch:** `ci/f3-ocr-integration`
- **Working tree:** OCR-CI-04 changes were the uncommitted starting state; this task adds only the files listed in Section 16. No commit or push was performed.
- **Implementation state:** complete locally; hosted GitHub Actions execution has not been performed.

## 1. Executive summary

Integration CI now has a dedicated `ocr-integration` job on `ubuntu-24.04` that installs the existing OCR Python extra in the required Python 3.12 order, installs `tesseract-ocr`, English and Arabic traineddata, and the DejaVu test font through Ubuntu 24.04 apt packages, and verifies the native runtime before any native test runs. The job pins the expected runtime version through `TESSERACT_VERSION: "5.3.4"`, and `.github/scripts/ocr_runtime_preflight.py` fails closed unless the executable, approved version policy, language data and hashes, font, `pytesseract` communication, production `create_engine("tesseract")` construction, and a synthetic English+Arabic OCR execution all pass.

The runtime smoke utility renders deterministic synthetic English and Arabic text, recognizes it through the production engine, normalizes deterministic bidi/diacritic/case differences, and reports counts and statuses only. The mandatory native test command is equivalent to `python -m pytest -q --strict-markers -m "ocr_native and not postgres" --junitxml=ocr-native-results.xml` from `local-backend`; `.github/scripts/ocr_native_test_report.py` validates the actual JUnit report against the mandatory inventory (`tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan`) and accepts future extra passing native tests while rejecting missing, skipped, failed, errored, duplicated, collection-error, cancelled, timed-out, or nonzero-exit results. Generic JUnit validation was extracted to `.github/scripts/junit_report_utils.py` and shared with the preserved Fast CI verifier.

The dependency audit reuses `dependency_report.py` with pinned `pip-audit==2.9.0` under the existing report-only policy and adds metadata-only JSON/classification outputs distinguishing inherited from OCR-introduced findings. The always-run artifact flow records a metadata-only availability manifest before uploading reports, so missing reports are explicit without masking failures. `integration-required` now requires all five Integration jobs. `code-quality` runs the new fixture suites alongside existing fixtures.

Exact Tesseract 5.3.4 was validated locally inside an `ubuntu:24.04` container (5.3.4-1build5, Leptonica 1.82.0, expected package hashes and font); the previously validated 5.5.0 fallback was also validated on the host. Native tests passed under both. All local A–L validation stages passed. No hosted run has occurred yet.

## 2. Branch integrity

| Item | Observed value |
| --- | --- |
| Active branch before and after changes | `ci/f3-ocr-integration` |
| Local HEAD | `e45fd069bc84801d0bb9b1afa9023a5ba5a43a13` (`ci: verify deterministic OCR tests in Fast CI`) |
| CI/CD optimization ancestor | `1166d0d49bc6c4b6b9cc65e8b59afe79e3f67f35` — ancestor confirmed |
| F3 OCR source ancestor | `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c` — ancestor confirmed |
| Integration merge | `9ee6b4c47d206719fd3f59d56adffd1a9ae291d6` — ancestor confirmed |
| Branches `development`, `ci/cd-optimization`, `feat/f3-ocr-engine-selection` | Not modified; branch list preserved |
| OCR-CI-04 uncommitted work | Preserved and extended; no reset, rebase, checkout of other branches, commit, or push |
| Reports 09, 10, 11 | Unchanged |

The branch was not recreated or reset. All changes remain uncommitted or untracked on `ci/f3-ocr-integration`.

## 3. Existing Integration CI baseline

Before this change, `.github/workflows/integration.yml` had four mandatory jobs plus its gate:

| Job | Purpose | Baseline behavior preserved |
| --- | --- | --- |
| `local-integration` | Local backend pytest with PostgreSQL service | Unchanged byte-for-byte in parsed YAML |
| `cloud-integration` | Cloud backend pytest with PostgreSQL service | Unchanged |
| `local-container` | Local 24.04 container readiness | Unchanged |
| `cloud-container` | Cloud container readiness | Unchanged |
| `integration-required` | Fail-closed aggregation gate | Extended from four jobs to five |

The workflow triggers (`push` to `development`/`testing`/`main`, `pull_request` to `testing`/`main`, `workflow_dispatch`), concurrency, `contents: read` permissions, Python `3.12`, and `TRIVY_VERSION: "0.77.0"` were preserved. Existing Integration jobs used `ubuntu-latest`, 30-minute timeouts, and no native Tesseract or OCR runtime preflight. Fast CI and `testing-gate.yml` were not part of the new runtime path; `testing-gate.yml` is unchanged and Fast CI only gains fixture steps in `code-quality`.

## 4. Updated job architecture

The new `ocr-integration` job is independent of the four existing Integration jobs so their behavior and runtime are unchanged. It runs on `ubuntu-24.04`, has a 30-minute timeout, declares the same pip cache paths plus `local-backend/requirements.txt`, `local-backend/requirements-ocr.txt`, `.github/requirements-ci.txt`, and `packages/dlp_core/pyproject.toml`, and performs these steps in order:

1. Checkout and Python 3.12 setup with pip cache.
2. Upgrade pip, install CPU-only Torch from `https://download.pytorch.org/whl/cpu`, and install root `requirements.txt`.
3. Snapshot baseline packages, install `local-backend/requirements-ocr.txt`, snapshot resolved packages, and run `python -m pip check`.
4. Verify imports of `PIL`, `numpy`, `pymupdf`, `pytest`, and `pytesseract`.
5. Install pinned `pip-audit==2.9.0` and snapshot final packages.
6. Run the report-only dependency audit and classify inherited versus OCR-introduced findings.
7. Install native packages with `apt-get install -y --no-install-recommends`: `tesseract-ocr`, `tesseract-ocr-eng`, `tesseract-ocr-ara`, `fonts-dejavu-core`.
8. Run native runtime preflight with expected version `"$TESSERACT_VERSION"` and write `ocr-runtime-summary.json`.
9. Run English/Arabic synthetic smoke checks and write `ocr-smoke-summary.json`.
10. Run mandatory native OCR pytest with JUnit output, capturing its exit code while re-exiting with the same status.
11. Always run the native JUnit verifier, passing `--cancelled` when the pytest step outcome is `cancelled`.
12. Always record the metadata-only artifact availability manifest.
13. Always upload `ocr-integration-reports` with the repository-pinned `actions/upload-artifact` v7 action (`cf430e030ddbb5b0abf93d22962f4752f3646cd9`) and `if-no-files-found: ignore`.

`integration-required` retains `if: always()` and now lists `local-integration`, `cloud-integration`, `local-container`, `cloud-container`, and `ocr-integration` in `needs`. Its script rejects missing, null, malformed, failed, cancelled, or skipped results for any of the five jobs.

No benchmark engine (PaddleOCR/PaddlePaddle/RapidOCR/docTR/OnnxTR), MLflow, model download, Dockerfile change, production requirement, default `DLP_OCR_ENABLED` change, or OCR application/detection/redaction change was introduced.

## 5. Python dependency configuration

The job uses Python 3.12 and the required installation order without changing requirements files:

```sh
python -m pip install --upgrade pip
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
python -m pip freeze --all > ocr-python-baseline.txt
python -m pip install -r local-backend/requirements-ocr.txt
python -m pip freeze --all > ocr-python-resolved.txt
python -m pip check
# import verification: PIL, numpy, pymupdf, pytest, pytesseract
python -m pip install pip-audit==2.9.0
python -m pip freeze --all > ocr-python-final.txt
```

The OCR extra declares `pytesseract>=0.3.13`, `Pillow>=10.1`, and `numpy>=1.26` and was installed as declared. In the fresh local environment it added only `Pillow==13.0.0` and `pytesseract==0.3.13`; `numpy==2.5.5` was already present. The final environment had 114 resolved distributions with pip 26.3.1 and `torch==2.16.0+cpu`. Baseline snapshot files contained 96 named distributions plus one editable `dlp_core` line that the classifier intentionally ignores; after the OCR extra there were 98 named distributions plus the editable line; the final audit environment had 114 named distributions plus the editable line. `DLP_OCR_ENABLED` is not set in the workflow; native preflight and tests exercise the production engine explicitly.

## 6. Native runtime installation

The workflow provisions the native runtime from Ubuntu 24.04 packages using `sudo apt-get update` followed by:

```sh
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara fonts-dejavu-core
```

Local provisioning was reproduced in a disposable `ubuntu:24.04` container (Ubuntu 24.04.5 LTS, x86_64) mounting the repository and fresh Python 3.12.15 environment read-only:

| Package | Version observed | Source |
| --- | --- | --- |
| `tesseract-ocr` | `5.3.4-1build5` | Ubuntu noble/universe apt |
| `libtesseract5` | `5.3.4-1build5` | Ubuntu noble/universe apt |
| `liblept5` | `1.82.0-3build4` | Ubuntu noble/universe apt |
| `tesseract-ocr-eng` | `1:4.1.0-2` | Ubuntu noble/universe apt |
| `tesseract-ocr-ara` | `1:4.1.0-2` | Ubuntu noble/universe apt |
| `tesseract-ocr-osd` | `1:4.1.0-2` | Ubuntu noble/universe apt (dependency) |
| `fonts-dejavu-core` | `2.37-8` | Ubuntu noble/main apt |

`tesseract --version` reported Tesseract `5.3.4` with `leptonica-1.82.0`; `tesseract --list-langs` reported `ara`, `eng`, and `osd` from `/usr/share/tesseract-ocr/5/tessdata/`. The traineddata SHA-256 values were:

- `eng.traineddata`: `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` (4,113,088 bytes)
- `ara.traineddata`: `e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729` (1,432,056 bytes)

The required font resolved to `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`. Preflight verified all eight checks (`tesseract_executable`, `tesseract_version_policy`, `english_language_data`, `arabic_language_data`, `pytesseract_communication`, `required_font`, `engine_initialization`, `ocr_execution_both_languages`) and wrote a metadata-only runtime summary containing runner OS/architecture, package source/versions, Tesseract/Leptonica versions, traineddata paths/sizes/hashes, font path, Python/package versions, wrapper/engine metadata, and synthetic execution counts. It writes no raw OCR output or document content. Preflight does not silently accept arbitrary versions: the expected policy must be approved and observed `tesseract --version` and `pytesseract.get_tesseract_version()` must equal the expected value.

## 7. Tesseract version decision

Tesseract `5.3.4` is selected and pinned for the `ocr-integration` job on `ubuntu-24.04`. Noble's official archive reliably provides `5.3.4-1build5`, and this was verified locally in the container with package hashes and real English/Arabic OCR execution. Preflight's approved policy permits only `5.3.4` and the previously validated fallback `5.5.0`; the workflow sets `TESSERACT_VERSION: "5.3.4"`. The host Ubuntu 26.04 apt archive offered 5.5.0, so the preserved user-space 5.5.0 runtime (Leptonica 1.86.0) was re-validated as the fallback path (preflight, smoke, native pytest and verifier all passed; native JUnit summary matched the mandatory test). A future runner version change to 5.5.0 requires an explicit approved policy/version update and will still pass the same preflight contract; any other version fails closed.

The `ubuntu-24.04` runner selection is a deliberate version-control choice; using a floating `ubuntu-latest` would risk an unapproved Tesseract version. Package patch versions are still taken from the Ubuntu archive at run time; if the distribution version changes, preflight's exact version policy remains strict and requires review rather than silent acceptance.

## 8. English and Arabic runtime verification

`.github/scripts/ocr_runtime_smoke.py` uses the required `DejaVuSans.ttf` font to render deterministic, non-sensitive synthetic text:

- English: `Doppel OCR runtime smoke check`
- Arabic: `مرحبا بالعالم`

Each image is passed through the production `create_engine("tesseract")` wrapper for the corresponding language. Text normalization applies Unicode NFKC, whitespace collapse, case folding, removal of invisible bidi/format characters and Arabic diacritics/tatweel, and deterministic Arabic alef/yeh normalization; expected tokens are matched against normalized recognized tokens. Diagnostics contain only counts, booleans, engine metadata, and the required font path; raw OCR output is not written to the summary. Both languages passed with Tesseract 5.3.4 (English 5/5 expected tokens, Arabic 2/2 expected tokens) and with the 5.5.0 fallback. The smoke checks verify synthetic runtime function only; they make no claim about end-to-end Arabic PII detection or redaction behavior, which remains owned by the OCR application tests.

## 9. Native test execution contract

The workflow runs, from `local-backend` with `DLP_VAULT_PERSIST=false` and `DLP_FILE_STRICT=false`:

```sh
python -m pytest -q --strict-markers \
  -m "ocr_native and not postgres" \
  --junitxml=ocr-native-results.xml
```

The selector collected exactly `1/774` tests (`773 deselected`) locally. The actual JUnit testcase was `classname="tests.test_ocr_pdf" name="test_real_tesseract_masks_a_rendered_scan"`, corresponding to the mandatory pytest identifier `tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan`. The 5.3.4 container run reported `1 passed, 773 deselected in 4.99s` (6.879 s wall including interpreter startup); the 5.5.0 host run reported `1 passed, 773 deselected in 11.68s` (13.252 s wall).

`.github/scripts/ocr_native_test_report.py` uses the shared `.github/scripts/junit_report_utils.py` and rejects:

- missing, malformed, zero-testcase, unexpected-root, or inconsistent-counter JUnit reports;
- missing/skipped/failed/errored mandatory native tests, collection errors, module-level collection skips, unexpected skipped extra native tests, duplicate testcase identifiers, and ambiguous parameterized identifiers;
- nonzero pytest exit, `--cancelled`, and `--timed-out` execution states.

It accepts extra passing native tests so future regression tests can be added safely, while maintaining an explicit `REQUIRED_NATIVE_OCR_TESTS` inventory for the mandatory test. On success it emits a JSON summary with expected/collected/executed/mandatory counts and writes a concise step summary; on failure it writes a failure summary and exits 1. Its 16 synthetic fixtures cover the required negative and positive paths. Fast CI's verifier was refactored to share the generic JUnit logic without changing its deterministic OCR inventory or behavior.

## 10. Required-gate integration

`.github/scripts/integration_gate.py` now expects five jobs, including `ocr-integration`. `integration-required` has `if: always()` and `needs: [local-integration, cloud-integration, local-container, cloud-container, ocr-integration]`. The gate accepts only `{"result": "success"}` for every expected job; missing jobs, missing/null/malformed result values, malformed `NEEDS_JSON`, and `failure`/`cancelled`/`skipped` results for any job are rejected.

`test_integration_gate.py` was expanded with OCR-specific fixtures (success, failure, cancelled, skipped, missing job, missing result, malformed result, null result) and existing job fixtures remain covered. Local CLI fixtures confirmed all-success exit 0 and all seven failure scenarios exit 1 with explicit diagnostics.

## 11. Security audit coverage

The `ocr-integration` job runs the existing reporter with pinned `pip-audit==2.9.0`:

```sh
python .github/scripts/dependency_report.py pip-audit \
  --component local-backend-ocr \
  --path "$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
  --timeout 300 \
  --json-report ocr-dependency-findings.json
```

`dependency_report.py` gained an optional `--json-report` output; its existing stdout summary, exit behavior, report-only findings policy, and blocking scanner-failure behavior are unchanged. `.github/scripts/ocr_dependency_audit_summary.py` combines the findings JSON with baseline, OCR-resolved, and final package snapshots to classify each finding as `inherited`, `ocr-introduced`, or `other`, appends a metadata-only classification block to `ocr-dependency-audit.txt`, and writes `ocr-dependency-classification.json`. It never suppresses findings or upgrades dependencies.

Local result against the audited 114-package environment: reporter exit 0; one finding, `setuptools==78.1.0`, classified **inherited**, with advisories `GHSA-xmj3-9gf7-h52w`, `PYSEC-2025-49`, and `PYSEC-2026-3447`; `Pillow 13.0.0` and `pytesseract 0.3.13` had no findings; no findings were classified `ocr-introduced` or `other`. The policy statement records report-only mode, scanner failures blocking, no suppressions, and no upgrades. This is Python dependency audit coverage only: no claim is made that native Tesseract packages, OS libraries, container images, or traineddata were vulnerability-scanned. Native/container scanning remains deferred to OCR-CI-06.

## 12. Artifact and failure reporting

The job uploads one `ocr-integration-reports` artifact with `if: always()` containing:

- `ocr-runtime-summary.json`
- `ocr-smoke-summary.json`
- `ocr-dependency-audit.txt`
- `ocr-dependency-findings.json`
- `ocr-dependency-classification.json`
- `ocr-python-baseline.txt`, `ocr-python-resolved.txt`, `ocr-python-final.txt`
- `ocr-artifact-manifest.json`
- `local-backend/ocr-native-results.xml`
- `local-backend/ocr-native-summary.json`

The verifier always runs after the native test step and receives the pytest exit status and outcome; the `--cancelled` flag is passed when the pytest step outcome is `cancelled`, so missing or cancelled execution cannot pass silently. Because the verifier, manifest, and upload steps are ordered after the test step and the verifier fails closed, an upload cannot turn a failed job into a success; the upload step's success never masks a prior failure.

`ocr_artifact_manifest.py` runs under `if: always()` before upload. It records only metadata (relative path, existence, size, SHA-256) for the expected report paths, plus explicit missing counts/paths in `ocr-artifact-manifest.json` and the workflow step summary. Missing artifacts caused by an earlier failure are therefore reported accurately even with the repository's convention `if-no-files-found: ignore`. The upload list contains reports and metadata snapshots only; raw documents, input images, raw OCR output, PII, and vault contents are never produced for or included in these artifacts. The metadata-only fixture suite covers all-present, missing-artifact reporting, CLI step summary, and unwritable-manifest failure behavior.

## 13. Actual local validation evidence

Local validation used a fresh Python 3.12.15 environment at `/home/rawda-yassin/.cache/ocr-ci-05/ocr-integration-local` (independent of repository `.venv`), plus a disposable `ubuntu:24.04` container for exact Tesseract 5.3.4 runtime validation. Host OS is Ubuntu 26.04.1 x86_64; container is Ubuntu 24.04.5 x86_64 (host kernel 7.0.0-48-generic). The host has no `tesseract` on `PATH`; the host's 5.5.0 user-space runtime at `~/.cache/ocr-ci-03/tesseract-root` was used only for the fallback validation.

| Stage | Exact command / setup | Result |
| --- | --- | --- |
| A — Dependency install and `pip check` | Fresh venv; `python -m pip install --upgrade pip`; `pip install torch --index-url https://download.pytorch.org/whl/cpu`; `pip install -r requirements.txt`; `pip install -r local-backend/requirements-ocr.txt`; `python -m pip check`; import check; `python -m pip install pip-audit==2.9.0` | All passed. `pip check`: `No broken requirements found.`; imports: `PIL, numpy, pymupdf, pytest, pytesseract`; 114 resolved distributions; no native Tesseract on host PATH. |
| B — Native provisioning and preflight | In `ubuntu:24.04` container: `apt-get update`; `apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara fonts-dejavu-core`; `python .github/scripts/ocr_runtime_preflight.py --expected-tesseract-version 5.3.4 --package-source "Ubuntu 24.04 official archive via apt-get" --summary ocr-runtime-summary.json` | Preflight exit 0; 8/8 checks true; Tesseract 5.3.4, Leptonica 1.82.0; expected traineddata hashes and DejaVu font path; summary metadata-only. |
| C — English and Arabic smoke checks | `python .github/scripts/ocr_runtime_smoke.py --summary ocr-smoke-summary.json` | Exit 0; English 5/5 expected tokens; Arabic 2/2 expected tokens; counts-only summary; same utility passed with 5.5.0 fallback. |
| D — Native test collection and execution | From `local-backend` in container: `DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false python -m pytest -q --strict-markers -m "ocr_native and not postgres" --junitxml=ocr-native-results.xml` | `1 passed, 773 deselected in 4.99s`; exit 0; JUnit testcase `tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan`; 6.879 s wall. Fallback 5.5.0 run also passed. |
| E — JUnit verification | `python .github/scripts/ocr_native_test_report.py --junit ocr-native-results.xml --exit-code 0 --summary ocr-native-summary.json` | Exit 0; mandatory expected/collected/passed = 1/1/1; total testcases 1; failures/errors/skips 0; 0.073 s. |
| F — Runtime/report negative tests | New fixture suites plus CLI negative fixtures; see Section 14 | All 13 preflight, 8 smoke, 16 native-report, 4 manifest, 5 classification fixtures passed; 12 native-report CLI negative cases and 2 runtime CLI negative cases rejected as expected. |
| G — Fast CI verifier regression | `python .github/scripts/test_local_backend_test_report.py` and real Fast CI JUnit verification in Stage L | 17 fixtures passed; real 773-testcase report verified with 41/41 deterministic OCR passed and 1 native excluded. |
| H — Required-gate fixtures | `python .github/scripts/test_integration_gate.py` and CLI `integration_gate.py` fixtures with all-success, failure, cancelled, skipped, missing, missing-result, malformed-result, null-result, malformed JSON | All-success accepted (exit 0); all failure modes rejected (exit 1). |
| I — Existing CI utility tests | All 12 `.github/scripts/test_*.py` scripts run directly in fresh environment | All passed: container-security 20, dependency 14, external-test 15, integration-gate fixtures, local-backend 17, artifact-manifest 4, dependency-audit-summary 5, native-report 16, runtime-preflight 13, runtime-smoke 8, quality 8, static-security 11. |
| J — Workflow syntax and structure | Checksum-verified `actionlint 1.7.12` on `.github/workflows/*.yml`; PyYAML 6.x parse and structural assertions; `git diff --check`; `py_compile`; `ruff 0.17.7 check` on changed/new Python files | Actionlint exit 0; structural assertions all passed (six Integration jobs, 15 OCR steps, five-job gate, four unchanged Integration jobs, five added code-quality fixture steps, unchanged Fast CI required needs, unchanged testing-gate); Ruff `All checks passed!`; diff check and compile clean. |
| K — Security audit | `dependency_report.py pip-audit --component local-backend-ocr --path <site-packages> --timeout 300 --json-report ocr-dependency-findings.json` then `ocr_dependency_audit_summary.py` with baseline/resolved/final snapshots | Reporter exit 0 (report-only); 114 resolved, 1 inherited `setuptools==78.1.0` finding with 3 advisories, 0 OCR-introduced, OCR delta only Pillow and pytesseract; metadata-only classification artifacts written; no suppression/upgrade. |
| L — Fast CI workflow-equivalent regression | From `local-backend` in fresh OCR environment without native Tesseract: `DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false python -m pytest -q --strict-markers -m "not postgres and not ocr_native" --junitxml=fast-ci-results.xml`; then `local_backend_test_report.py --junit ... --exit-code 0 --summary ...` | `760 passed, 13 skipped, 1 deselected in 14.21s` (16.140 s wall); verifier exit 0; 41/41 deterministic OCR passed, 0 failed/errored/skipped; 1 native excluded (`tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan`); 773 total tests; 13 unrelated skipped. Native collector separately confirmed `1/774 tests collected (773 deselected)`. No native Tesseract in Fast CI workflow or default Docker image. |

Additional preservation checks: `.github/workflows/ci.yml` existing jobs other than the additive fixture steps in `code-quality` are identical to HEAD; Fast CI `required` needs are unchanged; `Dockerfile` files contain no Tesseract/traineddata/font apt installation; `doppel-local-backend:ci` has `tesseract=absent`, `tessdata=absent`, and `dejavu=absent`; `DLP_OCR_ENABLED` is not added to any workflow; reports 09–11 are unchanged. Local `git diff --check` is clean.

## 14. Negative-path validation

Required utility fixture coverage is implemented and exercised in `code-quality` and locally:

| Suite | Fixtures |
| --- | --- |
| `test_ocr_runtime_preflight.py` (13) | Valid runtime; unapproved expected version policy; missing executable; unsupported runtime version; missing English language data; missing Arabic language data; missing Arabic traineddata file; missing font; wrapper import failure; wrapper communication failure; engine initialization failure; engine execution failure; parse helpers. |
| `test_ocr_runtime_smoke.py` (8) | Valid English/Arabic smoke; failed English check; failed Arabic check; missing font; rendering failure; engine initialization failure; wrapper invocation failure; bidi/diacritics/case normalization. |
| `test_ocr_native_test_report.py` (16) | Successful report; extra passing native regression test accepted; missing report; malformed report; empty report; missing mandatory test; skipped mandatory test; failed mandatory test; collection error; duplicate identifiers; ambiguous identifier; nonzero exit; cancelled/timed out; module-level skip; unexpected skipped extra native test; inconsistent counters. |
| `test_ocr_artifact_manifest.py` (4) | All artifacts present with metadata; missing artifacts explicitly reported; CLI manifest/step summary; unwritable manifest failure. |
| `test_ocr_dependency_audit_summary.py` (5) | Snapshot/canonical names; inherited vs OCR-introduced distinction; clean audit; CLI output append; malformed findings rejected. |
| `test_integration_gate.py` | All-success accepted; malformed JSON; non-object; missing `ocr-integration`; failure/cancelled/skipped; missing/malformed/null result; existing cloud-container failure cases. |

CLI negative checks against the actual verifier also rejected missing report (exit 1, `native OCR JUnit report is missing`), malformed report, empty report, missing mandatory test, skipped mandatory test, failed mandatory test, collection error, duplicate identifiers, ambiguous identifier, nonzero exit, cancelled execution, and timed-out execution; a valid report exited 0. Runtime CLI negative checks rejected missing executable (`Tesseract executable was not found on PATH`) and version mismatch (5.5.0 observed against expected 5.3.4) in under half a second each.

## 15. Performance measurements

All measurements are local on Ubuntu 26.04 x86_64 (host) with Ubuntu 24.04.5 container for native 5.3.4 validation; pip wheel/advisory-service caches were warm for at least part of the run. Hosted GitHub Actions runner startup, checkout, cache save/restore, cold downloads, and artifact upload are not included.

| Stage | Observed local time / footprint |
| --- | ---: |
| Fresh venv creation (Python 3.12.15) | 3.862 s |
| `pip install --upgrade pip` (26.2.2 → 26.3.1) | 2.264 s |
| CPU-only Torch install (`torch==2.16.0+cpu`) | 43.832 s |
| Root `requirements.txt` install | 68.503 s |
| `local-backend/requirements-ocr.txt` install | 2.292 s |
| `python -m pip check` | 0.739 s |
| Mandatory imports check | 1.005 s |
| Pinned `pip-audit==2.9.0` install | 3.622 s |
| Fresh Python environment setup total (sum of measured stages) | 126.119 s (≈128 s wall from timestamps) |
| Native apt `apt-get update` (container, cold lists) | 11.987 s |
| Native apt `apt-get install` (container) | 18.287 s (31.1 MB archives; 91.4 MB additional disk; 65 packages) |
| Native installed footprint (dpkg Installed-Size sum) | 89,266 KiB ≈ 87.17 MiB |
| Native runtime preflight (5.3.4 container) | 0.763 s |
| English + Arabic smoke (5.3.4 container) | 0.703 s |
| Mandatory native pytest (5.3.4 container, wall / pytest reported) | 6.879 s / 4.99 s |
| Native JUnit verifier | 0.073 s |
| Dependency audit (initial / repeat run) | 12.411 s / 2.152 s |
| Dependency classification summary | 0.063 s |
| Artifact availability manifest | 0.090 s |
| Fast CI full selection (fresh OCR env, wall / pytest reported) | 16.140 s / 14.21 s |
| Fast CI verifier | 0.084 s |
| Fresh OCR venv disk footprint | ≈1.9 GiB (Torch dominates) |

Native packages and dependencies are absent from the default `doppel-local-backend:ci` image and from Fast CI workflow provisioning; no benchmark engine or MLflow package is installed in the OCR environment. Because exact 5.3.4 was validated in a local unprivileged user-mount container with apt lists initially empty, the apt times are indicative rather than a hosted-runner guarantee. The `ocr-integration` critical path sum excluding checkout, setup actions, and upload is roughly two minutes locally (Python setup dominates), well within the 30-minute timeout.

## 16. Changed files

| Path | Change |
| --- | --- |
| `.github/workflows/integration.yml` | Added `TESSERACT_VERSION: "5.3.4"`, dedicated `ocr-integration` job (Python setup/install/import/audit/classifier/native apt/preflight/smoke/native test/verifier/manifest/artifact upload), and five-job `integration-required` gate. Existing four jobs unchanged. |
| `.github/workflows/ci.yml` | Added five fixture steps to existing `code-quality` job for native preflight, smoke, native report verifier, dependency audit classifier, and artifact manifest. No other Fast CI job or gate changed. |
| `.github/scripts/junit_report_utils.py` | New shared fail-closed JUnit XML parsing/validation helpers and JSON summary writer. |
| `.github/scripts/local_backend_test_report.py` | Refactored to use shared JUnit utilities while preserving Fast CI behavior and inventory. |
| `.github/scripts/ocr_runtime_preflight.py` | New fail-closed 8-check native runtime preflight and metadata-only runtime summary. |
| `.github/scripts/ocr_runtime_smoke.py` | New synthetic English/Arabic rendering, production-engine recognition, normalization, counts-only smoke summary. |
| `.github/scripts/ocr_native_test_report.py` | New mandatory native OCR JUnit verifier with extensible inventory, cancellation/timeout/exit handling, JSON/step summary. |
| `.github/scripts/ocr_dependency_audit_summary.py` | New metadata-only inherited vs OCR-introduced dependency finding classifier. |
| `.github/scripts/ocr_artifact_manifest.py` | New metadata-only artifact availability manifest for always-run diagnostics. |
| `.github/scripts/dependency_report.py` | Added optional `--json-report` output; report-only policy and exit behavior preserved. |
| `.github/scripts/integration_gate.py` | Added `ocr-integration` to expected mandatory Integration jobs. |
| `.github/scripts/test_dependency_report.py` | Added 2 fixtures for optional JSON report and write failure (now 14 tests). |
| `.github/scripts/test_integration_gate.py` | Updated gate fixtures for five jobs and OCR-specific failure modes. |
| `.github/scripts/test_ocr_runtime_preflight.py` | New 13-test fixture suite. |
| `.github/scripts/test_ocr_runtime_smoke.py` | New 8-test fixture suite. |
| `.github/scripts/test_ocr_native_test_report.py` | New 16-test fixture suite. |
| `.github/scripts/test_ocr_dependency_audit_summary.py` | New 5-test fixture suite. |
| `.github/scripts/test_ocr_artifact_manifest.py` | New 4-test fixture suite. |
| `docs/ci/12-f3-ocr-native-integration-ci.md` | This report. |
| `docs/ci/README.md` | Added report 12 index row; prior entries preserved. |

## 17. Remaining limitations

- **Hosted execution pending:** no GitHub-hosted workflow was triggered. Runner image package versions, cache behavior, cold-download times, apt mirror availability, artifact upload permissions, and protection-gate behavior require an actual hosted `ocr-integration` run before claiming hosted success. The local 5.3.4 validation used an `ubuntu:24.04` container on an Ubuntu 26.04 host, not a GitHub-hosted runner.
- **Version policy strictness:** the workflow expects `5.3.4`; the `5.5.0` fallback is approved in code but requires a deliberate workflow expected-version change. If Ubuntu noble updates away from `5.3.4`, preflight will fail closed rather than silently accept the new version; the version policy then needs owner review and re-validation.
- **Python dependency bounds:** root and OCR requirements retain existing lower-bound ranges; resolved versions can move within those bounds. The audit remains report-only, with inherited `setuptools==78.1.0` advisories still open and unsuppressed.
- **Native/container scanning deferred:** this task audits Python dependencies only. Tesseract apt packages, OS shared libraries, Debian package advisories, traineddata provenance beyond hashes, and the eventual OCR container image are not vulnerability-scanned here; that belongs to OCR-CI-06.
- **Test inventory maintenance:** adding/renaming/parameterizing native OCR tests requires updating `REQUIRED_NATIVE_OCR_TESTS` (extra passing native tests remain accepted, but skipped/failing extra tests fail closed).
- **Artifact upload convention:** upload uses `if-no-files-found: ignore` to avoid masking earlier failures; missing expected reports are surfaced by the metadata-only manifest and step summary rather than by artifact upload failure.
- **No commit/push and no OCR-CI-06 start:** all work remains uncommitted on the working branch; header-only artifact/smoke diagnostics intentionally omit raw OCR text and document content.
- **Action pinning:** the job follows repository conventions by pinning `actions/checkout`, `actions/setup-python`, and `actions/upload-artifact` v7 to full commit SHAs.

## 18. Acceptance criteria for OCR-CI-06

OCR-CI-06 may begin only after OCR-CI-05 is reviewed and committed by the owner. Its acceptance criteria should include:

1. A hosted Integration CI run on the integration branch demonstrates all five mandatory jobs, including `ocr-integration` on `ubuntu-24.04`, pass the updated `integration-required` gate, with hosted artifacts containing the runtime summary, native JUnit, verification summary, dependency audit/classification, and availability manifest, and with no unexpected missing report.
2. The hosted run confirms Tesseract `5.3.4` (or an explicitly approved 5.5.0 policy change) passes preflight, English/Arabic smoke, and mandatory native JUnit execution with exit 0 and 1/1 mandatory native test passed.
3. Fast CI continues to exclude native OCR by marker selection, contains no native Tesseract install or benchmark engine, preserves its required-check gate and existing jobs, and continues to validate 41/41 deterministic OCR tests.
4. If OCR-CI-06 adds container/native security scanning, it must define the scan target and pinned scanner versions, run report-only without suppressions or upgrades unless explicitly approved, distinguish inherited versus OCR-introduced findings, fail closed on scanner execution/classification errors, and avoid claiming scan coverage until implemented and evidenced.
5. Any OCR container target or native runtime change remains limited to OCR-service scope, pins/validates Tesseract and traineddata/font requirements, preserves default-off `DLP_OCR_ENABLED`, does not change OCR detection/redaction behavior without separate feature-owner scope, and never uploads raw documents, images, OCR output, PII, or vault contents.
6. New utility and report scripts have synthetic positive/negative fixtures wired into `code-quality`, actionlint and YAML structural checks pass, docs report 13 (or the assigned next report) records exact local and hosted evidence, and controller stop instructions are respected without beginning later scopes.
