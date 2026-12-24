# 11 — F3 OCR Fast CI Integration

> **Historical record (2026-12-20, OCR-CI-04).** Sections below document the original pre-feature Fast CI change (41 deterministic cases, 1 native test, `pytesseract`, seven Fast CI jobs). The F3 feature commits and follow-up CI alignment superseded those counts, packages, and job list; see the amendment below and `docs/ci/README.md` for current behavior.

## Amendment — F3 image/visual PII alignment (2026-12-24)

- **Fast CI jobs:** eight mandatory jobs now feed `required-checks`: the existing seven plus `ocr-multimodal` (Tesseract eng+ara, OCR extra, pinned YuNet fetch/verify; runs the local suite with real engines and fails on OCR/visual skips).
- **Dependencies and imports:** `local-backend` installs `local-backend/requirements-ocr.txt` (`Pillow`, `numpy`, `opencv-python-headless`; no `pytesseract`), verifies imports `PIL`, `numpy`, `pymupdf`, `pytest`, and `cv2`, and keeps `-m "not postgres and not ocr_native"`.
- **Native marker coverage:** `ocr_native` now marks all 5 real-engine tests: `tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan`, `tests.test_ocr_pdf::test_real_tesseract_arabic_scan_end_to_end`, `tests.test_ocr_failclosed::test_real_tesseract_writes_nothing_to_the_temp_dir`, `tests.test_ocr_failclosed::test_real_tesseract_timeout_raises`, and `tests.test_multimodal::test_real_tesseract_and_yunet_mask_a_rendered_card`.
- **Deterministic verifier inventory:** `.github/scripts/local_backend_test_report.py` requires 166 deterministic OCR/visual testcases across `tests.test_ocr_scaffold` (10), `tests.test_ocr_pdf` (31), `tests.test_ocr_failclosed` (43), `tests.test_multimodal` (45), `tests.test_ooxml_and_images` (23), and `tests.test_visual_types` (14). Parameterized `test_digit_guard` remains 7 cases; `test_text_encoding_and_line_endings_preserved` is 3; `test_uninspectable_parts_block_by_default_and_warn_when_configured` is 3; `test_invalid_visual_regions_are_rejected` is 6; `test_invalid_ocr_words_are_rejected` is 5. `NATIVE_OCR_TESTS` lists all 5 excluded native tests, and the two stale scaffold names now match `test_image_handler_is_registered_and_refuses_when_the_flag_is_off` and `test_flag_on_without_an_ocr_engine_fails_closed`.
- **Direct engine / face model:** the production `TesseractEngine` calls Tesseract over stdin/stdout with no `pytesseract` dependency; `ocr-multimodal` fetches and sha256-verifies the pinned `face-yunet` model from `scripts/models.json` before tests. `local-backend` still does not install native Tesseract or models and excludes all `ocr_native` tests.
- **Validation status:** updated fixtures pass locally (`test_local_backend_test_report.py`: 17 tests; `test_ocr_native_test_report.py`: 16; `test_ocr_runtime_preflight.py`: 13; `test_ocr_runtime_smoke.py`: 8; combined runtime fixtures: 21). The host workspace has no native Tesseract, Pillow, or OpenCV, so real-engine tests were not executed locally and no fresh hosted run is claimed. Historical timing/count sections below were not re-measured.

- **Date:** 2026-12-20
- **Scope:** OCR-CI-04 only: deterministic OCR Python dependency installation, cache coverage, native-test exclusion, fail-closed execution verification, synthetic verifier fixtures, local validation, performance review, and documentation.
- **Integration branch:** `ci/f3-ocr-integration`
- **Working tree:** clean at task start; only the intended files listed in Section 3 were changed.
- **Implementation state:** complete locally. No commit or push was performed. No hosted workflow was triggered. OCR application behavior was not changed.

## 1. Executive summary

Fast CI's `local-backend` job now installs the existing OCR Python extra (`local-backend/requirements-ocr.txt`), verifies its imports, and checks the resolved environment with `pip check`. Native Tesseract, language data, fonts, benchmark engines, MLflow, and model downloads are not installed in Fast CI. The existing CPU-only PyTorch installation, base requirements, pinned `pip-audit==2.9.0`, and report-only dependency-audit step remain in place.

The real-engine test `test_real_tesseract_masks_a_rendered_scan` is marked with the new `ocr_native` marker. The marker is registered in all three pytest configurations, preserving the existing marker set and strict marker validation. Fast CI selects `-m "not postgres and not ocr_native"`, so all 41 deterministic OCR tests collect and execute while the single native test is excluded by policy.

A new fail-closed verifier, `.github/scripts/local_backend_test_report.py`, validates the actual JUnit XML report against the explicit deterministic OCR test inventory from the repository. It rejects missing or malformed reports, failures, errors, collection failures, module-level dependency skips, skipped OCR tests, omitted or ambiguous OCR testcases, unexpected native-test presence, duplicate identifiers, inconsistent counters, and nonzero pytest exits. Legitimate unrelated skips remain allowed and are reported separately. Its 17 synthetic fixture tests pass and are wired into Fast CI's existing `code-quality` job.

The workflow-equivalent local run in a fresh Python 3.12.15 environment with the OCR extra and without native Tesseract passed with `760 passed, 13 skipped, 1 deselected` in 18.16 seconds (21.183 seconds wall time). The verifier confirmed 41/41 deterministic OCR tests collected, executed, and passed; 0 deterministic OCR failures/skips/errors; 1 native OCR test excluded; and 13 unrelated bake-off skips. The updated `dependency_report.py` audit against the OCR-enabled 114-package environment exited 0 under the existing report-only policy with the inherited `setuptools 78.1.0` findings and no OCR-introduced findings.

## 2. Branch and source preservation

| Item | Observed value |
| --- | --- |
| Active branch before and after changes | `ci/f3-ocr-integration` |
| Local HEAD before changes | `984f526ebba8885de9fbbea444f416c316ceb49f` (`docs(ci): audit F3 OCR dependency and runtime environment`) |
| CI/CD optimization ancestor | `1166d0d49bc6c4b6b9cc65e8b59afe79e3f67f35` — ancestor confirmed |
| F3 OCR source ancestor | `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c` — ancestor confirmed |
| Integration merge | `9ee6b4c47d206719fd3f59d56adffd1a9ae291d6` — ancestor confirmed |
| OCR-CI-03 documentation | Reports 09 and 10 preserved; `984f526` unchanged |
| Branches `development`, `ci/cd-optimization`, `feat/f3-ocr-engine-selection` | Not modified |
| Commit / push | Not performed |

The branch was not recreated, reset, or rebased. The OCR-CI-03 documentation commit remains at HEAD; this task adds uncommitted implementation and documentation changes only.

## 3. Scope boundaries and files changed

| Path | Change |
| --- | --- |
| `.github/workflows/ci.yml` | Local-backend OCR dependency installation, import verification, setup-python cache path, marker exclusion, JUnit output, fail-closed verification, artifact upload, and code-quality fixture invocation |
| `.github/scripts/local_backend_test_report.py` | New fail-closed JUnit verifier and JSON/step-summary reporter |
| `.github/scripts/test_local_backend_test_report.py` | New synthetic unittest fixtures for the verifier |
| `local-backend/pytest.ini` | Registered `ocr_native` marker |
| `cloud-backend/pytest.ini` | Registered `ocr_native` marker for marker-set consistency |
| `packages/dlp_core/pytest.ini` | Registered `ocr_native` marker for marker-set consistency |
| `local-backend/tests/test_ocr_pdf.py` | Added `@pytest.mark.ocr_native` to `test_real_tesseract_masks_a_rendered_scan` only |
| `docs/ci/11-f3-ocr-fast-ci-integration.md` | This implementation and validation report |
| `docs/ci/README.md` | Added report 11 to the implementation index; prior entries preserved |

Unchanged: `requirements.txt`, `local-backend/requirements.txt`, `local-backend/requirements-ocr.txt`, `cloud-backend/requirements.txt`, benchmark requirements, OCR application/detection/redaction code, default-off `DLP_OCR_ENABLED`, `local-backend/Dockerfile`, `cloud-backend/Dockerfile`, `.github/workflows/integration.yml`, `.github/workflows/testing-gate.yml`, `.github/scripts/dependency_report.py`, scanner version `pip-audit==2.9.0`, and the existing seven Fast CI jobs plus `required-checks` gate. No OCR test assertions were changed; the native test's existing `skipif` and `importorskip` guards were preserved for local developer ergonomics.

## 4. Fast CI OCR Python dependency installation

The `local-backend` job keeps Python `3.12` and the existing installation order:

1. `actions/checkout@v7`
2. `actions/setup-python@v7` with pip cache
3. Upgrade pip, install CPU-only Torch from `https://download.pytorch.org/whl/cpu`, and install `requirements.txt`
4. Install `local-backend/requirements-ocr.txt` and run `python -m pip check`
5. Verify Python imports `PIL`, `numpy`, `pymupdf`, `pytest`, and `pytesseract`
6. Install pinned `pip-audit==2.9.0`
7. Run the unchanged `dependency_report.py pip-audit --component local-backend` audit
8. Run the selected local backend tests with JUnit output
9. Verify required deterministic OCR execution
10. Upload the JUnit report and verification summary

The OCR extra is installed as declared, without changing its lower bounds. The fresh resolution added only `Pillow==13.0.0` and `pytesseract==0.3.13`; `numpy==2.5.5` was already present. No `apt-get`, native Tesseract package, traineddata, fonts, benchmark package, MLflow, model download, or Dockerfile change was introduced. Existing `DLP_VAULT_PERSIST=false` and `DLP_FILE_STRICT=false` test environment values are unchanged, and `DLP_OCR_ENABLED` is not set in the workflow; tests continue to enable OCR only inside their own fixtures.

## 5. Python dependency cache coverage

`actions/setup-python@v7` retains `cache: pip` and now declares:

```yaml
cache-dependency-path: |
  requirements*.txt
  local-backend/requirements-ocr.txt
```

This keeps the existing root requirements glob and adds the OCR extra path, so changes to OCR dependency declarations invalidate the pip cache cache key. No other job's cache configuration was changed.

## 6. Native OCR marker and test classification

All three pytest configurations register the same marker alongside the preserved existing markers:

```ini
ocr_native: requires native Tesseract or OCR language data
```

Only `local-backend/tests/test_ocr_pdf.py::test_real_tesseract_masks_a_rendered_scan` is decorated with `@pytest.mark.ocr_native`. Marker discovery confirmed the six registered markers (`integration`, `postgres`, `contract`, `security`, `regression`, `ocr_native`) in the local configuration, and strict marker validation remains enabled.

The deterministic OCR execution contract is derived from the repository test inventory, not from a total backend test count:

| Module | Required deterministic tests | Notes |
| --- | --- | --- |
| `tests.test_ocr_scaffold` | 10 testcases | 10 distinct fake-engine/configuration tests, each once |
| `tests.test_ocr_pdf` | 31 testcases | 24 tests once each plus `test_digit_guard` parameterized to 7 cases |
| **Deterministic total** | **41 testcases** | All must be present, unskipped, and passed |
| Native-excluded test | 1 testcase | `tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan` must be absent from Fast CI JUnit |

The complete local OCR suite is 42 tests; excluding the one `ocr_native` test yields 41. The full local backend selection is 774 tests, of which the one native test is deselected, leaving 773 Fast CI tests.

## 7. Fast CI selection and JUnit output

The `Run tests` step in `local-backend` executes from the `local-backend` working directory:

```sh
python -m pytest -q --strict-markers -m "not postgres and not ocr_native" --junitxml=local-backend-results.xml
```

The step captures pytest's exit status, writes `exit_code` to `$GITHUB_OUTPUT`, and re-exits with the same status so a test failure still fails the job. The new verification step runs with `if: always()` and receives the JUnit path, exit status, and summary path through environment variables. A following `if: always()` step uploads both `local-backend/local-backend-results.xml` and `local-backend/local-backend-test-summary.json` using the repository-pinned `actions/upload-artifact` v7 action (`cf430e030ddbb5b0abf93d22962f4752f3646cd9`). If the test step never runs or the report is missing, the verifier fails closed with a missing-report error and the summary artifact records the failure.

Local collection checks in the fresh OCR environment produced:

| Command / selection | Result |
| --- | --- |
| Full Fast CI selection collection (`-m "not postgres and not ocr_native"`) | `773/774 tests collected (1 deselected) in 1.92s` |
| Targeted OCR module collection with the same marker expression | `41/42 tests collected (1 deselected) in 0.70s` |
| `-m ocr_native` collection | `1/774 tests collected (773 deselected) in 1.74s` |

## 8. Fail-closed local backend result verifier

`.github/scripts/local_backend_test_report.py` parses the JUnit XML and verifies all of the following before returning success:

- The report exists, is well-formed XML, has a `testsuite` or `testsuites` root, is non-empty, and has consistent declared `tests`/`failures`/`errors`/`skipped` counters.
- Testcase identifiers are non-empty, unique, and unambiguous.
- No testcase has a failure, error, or collection error; a collection error is explicitly classified from the error message.
- No required OCR module has a module-level collection skip (for example, missing `PIL` producing `classname=""`, `name="tests.test_ocr_pdf"`).
- No test marked or named as the known `ocr_native` test appears in the Fast CI report.
- Both required OCR modules are present, every required deterministic testcase from the repository inventory is present exactly once (with `test_digit_guard` matching its seven parameterized cases), and each is passed rather than skipped.
- No skipped testcase exists in either OCR module, including future extra OCR tests; legitimate skips outside OCR modules are allowed and counted separately.
- Pytest exited with code `0`; explicit `--timed-out` and `--cancelled` flags fail closed.

On success or failure it can write a JSON summary with deterministic OCR collected/executed/passed/failed/errored/skipped counts, expected count, native-excluded count and test name, total test counts, and unrelated skipped count. A successful run also appends a concise table to `$GITHUB_STEP_SUMMARY` when that variable exists. The workflow does not use a hardcoded total backend test threshold.

## 9. Synthetic verifier fixture coverage

`.github/scripts/test_local_backend_test_report.py` contains 17 synthetic unittest fixtures and is invoked from the existing `code-quality` job:

```sh
python .github/scripts/test_local_backend_test_report.py
```

The fixtures cover: complete successful OCR report (including a non-OCR test with an empty parameter suffix); missing report; malformed XML; zero testcases; missing required OCR test; skipped required OCR test; failed required OCR test; collection error; module-level dependency skip; allowed unrelated skips; unexpected skipped extra OCR test; native-test exclusion reported and enforced for both skipped and passed presence; parameterized `test_digit_guard` count/removal; duplicate testcase identifiers; ambiguous required identifier; nonzero pytest exit; and inconsistent JUnit counters. Local result: `Ran 17 tests ... OK`.

## 10. Local validation and exact results

Validation used a fresh isolated environment at `/home/rawda-yassin/.cache/ocr-ci-04/fast-ci-local` created with the uv-managed CPython 3.12.15, independent of the repository `.venv`. The flow mirrored the workflow: upgrade pip, install CPU Torch (`2.16.0+cpu`), install root `requirements.txt`, install `local-backend/requirements-ocr.txt`, run `pip check`, verify imports, install `pip-audit==2.9.0`, run the selected tests with JUnit, run the verifier, and run the dependency reporter. Host pip wheel cache was warm for some downloads; these are local timings, not hosted-run guarantees.

| Validation | Exact command / setup | Result |
| --- | --- | --- |
| OCR dependency install | `pip install -r local-backend/requirements-ocr.txt` after base requirements | Installed `Pillow==13.0.0`, `pytesseract==0.3.13`; `numpy==2.5.5` already satisfied; 2.185 s |
| `pip check` | `python -m pip check` after OCR extra and again at final environment | `No broken requirements found.`; 0.569 s for workflow-equivalent check |
| OCR import check | Import `PIL`, `numpy`, `pymupdf`, `pytest`, `pytesseract` | All available; 0.817 s |
| Environment package counts | `pip freeze --all` snapshots | Before OCR extra: 97; after OCR extra: 99; final with pip-audit: 114 |
| Forbidden installs / native check | `command -v tesseract`; `pip list` benchmark scan; workflow step inspection | `tesseract` absent from PATH; no benchmark/native Python engine packages installed; no apt/native workflow steps |
| Marker / collection validation | `pytest --strict-markers --collect-only` selections described in Section 7 | 773/774 collected with 1 deselected; 41/42 OCR with 1 deselected; 1 native selected explicitly |
| Workflow-equivalent full Fast CI suite | From `local-backend`: `DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false python -m pytest -q --strict-markers -m "not postgres and not ocr_native" --junitxml=...` | `760 passed, 13 skipped, 1 deselected in 18.16s`; exit 0; 21.183 s wall time |
| Fail-closed verifier on workflow-equivalent report | `python .github/scripts/local_backend_test_report.py --junit ... --exit-code 0 --summary ...` | Exit 0; 0.077 s; summary reports 41 expected/collected/executed/passed deterministic OCR tests, 0 failed, 0 errored, 0 skipped; 1 native excluded; total 773 with 13 unrelated skips; verification success |
| Baseline no-OCR regression proof | Same Fast selection in preserved OCR-CI-03 `local-default` environment without OCR extra | `729 passed, 14 skipped in 17.18s`; verifier exit 1: `required deterministic OCR test module was skipped at collection: tests.test_ocr_pdf` |
| Negative verifier CLI fixtures | Generated synthetic reports for missing report, malformed XML, omitted required test, skipped required test, failed required test, collection error, module-level skip | All 7 exited 1 with the expected specific failure messages |
| Synthetic verifier fixtures | `python .github/scripts/test_local_backend_test_report.py` | `Ran 17 tests ... OK` |
| Existing Fast utility fixture regression | All seven `.github/scripts/test_*.py` scripts run directly | All passed: quality 8, dependency 12, static-security 11, container-security 20 (1 skipped), external-report 15, local-report 17, integration-gate fixtures; exit 0 |
| Required-check gate fixtures | `required-checks` shell logic with all-success, failure, skipped, cancelled, missing, and malformed needs fixtures | All-success accepted; all failure modes rejected; seven-job `needs` list unchanged |
| Cloud marker/config non-regression | From `cloud-backend`: strict-marker pytest with `-m "not postgres"` in the preserved cloud environment | `152 passed, 1 deselected, 5 warnings in 14.71s`; exit 0 |
| Actionlint | Checksum-verified `actionlint 1.7.12` on `.github/workflows/*.yml` | Exit 0; checksum verified |
| YAML and workflow structure | PyYAML 6.0.5 parse of all three workflow files plus structural assertions on local steps, cache path, marker selection, verifier, artifacts, audit, gate needs, and unchanged Integration/Testing Gate jobs | All passed |
| Python syntax and Ruff | `py_compile` plus `ruff 0.17.7 check` on both new scripts | `All checks passed!`; syntax passed |
| Whitespace / scope | `git diff --check`; changed-path inspection | Clean; no Integration CI, testing-gate, Dockerfile, requirement, or application changes |

The 13 skipped tests are the existing `packages/dlp_core/test_bakeoff.py` cases that skip because optional bake-off evaluation data is not present; the verifier allows these unrelated skips while still failing on any skipped OCR test. The baseline environment run confirms the verifier catches the original Fast CI silent-collection-skip gap rather than relying on a hardcoded total count.

## 11. Performance review

Local observations in the fresh environment (Ubuntu 26.04, Python 3.12.15, warm host wheel cache) were:

| Stage | Observed time |
| --- | ---: |
| `pip install --upgrade pip` (26.2.2 → 26.3.1) | 2.531 s |
| CPU Torch installation | 45.174 s |
| Base root `requirements.txt` installation | 72.360 s |
| OCR extra installation | 2.185 s |
| Workflow-equivalent `pip check` | 0.569 s |
| OCR import verification | 0.817 s |
| Pinned `pip-audit==2.9.0` installation | 4.063 s |
| Full Fast CI pytest selection (reported / wall) | 18.16 s / 21.183 s |
| Baseline Fast CI selection without OCR extra (reported / wall) | 17.18 s / 18.876 s |
| Verifier execution on full JUnit report | 0.077 s |
| Existing dependency reporter audit | 10.783 s |

The added OCR install/check/import setup is about 3.6 seconds locally and adds only two packages to the resolved environment. Before this change, 10 deterministic scaffold tests passed while `test_ocr_pdf.py` was skipped at collection; the OCR contract now executes 41 deterministic OCR tests, adding 31 actual OCR testcases (the selected JUnit report grew from 743 entries to 773 because the prior single collection-skip entry was replaced). That added roughly 2.3 seconds wall time versus the no-OCR baseline; pytest reported 0.98 seconds more test time. The verifier adds under 0.1 seconds. Artifact upload, cold-cache wheel downloads, runner startup, and hosted cache-hit/miss behavior were not measured locally and should be recorded from an actual hosted run later. No performance regression was observed in the existing utility fixture runs; all remained sub-second locally.

## 12. Dependency and security audit

The workflow retains the existing report-only audit step after the OCR extra is installed:

```sh
python -m pip install pip-audit==2.9.0
python .github/scripts/dependency_report.py pip-audit \
  --component local-backend \
  --path "$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
  --timeout 300
```

Local run against the OCR-enabled 114-package Fast CI environment: reporter exit 0; `## Dependency audit — local-backend` reported `Resolved dependencies: 114`, `Vulnerable packages: 1`; 10.783 seconds wall time. Raw `pip-audit --format=json` confirmed the single vulnerable package is inherited `setuptools 78.1.0` with three advisory records (`PYSEC-2025-49`, `PYSEC-2026-3447`, `GHSA-xmj3-9gf7-h52w`, including their aliases), matching the OCR-CI-03 baseline; `Pillow 13.0.0` and `pytesseract 0.3.13` had no findings. Findings remain report-only and unsuppressed; no dependency upgrade was applied and scanner execution/failure classification behavior is unchanged. No native vulnerability scanner or container changes were in scope for OCR-CI-04.

## 13. Preserved CI gates and unaffected behavior

- Fast CI still has the seven mandatory jobs (`code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, `website`) feeding `required-checks`; the `needs` list and fail-closed `result == "success"` aggregation were not changed. Local gate fixtures confirmed failure, skipped, cancelled, missing, and malformed needs are rejected.
- Integration CI (`integration.yml`) and `testing-gate.yml` were not modified; their job lists and integration gate `needs` were verified after editing.
- Existing Fast CI non-OCR local tests remain in the 773-test selected run and all passed or hit the existing allowed bake-off skips; cloud strict-marker tests still pass.
- OCR code, detection/redaction behavior, `DLP_OCR_ENABLED` default-off behavior, security policy, dependency manifests, scanner version, and Dockerfiles are unchanged.
- Existing marker registrations and strict marker validation are preserved; the only marker addition is `ocr_native` in the three configurations.
- Existing docs 01–10 and prior CI README entries were preserved. No claim is made that hosted GitHub Actions ran or passed for these changes.

## 14. Limitations, risks, and open follow-ups

- **Hosted execution not performed:** all validation is local on Ubuntu 26.04/x86_64 with Python 3.12.15 and a warm host wheel cache. GitHub-hosted runner behavior, cold-cache installation time, artifact upload permissions, environment variables, and cache behavior still require an actual Fast CI run before claiming hosted success.
- **Deterministic inventory requires maintenance:** the verifier intentionally lists the current 41 deterministic OCR testcases; adding, renaming, or re-parameterizing an OCR test will require updating the contract inventory and fixtures. This is deliberate fail-closed behavior, not a total-backend count threshold.
- **Native OCR remains out of Fast CI by design:** the native test is excluded via `ocr_native`; real-engine execution, native package versions/traineddata checks, and OCR Integration CI belong to the later OCR-CI-05 scope and were not started or claimed here.
- **Unpinned dependency lower bounds and inherited advisories:** Fast CI still resolves lower-bound Python declarations, and inherited `setuptools 78.1.0` findings remain report-only under existing policy. No lockfile, suppression, or unrelated upgrade was introduced.
- **Artifact upload failure behavior:** the artifact step uses `if-no-files-found: ignore` to avoid masking the primary test/verifier result; the verifier and pytest exit statuses remain the blocking signals. A missing JUnit report fails the verification step before upload.
- **Subsequent scope remains untouched:** OCR-CI-05 through OCR-CI-08 (Integration CI native execution, container target/scanning, and later documentation/closeout) were not begun.

## 15. Stop point and acceptance checklist

| OCR-CI-04 acceptance item | Evidence | Status |
| --- | --- | --- |
| Fast CI installs `local-backend/requirements-ocr.txt` in Python 3.12 after base requirements | `ci.yml` OCR step; local install 2.185 s; only Pillow/pytesseract added | Passed locally |
| No native Tesseract, language data, benchmark engines, or model downloads in Fast CI | Workflow inspection; `tesseract` absent; no benchmark package installed | Passed |
| `requirements-ocr.txt` added to setup-python cache path | `ci.yml` cache-dependency-path includes both paths | Passed |
| Deterministic OCR tests collect/execute with no missing-PIL/numpy skip or collection error | 41 detected/executed/passed; 773 selected; JUnit verified; baseline no-OCR run rejected | Passed locally |
| `ocr_native` registered and applied only to real Tesseract test; Fast CI excludes marker explicitly | Three pytest.ini files; one decorator; `-m "not postgres and not ocr_native"`; JUnit native exclusion verified | Passed |
| Existing report-only pip-audit step covers OCR-enabled environment with `pip-audit==2.9.0` and `dependency_report.py` | Audit reporter exit 0; 114 resolved packages; inherited setuptools findings only; no suppression/upgrade | Passed locally |
| No application/OCR behavior, default-off flag, security policy, required gate, Integration CI, or benchmark changes | Changed-path and diff review; Integration/Testing Gate checks; workflow structure assertions | Passed |
| Local validation and workflow agree on command, selection, env vars, Python 3.12, and counts | Exact workflow-equivalent local run and verifier summary recorded above | Passed locally |
| Existing Fast CI non-OCR tests and required-check aggregation preserved | Full selected local run, cloud run, existing utility fixtures, and required gate fixtures | Passed locally |
| Documentation and synthetic case coverage | Report 11, README index row, 17 verifier fixture tests | Passed |

**Stop point:** OCR-CI-04 is complete locally and ready for review. No commit, push, or hosted workflow run was performed. Work stops here; OCR-CI-05 through OCR-CI-08 were not started.
