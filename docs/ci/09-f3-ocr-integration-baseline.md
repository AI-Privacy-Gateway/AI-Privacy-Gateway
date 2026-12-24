# 09 - F3 OCR Integration Baseline

> **Historical baseline (2026-12-16).** The sections below record the initial ancestry audit of integration merge `9ee6b4c`. On 2026-12-24 this branch was aligned to the latest `ci/cd-optimization` baseline (`fb04cf6`, via `bbcbbd2`) and the F3 feature commits `f0fb45c` and `45e8a3f` were applied on top. Statements below about `pytesseract` and a single real-engine test describe the historical baseline; current state is summarized in this amendment and `docs/ci/README.md`.

## Amendment — F3 feature integration (2026-12-24)

- **Direct engine, no wrapper:** `TesseractEngine` invokes the Tesseract binary directly over stdin/stdout (PNG in, TSV out) using the private temp-dir runner; the unredacted page is never written to disk. `pytesseract` is removed from dependencies and CI preflight.
- **Dependencies:** `local-backend/requirements-ocr.txt` declares `Pillow>=10.1`, `numpy>=1.26`, and `opencv-python-headless>=4.10` (no `pytesseract`).
- **Feature scope retained:** the standalone image handler (`PNG`/`JPEG`/`WebP`), OOXML picture redaction, shared raster OCR/visual PII handling for scanned PDFs, images, Word/Excel pictures, YuNet face detection, OpenCV QR/barcode decoding, cue-anchored signature detection, page/document timeouts, ink coverage, and post-redaction verification.
- **Pinned face model:** `scripts/models.json` pins `face-yunet` at revision `48b10fa505aeb51fbd127fc60a5c660040e823b7` (file `face_detection_yunet_2023mar.onnx`, sha256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`, 232,589 bytes, destination `local-backend/models/face-yunet`, env `DLP_FACE_MODEL`). Workflows fetch/verify it with `python scripts/fetch_model.py --name face-yunet` and `--verify`.
- **CI alignment:** Fast CI's `local-backend` verifies 166 deterministic OCR/visual testcases across six modules and excludes 5 tests marked `ocr_native` (2 in `tests/test_ocr_pdf.py`, 2 in `tests/test_ocr_failclosed.py`, 1 in `tests/test_multimodal.py`). The `ocr-multimodal` job and Integration CI's `ocr-integration` job provision/verify the pinned YuNet model and run the real-engine tests; `ocr-runtime` preflight validates the direct engine command/version/languages. See reports 11 and 12 amendments and `docs/ci/README.md`.

- **Date:** 2026-12-16
- **Scope:** OCR-CI-01 and OCR-CI-02 only; branch ancestry, merge audit, CI preservation, and local validation.
- **Integration branch:** `ci/f3-ocr-integration`
- **Integration commit at audit start:** `9ee6b4c47d206719fd3f59d56adffd1a9ae291d6`

## Branch Baseline

The working tree was clean at audit start. The integration branch already existed locally and remotely, was checked out, and pointed at the same commit as `origin/ci/f3-ocr-integration`. It was not recreated, reset, or overwritten. The source refs were fetched from `origin`; their exact names and commits are:

| Role | Branch | Commit |
|---|---|---|
| Optimized CI baseline | `origin/ci/cd-optimization` | `1166d0d49bc6c4b6b9cc65e8b59afe79e3f67f35` |
| F3 OCR source | `origin/feat/f3-ocr-engine-selection` | `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c` |
| Common ancestor | Merge base | `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8` |

The existing integration commit is a non-fast-forward merge with first parent `1166d0d49bc6c4b6b9cc65e8b59afe79e3f67f35` and second parent `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c`. Both source commits are ancestors of the integration commit. Thus, the requested merge is already present; this audit did not create a duplicate merge or change either source branch or `development`.

## Merge Review

The source-side changed-path inventories do not overlap: the CI branch changes CI workflows, scripts, configuration, CI documentation, service test configuration, and related files; the F3 branch changes the OCR/PDF implementation, optional OCR and benchmark requirements, OCR tests, README, and ADR. `git show --remerge-diff` reported no resolution delta, and `git ls-files -u` was empty. No unresolved conflicts or application-level conflict decisions were found; no application behavior was changed during this audit.

The merge commit's tree retains the CI parent's workflow blobs. A direct tree comparison found no changes from the CI parent in `.github/workflows`, `.github/scripts`, `.github/requirements-ci.txt`, the existing `docs/ci` records, or the three pytest configurations. The integration delta from the CI parent consists of the 19 OCR-related source paths and accompanying README/ADR material.

## Preserved CI/CD

- **Fast CI:** seven mandatory jobs (`code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, and `website`) feed the fail-closed `required-checks` aggregate.
- **Integration CI:** `local-integration`, `cloud-integration`, `local-container`, and `cloud-container` feed the fail-closed `integration-required` aggregate. PostgreSQL, migration/schema checks, API readiness, image builds, and container scans remain configured.
- **Testing gate:** `.github/workflows/testing-gate.yml` remains unchanged. It is the existing model/evaluation lane, not proof of Deep Testing coverage.
- **External testing:** the result verifier, its fixtures, the fail-closed integration-gate utility, and report 08's contract remain present. No external repository checkout, external test execution, or separate active external-test job is configured; repository identity and execution contract fields remain pending.
- **Security and dependency checks:** checksum-verified Gitleaks history scanning, pip-audit and npm audit coverage, blocking Actionlint and Ruff checks, report-only Ruff formatting/mypy and Bandit baselines, report-only Hadolint and Trivy container baselines, and their result-classification checks remain configured. Scanner execution/report integrity and the aggregate gates remain blocking; vulnerability findings follow the existing report-only policy.
- **Dependency isolation:** Fast and Integration local backend jobs install CPU-only PyTorch from the CPU wheel index. Cloud CI installs `cloud-backend/requirements.txt`, which excludes Torch and model-runtime packages. CI tools remain pinned in `.github/requirements-ci.txt`.
- **Pytest markers:** `integration`, `postgres`, `contract`, `security`, and `regression` remain registered in local, cloud, and shared `dlp_core` pytest configurations. Fast CI uses strict markers and excludes PostgreSQL tests; Integration CI selects the integration, contract, and PostgreSQL markers.
- **Documentation:** existing CI reports 01-08 and the broader CI handover/runbooks remain intact.

These are source/tree checks, not a fresh hosted run. No claim is made here that GitHub branch protection is active or that hosted checks were rerun.

## Preserved OCR

The merge retains OCR engine selection and implementations, OCR word/segment adaptation, scanned-page handling in the PDF pipeline, raster redaction and flattened output, post-redaction verification, OCR configuration, tests, benchmark tooling, and ADR 0002. `DLP_OCR_ENABLED` is read through the default-off `env_flag` and remains disabled unless explicitly enabled. The adapter and protocol remain importable without loading an OCR engine; engine imports are lazy and unavailable engines fail closed.

OCR runtime configuration includes engine/language selection, DPI and page/pixel limits, confidence policy, denoising, verification views, and the digit guard. OCR tests primarily use a deterministic fake engine; the real Tesseract test skips if the native binary is absent and skips its Python binding if unavailable.

## Dependencies

- The base local backend uses `local-backend/requirements.txt` (or the root convenience `requirements.txt`): FastAPI, PyMuPDF, Python document/file libraries, cryptography, the existing optional-at-runtime Tier 2 model stack, test tools, and editable `dlp_core`.
- `local-backend/requirements-ocr.txt` is an optional OCR extra containing `pytesseract`, Pillow, and NumPy. Tesseract itself is a native system dependency, and the default `eng+ara` configuration needs the English and Arabic trained data.
- The OCR benchmark has a separate environment in `local-backend/ocr_bench/requirements.txt` with MLflow, PyMuPDF, Pillow, NumPy, psutil, pytesseract, and RapidOCR; PaddleOCR/PaddlePaddle and docTR/OnnxTR are optional candidate dependencies.
- Cloud dependencies remain in `cloud-backend/requirements.txt`; CI-only pinned tools are in `.github/requirements-ci.txt`.

The existing Fast CI local job installs the root requirements and CPU-only Torch, not `requirements-ocr.txt` or a native Tesseract package. It therefore does not guarantee execution of the real OCR engine test; optional OCR test prerequisites may be absent and the test/module may skip. This is an integration gap to resolve in a later, explicitly scoped CI change.

## Validation Results

| Check | Result |
|---|---|
| Initial and final working-tree review | Clean before this documentation change; no source-branch edits |
| Merge ancestry / parents | Passed; integration commit has the expected two source parents |
| Merge resolution delta / unresolved index | Passed; no remerge-resolution delta and no unmerged index entries |
| CI tree comparison against `origin/ci/cd-optimization` | Passed for workflows, scripts, CI tool requirements, existing CI docs, and pytest configs |
| `git diff --check` and `git diff --cached --check` before documentation edit | Passed; no output |
| Fast CI workflow-invoked quality reporter fixtures | Passed, 8 tests |
| Fast CI workflow-invoked dependency reporter fixtures | Passed, 12 tests |
| Fast CI workflow-invoked static-security reporter fixtures | Passed, 11 tests |
| Fast CI workflow-invoked container-security reporter fixtures | Passed, 20 tests; 1 skipped |
| Integration gate fixtures | Passed; valid all-success accepted, malformed/missing/failed/skipped/cancelled cases rejected |
| External JUnit-result verifier fixtures | Passed, 15 tests; verifier scaffolding only |
| Full local Fast CI pytest selection | Blocked at collection: 16 errors from absent packages including FastAPI, PyMuPDF, openpyxl, and python-docx |
| OCR PDF test module | Blocked at collection by missing `pymupdf`; no OCR behavior result claimed |
| Full cloud Fast CI pytest selection | Blocked loading `conftest.py` because FastAPI is absent |
| Hosted workflows | Not run |

The available system interpreter is Python 3.14, whereas CI specifies Python 3.12. There is no local backend virtual environment in the workspace. A pytest-discovery attempt over helper scripts reported 64 passed, 1 skipped, and 1 failure because pytest arguments reached the static-security script's argument parser; the same fixture passed when run as a standalone script, matching the workflow invocation. That discovery result is not treated as a CI fixture failure.

## Gaps, Risks, and Open Issues

- The optional OCR requirements and native Tesseract/language data are not installed explicitly by Fast CI, so the real engine path is not a guaranteed CI gate. The optional test module also requires PyMuPDF, Pillow, and NumPy to collect/run.
- Full local and cloud backend suites could not be validated in this host environment. A Python 3.12 environment with declared service dependencies is required for those checks.
- No hosted workflow run was triggered for this integration commit. Historical hosted status for the CI baseline is not re-established by this audit.
- The external testing contract is scaffolding only; there is no approved external repository identity, immutable revision, command contract, or active external suite gate.
- OCR is under application review. OCR application-level security findings remain with the OCR feature owner and were not changed or triaged here. ADR 0002 also records that representative consented real scans/screenshots and some visual PII detectors remain open work.

## Recommended Next Steps

1. Complete the OCR feature owner's application security review without folding those fixes into this baseline task.
2. Decide whether OCR checks belong in the existing local suite or a dedicated optional-dependency job; explicitly provision Python OCR dependencies and native Tesseract/language data if real-engine coverage is required, while keeping the feature default off.
3. Run Fast CI and Integration CI on the integration commit in the hosted environment and record actual results before proposing any branch-protection change.
4. Obtain testing-owner decisions for the external test contract before enabling any external execution or gate.

Stop point: OCR-CI-01 and OCR-CI-02 baseline/integration only. OCR-CI-03 through OCR-CI-08, Deep Testing, OCR application changes, and security remediation were not started.