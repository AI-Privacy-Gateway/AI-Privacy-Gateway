# 10 — F3 OCR Dependency and Runtime Audit

> **Historical snapshot (2026-12-20, OCR-CI-03).** This audit predates the F3 feature commits `f0fb45c` and `45e8a3f`. Statements below about `pytesseract`, "no direct OpenCV dependency", the 41 deterministic tests, and the single native test describe the pre-feature environment. The amendment below records the superseding post-feature dependency/runtime state; historical validation evidence below remains as recorded.

## Amendment — post-feature dependency and runtime state (2026-12-24)

- **OCR Python extra:** `local-backend/requirements-ocr.txt` now declares `Pillow>=10.1`, `numpy>=1.26`, and `opencv-python-headless>=4.10`; `pytesseract` is removed. `opencv-python-headless` supplies `cv2` for YuNet face detection, QR/barcode decoding, and raster image decode/encode.
- **Direct Tesseract engine:** `TesseractEngine` calls the Tesseract binary directly over stdin/stdout (PNG page in, TSV words out) with private temp-directory cleanup, per-page/document timeouts, and no wrapper package. There is no `pytesseract` package or wrapper communication check.
- **Pinned face model:** YuNet is pinned in `scripts/models.json` as `face-yunet` (revision `48b10fa505aeb51fbd127fc60a5c660040e823b7`, sha256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`, 232,589 bytes). It is not a pip package; CI downloads it with `scripts/fetch_model.py --name face-yunet` and verifies the hash with `--verify`.
- **CI import/preflight updates:** workflows verify imports `PIL`, `numpy`, `pymupdf`, `pytest`, and `cv2`. `ocr_runtime_preflight.py` now performs 7 checks (executable, version policy, English/Arabic data, font, engine initialization, eng+ara execution) and validates the production engine's direct `cmd`, version, and `eng+ara` languages; its package summary records `opencv-python-headless` and no `pytesseract`.
- **Test inventory:** deterministic verifier coverage is now 166 testcases across `tests.test_ocr_scaffold` (10), `tests.test_ocr_pdf` (31), `tests.test_ocr_failclosed` (43), `tests.test_multimodal` (45), `tests.test_ooxml_and_images` (23), and `tests.test_visual_types` (14). Five real-engine tests are marked `ocr_native` and excluded from Fast CI (`tests.test_ocr_pdf` 2, `tests.test_ocr_failclosed` 2, `tests.test_multimodal` 1). The historical 114-package/audit numbers below were not re-measured during this alignment.

- **Date:** 2026-12-20
- **Scope:** OCR-CI-03 only: Python 3.12 runtime alignment, dependency and environment separation audit, native Tesseract verification, security audit, baseline test execution, and preparation for OCR-CI-04 through OCR-CI-06.
- **Integration branch:** `ci/f3-ocr-integration`
- **Working tree:** clean at audit start; only this report and the CI documentation index were added by this task.
- **Implementation state:** audit complete locally. No workflow, test, application, dependency declaration, or gate changes were made. No hosted workflow was triggered and no push was performed.

## 1. Executive summary

The integration branch is intact, both source commits remain ancestors, and the Phase 1 baseline documentation is preserved. Isolated Python 3.12.15 environments were provisioned for the default local backend, OCR-enabled local backend, cloud backend, and OCR-only dependency audit using the uv-managed CPython 3.12 runtime already available on the host. All installations completed without failures and `pip check` passed in every environment.

OCR Python dependencies are already isolated in `local-backend/requirements-ocr.txt`. Installing that extra on top of the existing local requirements introduces only two new packages in the full environment: `Pillow==13.0.0` and `pytesseract==0.3.13`. `numpy==2.5.5` was already present in the default environment as a transitive dependency. No direct OpenCV dependency exists in the repository.

The native Tesseract runtime was verified in an isolated user-space prefix because non-interactive `sudo` was unavailable. Tesseract 5.5.0 (leptonica 1.86.0), the `eng` and `ara` language models, the Python wrapper, and the `DejaVuSans` test font were verified. The real-engine OCR test passed. Tesseract 5.5.0 differs from the 5.3.4 version recorded in ADR 0002; this drift is documented as a reproducibility risk.

The security audit found no OCR-introduced vulnerabilities. The default CI-equivalent environment has 112 resolved packages (including the pinned scanner) and one inherited vulnerable package, `setuptools 78.1.0`, with three advisory records. The OCR-enabled environment has 114 packages with the same inherited findings. The isolated OCR-only environment is clean. Native package and container scanning remain unavailable locally and are carried forward to OCR-CI-06.

Baseline tests show the current Fast CI gap clearly: with the default environment, `tests/test_ocr_pdf.py` is skipped at collection because `PIL` is absent. With the OCR Python extra and no native Tesseract binary, 41 tests passed and only the real-engine test skipped with reason `tesseract not installed`. With the native runtime installed, all 32 OCR PDF tests passed, including the real Tesseract test, and the full local suite passed with 761 passed and 13 existing bake-off skips. There were no test failures, assertion errors, or collection errors.

## 2. Branch and source commit information

| Item | Observed value |
| --- | --- |
| Active branch | `ci/f3-ocr-integration` |
| Local HEAD | `02052087d969893d6adfe17190c12a234274512c` (`docs(ci): document F3 OCR integration baseline`) |
| Local `origin/ci/f3-ocr-integration` ref | `02052087d969893d6adfe17190c12a234274512c` |
| CI/CD optimization source ancestor | `1166d0d49bc6c4b6b9cc65e8b59afe79e3f67f35` — confirmed ancestor |
| F3 OCR source ancestor | `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c` — confirmed ancestor |
| Merge base | `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8` — confirmed ancestor |
| Integration merge | `9ee6b4c47d206719fd3f59d56adffd1a9ae291d6` — parents `1166d0d...` and `e09de0a...` |
| Phase 1 documentation commit | `0205208` changed only `docs/ci/09-f3-ocr-integration-baseline.md` and `docs/ci/README.md` |

The working tree was clean before the audit. No unexpected tracked changes were present. The three ignored caches used by local test execution (`.pytest_cache`, `.hypothesis`, `__pycache__`) are local artifacts only. No reset, checkout, rebase, overwrite, or discard was performed. The source branches (`ci/cd-optimization`, `feat/f3-ocr-engine-selection`) and `development` were not modified. No push was performed; the local and local remote-tracking refs both showed `0205208` when inspected.

## 3. Python 3.12 environment setup

The system interpreter is Python 3.14 (`/usr/bin/python3.14`) and was not used or modified. The existing repository `.venv` is Python 3.12.15 from the uv-managed CPython runtime and was preserved unmodified. Python 3.12 is also provided by:

- uv 0.13.5 at `/home/rawda-yassin/.local/bin/uv`
- uv-managed CPython 3.12.15 at `/home/rawda-yassin/.local/share/uv/python/cpython-3.12.15-linux-x86_64-gnu/bin/python3.12`
- Docker 29.10.0 (available, with `python:3.12-slim` present locally, but not needed for the Python environment)

The isolated environments were created with the uv-managed CPython 3.12.15 `venv` module; pyenv was not installed. Fresh environments were created under `/home/rawda-yassin/.cache/ocr-ci-03/` rather than inside the repository.

| Environment | Purpose | Python | pip | Freeze count | Path |
| --- | --- | --- | --- | ---: | --- |
| `local-default` | Fast CI-equivalent default local backend (then audited with pinned pip-audit) | 3.12.15 | 26.3.1 | 112 (97 before pip-audit) | `/home/rawda-yassin/.cache/ocr-ci-03/local-default` |
| `local-ocr` | OCR-enabled Python environment and real-engine tests (then audited with pinned pip-audit) | 3.12.15 | 26.3.1 | 114 (99 before pip-audit) | `/home/rawda-yassin/.cache/ocr-ci-03/local-ocr` |
| `cloud` | Cloud backend tests | 3.12.15 | 26.3.1 | 39 | `/home/rawda-yassin/.cache/ocr-ci-03/cloud` |
| `ocr-extra-only` | Isolated audit of `requirements-ocr.txt` only | 3.12.15 | 26.3.1 | 5 (including pip) | `/home/rawda-yassin/.cache/ocr-ci-03/ocr-extra-only` |

Platform and architecture:

- Python implementation: CPython 3.12.15, built with Clang 23.1.3
- Platform: Linux 7.0.0-48-generic, x86_64, glibc 2.43
- OS: Ubuntu 26.04.1 LTS (`resolute`)
- Initial venv pip: 26.2.2; upgraded with `python -m pip install --upgrade pip` to 26.3.1, matching the existing workflow pattern

Exact environment creation and installation commands (run from the repository root unless noted):

```sh
PY312=~/.local/share/uv/python/cpython-3.12.15-linux-x86_64-gnu/bin/python3.12

# Default local backend
$PY312 -m venv /home/rawda-yassin/.cache/ocr-ci-03/local-default
/home/rawda-yassin/.cache/ocr-ci-03/local-default/bin/python -m pip install --upgrade pip
/home/rawda-yassin/.cache/ocr-ci-03/local-default/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
/home/rawda-yassin/.cache/ocr-ci-03/local-default/bin/pip install -r requirements.txt

# OCR-enabled local backend
$PY312 -m venv /home/rawda-yassin/.cache/ocr-ci-03/local-ocr
/home/rawda-yassin/.cache/ocr-ci-03/local-ocr/bin/python -m pip install --upgrade pip
/home/rawda-yassin/.cache/ocr-ci-03/local-ocr/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
/home/rawda-yassin/.cache/ocr-ci-03/local-ocr/bin/pip install -r requirements.txt
/home/rawda-yassin/.cache/ocr-ci-03/local-ocr/bin/pip install -r local-backend/requirements-ocr.txt

# Cloud backend (from cloud-backend/)
$PY312 -m venv /home/rawda-yassin/.cache/ocr-ci-03/cloud
/home/rawda-yassin/.cache/ocr-ci-03/cloud/bin/python -m pip install --upgrade pip
/home/rawda-yassin/.cache/ocr-ci-03/cloud/bin/python -m pip install -r cloud-backend/requirements.txt

# OCR extra in isolation
$PY312 -m venv /home/rawda-yassin/.cache/ocr-ci-03/ocr-extra-only
/home/rawda-yassin/.cache/ocr-ci-03/ocr-extra-only/bin/python -m pip install --upgrade pip
/home/rawda-yassin/.cache/ocr-ci-03/ocr-extra-only/bin/pip install -r local-backend/requirements-ocr.txt

# Pinned scanner used by the existing workflows (installed into audited environments)
/home/rawda-yassin/.cache/ocr-ci-03/local-default/bin/python -m pip install pip-audit==2.9.0
/home/rawda-yassin/.cache/ocr-ci-03/local-ocr/bin/python -m pip install pip-audit==2.9.0
```

Installation failures: none. `pip check` passed in all four environments (`No broken requirements found`). A non-failing setuptools license-table deprecation warning was emitted while building editable `dlp-core`; it did not affect installation. The fresh resolutions installed `torch==2.16.0+cpu` and `pymupdf==2.3`, whereas the existing workspace `.venv` and Task 07A local image contain `torch==2.15.0+cpu` and `pymupdf==2.2`. This is resolution drift from unpinned lower bounds, not a repository dependency change made by this audit.

## 4. Dependency inventory

### 4.1 Manifests inspected

| Scope | Declaration | Constraint style | Contents / notes |
| --- | --- | --- | --- |
| Root convenience | `requirements.txt` | Lower bounds only | Mirrors local and cloud union; includes editable `-e ./packages/dlp_core`, local PDF/file/ML stack, cloud SQL/Postgres stack, `keyring`, and `huggingface_hub` |
| Local backend | `local-backend/requirements.txt` | Lower bounds only | FastAPI, Uvicorn, Pydantic, multipart, Faker, PyMuPDF, python-docx, openpyxl, cryptography, GLiNER2, Torch, Transformers, Sentence Transformers, pytest, HTTPX, keyring, editable `-e ../packages/dlp_core` |
| Cloud backend | `cloud-backend/requirements.txt` | Lower bounds only | FastAPI, Uvicorn, Pydantic, pytest, HTTPX, SQLAlchemy, Alembic, psycopg[binary], editable `-e ../packages/dlp_core`; no Torch/ML/PDF stack |
| Shared core | `packages/dlp_core/pyproject.toml` | Lower bounds only | Base dependency `cryptography>=42.0`; extras `tier2` (GLiNER2, Torch, Transformers, Sentence Transformers), `keystore` (keyring), `eval` (pytest), empty `tier3`; `requires-python >=3.10` |
| OCR extra | `local-backend/requirements-ocr.txt` | Lower bounds only | `pytesseract>=0.3.13`, `Pillow>=10.1`, `numpy>=1.26`; native package names only in comments |
| OCR benchmark | `local-backend/ocr_bench/requirements.txt` | Lower bounds only | MLflow, PyMuPDF, Pillow, NumPy, psutil, pytesseract, RapidOCR; PaddleOCR/PaddlePaddle and OnnxTR commented as optional candidates |
| CI tooling | `.github/requirements-ci.txt` | Exact pins | `pip-audit==2.9.0`, `ruff==0.17.7`, `mypy==1.19.1`, `bandit==1.9.4` |
| Docker | `local-backend/Dockerfile`, `cloud-backend/Dockerfile` | Floating base tag | `FROM python:3.12-slim` (no digest); local installs CPU Torch plus local requirements, cloud installs cloud requirements; neither installs OCR extras, Python OCR packages, Tesseract, or fonts |

No Python constraints file, lockfile, hash-pinned requirements file, or Python version file exists. JavaScript components have npm lockfiles; Python does not use a comparable resolved lock.

### 4.2 Dependency categories verified from imports and usage

| Category | Required dependencies | Evidence and assessment |
| --- | --- | --- |
| Mandatory local application | FastAPI, Uvicorn, Pydantic, python-multipart, Faker, PyMuPDF, python-docx, openpyxl, cryptography, GLiNER2, Torch, Transformers, Sentence Transformers, pytest, HTTPX, keyring, editable `dlp_core` | Declared in `local-backend/requirements.txt` / root; existing tests import and exercise them; no OCR extra is required for default operation |
| Mandatory cloud application | FastAPI, Uvicorn, Pydantic, SQLAlchemy, Alembic, psycopg[binary], pytest, HTTPX, editable `dlp_core` | Declared in `cloud-backend/requirements.txt`; cloud tests pass without Torch, PyMuPDF, or OCR |
| Shared core | `cryptography>=42.0`; optional extras as declared | Imported lazily/by core modules; `dlp_core` tests pass with base dependencies |
| Optional OCR Python runtime | `pytesseract>=0.3.13`, `Pillow>=10.1`, `numpy>=1.26` | `TesseractEngine` imports `pytesseract` lazily; Pillow is used lazily by OCR redaction/engine image helpers and PDF raster handling; NumPy is used by engine/raster arrays. Installed result: `pytesseract==0.3.13`, `Pillow==13.0.0`, `numpy==2.5.5` |
| Deterministic OCR tests | `Pillow` and `numpy` at module import, `PyMuPDF` from base, `pytest` | `tests/test_ocr_pdf.py` calls `pytest.importorskip("PIL")` and `pytest.importorskip("numpy")` at module scope; `tests/test_ocr_scaffold.py` uses fake engines and needs no OCR packages. `pytesseract` and native Tesseract are not needed for the deterministic tests |
| Real-engine OCR tests | Deterministic test dependencies plus `pytesseract`, native Tesseract binary, `eng.traineddata`, `ara.traineddata`, and `DejaVuSans.ttf` | `test_real_tesseract_masks_a_rendered_scan` checks `shutil.which("tesseract")`, imports `pytesseract` inside the test, uses `ImageFont.truetype("DejaVuSans.ttf", 40)`, and factory creates Tesseract with default languages `eng+ara`; verification also creates a second denoised Tesseract view |
| Benchmark-only | `mlflow`, `pymupdf`, `Pillow`, `numpy`, `psutil`, `pytesseract`, `rapidocr_onnxruntime`; optional commented `paddleocr`, `paddlepaddle==3.2.2`, `onnxtr[cpu]` | MLflow is imported only inside `local-backend/ocr_bench/run.py`; RapidOCR is imported only when `RapidOcrEngine` is constructed; PaddleOCR is a lazy optional engine; docTR tries `onnxtr.models` then `doctr.models`. No benchmark packages are needed for normal local/cloud tests |
| Native runtime | Tesseract executable, libtesseract, leptonica, `eng.traineddata`, `ara.traineddata`; test font `DejaVuSans.ttf` | Native binary is not a pip package; `requirements-ocr.txt` comments list Debian/Ubuntu package names. ADR 0002 selects Tesseract 5 with `eng+ara`; `osd.traineddata` is not required by application logic |

### 4.3 Specific requested package decisions

| Package / runtime | Verdict | Evidence |
| --- | --- | --- |
| `pytesseract` | Required for real Tesseract runtime; optional extra only | Lazy import in `TesseractEngine`; real test imports/skips it locally; deterministic fake-engine tests do not need it |
| `Pillow` | Required for deterministic and real OCR tests; optional OCR extra | Module-level `importorskip("PIL")` makes the entire OCR PDF test module skip without it; used in OCR raster painting/engine helpers and test image generation |
| `numpy` | Already available in default local CI environment; explicitly declared in OCR extra | Resolved as `numpy==2.5.5` from base requirements via PyMuPDF/ML stack even before `requirements-ocr.txt`; needed by OCR engine arrays and deterministic tests |
| `PyMuPDF` | Mandatory local backend dependency; already present in Fast CI | Used by PDF handler and OCR PDF tests; absent from cloud requirements by design; also listed in benchmark requirements |
| Tesseract native binary | Required only when OCR is enabled or real-engine tests run | Not installed by existing CI; default OCR path fails closed if unavailable; ADR selects Tesseract 5 |
| English traineddata | Required by default `eng+ara` | Present as `eng.traineddata` (4,113,088 bytes) in the verified package prefix; `eng` listed by `tesseract --list-langs` |
| Arabic traineddata | Required by default `eng+ara` | Present as `ara.traineddata` (1,432,056 bytes); `ara` listed; Arabic smoke OCR succeeded |
| Test fonts | `DejaVuSans.ttf` required by real test; benchmark additionally references Liberation/DejaVu/FreeSerif | `DejaVuSans.ttf` exists at `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` and resolves through Pillow; `FreeSerif.ttf` was not present locally for benchmark provenance |
| OpenCV | Not required by repository evidence | No `cv2`/OpenCV import or direct declaration in local/cloud/OCR production code or tests; benchmark candidates may bring their own transitive stacks |
| MLflow | Benchmark-only | Imported only in `ocr_bench/run.py`; absent from default/OCR/cloud test environments |
| PaddleOCR / PaddlePaddle | Optional benchmark/engine candidate only | Lazy import in `PaddleOcrEngine`; commented optional benchmark dependency; ADR records PaddlePaddle 3.3.x CPU failure and benchmark uses 3.2.2 pin; not installed |
| RapidOCR | Optional benchmark/engine candidate only | Lazy import in `RapidOcrEngine`; listed in benchmark `requirements.txt`; tests only exercise missing-module failure path; not installed |
| docTR / OnnxTR | Optional benchmark/engine candidate only | Lazy import fallback in `DoctrEngine`; commented benchmark dependency `onnxtr[cpu]>=0.6`; not installed; ADR notes Arabic recognition gap |

### 4.4 Duplicates, conflicts, unpinned declarations, and CI availability

- **Duplicate declarations:** The root `requirements.txt` intentionally mirrors the local and cloud service requirements. The Tier 2 ML stack is declared both in the service requirements and in the shared `dlp_core` `tier2` extra. `PyMuPDF` appears in root, local, and benchmark manifests. `Pillow`, `numpy`, and `pytesseract` are repeated between `requirements-ocr.txt` and `ocr_bench/requirements.txt` with matching lower bounds. These duplicates are consistent today but are maintenance drift points; the OCR benchmark could later include `-r ../requirements-ocr.txt` for its shared OCR core instead of repeating those lines.
- **Conflicting active constraints:** None identified among active manifest lines. Documented engine incompatibilities exist only for optional benchmark candidates: PaddlePaddle 3.3.x fails on CPU in the benchmark comment (3.2.2 is noted as working), and PaddleOCR/OnnxTR download large models and have conflicting/heavy dependency footprints, which is why the benchmark is isolated. RapidOCR and PaddleOCR are not production dependencies of the selected Tesseract path.
- **Unpinned or insufficiently constrained:** Every Python application, OCR, and benchmark declaration uses lower bounds only; only `.github/requirements-ci.txt` uses exact pins. There are no constraints or hash locks for Python, no Python version pin in service manifests, no digest pin on `python:3.12-slim`, no native Tesseract/libtesseract/leptonica/traineddata version or checksum pins in repository files, and no font package declaration in CI or Dockerfiles. `pytesseract>=0.3.13` currently resolves to 0.3.13; `Pillow>=10.1` resolved across major series to 13.0.0; `numpy>=1.26` resolved to 2.5.5; `pymupdf>=1.24` resolved to 2.3 (while the existing workspace environment has 2.2); `torch>=2.5.1` resolved from the CPU index to 2.16.0+cpu (existing environment has 2.15.0+cpu). CI also upgrades pip without a pin (`python -m pip install --upgrade pip`) and uses the floating `3.12` setup-python series and `ubuntu-latest` runner.
- **Already available in existing CI environments:** Fast CI local and Integration CI local install root requirements, which provides PyMuPDF, NumPy, pytest, FastAPI, Torch CPU, and the ML stack. Cloud CI installs cloud requirements and does not provide PyMuPDF/NumPy/OCR. Fast/Integration local jobs do not install `Pillow`, `pytesseract`, `requirements-ocr.txt`, native Tesseract, traineddata, or test fonts. The existing `doppel-local-ci:validation` image contains Python 3.12.16, NumPy 2.5.5, PyMuPDF 2.2, Torch 2.15.0+cpu, and pytest 9.2.0, but no Pillow/pytesseract/native OCR runtime. CI tooling pins exact pip-audit/ruff/mypy/bandit versions.

## 5. Environment separation matrix

| Environment | Python dependencies | Native / OS dependencies | Tests and purpose | Must not include |
| --- | --- | --- | --- | --- |
| **A. Default application environment** | `local-backend/requirements.txt` or root union; cloud uses `cloud-backend/requirements.txt`; shared `dlp_core` base | None for OCR; default Docker images remain unchanged | Existing local, cloud, and core tests; OCR flag remains off/default-disabled; existing fail-closed behavior preserved | OCR native runtime, OCR benchmark engines, OCR mandatory packages; OCR stays optional and lazily imported |
| **B. Fast CI environment** | Base local requirements (as today) plus deterministic OCR Python dependencies. Minimum evidence-based set is `Pillow` + `numpy` (already base) + base PyMuPDF/pytest. Reusing `local-backend/requirements-ocr.txt` adds `pytesseract` too (1 small wheel) and keeps one OCR declaration source | **No native Tesseract, no traineddata, no fonts requirement** | Deterministic OCR/fake-engine tests (`test_ocr_scaffold.py`, deterministic portion of `test_ocr_pdf.py`); real Tesseract test excluded by a native marker in the future CI change | Native Tesseract, language models, benchmark engines, MLflow, model downloads |
| **C. OCR Integration CI environment** | Base local requirements + `local-backend/requirements-ocr.txt` (verified: `pytesseract==0.3.13`, `Pillow==13.0.0`, `numpy==2.5.5`) | Tesseract 5 executable, libtesseract/leptonica runtime, `eng.traineddata`, `ara.traineddata`, `DejaVuSans.ttf` (e.g. `fonts-dejavu-core`); explicitly verify versions/languages/fonts | Deterministic tests plus mandatory real-engine test with `DLP_OCR_ENABLED` still default-off outside the test monkeypatch; pip-audit OCR environment; optionally smoke-test OCR-enabled container | Benchmark-only engines (PaddleOCR/PaddlePaddle, RapidOCR, docTR/OnnxTR), model downloads, sample PII corpus |
| **D. OCR benchmark environment** | Separate `local-backend/ocr_bench/requirements.txt`: MLflow, PyMuPDF, Pillow, NumPy, psutil, pytesseract, RapidOCR; optional commented PaddleOCR/PaddlePaddle 3.2.2 and OnnxTR; can include `-r ../requirements-ocr.txt` to deduplicate OCR core later | Tesseract/language data and Latin/Arabic fonts when benchmarking Tesseract/corpus; engine models downloaded separately | Offline/opt-in engine bake-off and MLflow experiments only; not installed in Fast/Integration CI or production images | Benchmark dependencies in production/default CI; installing all four engines by default |

## 6. Native OCR runtime verification

### Installation method

Non-interactive `sudo` required interactive authentication, so the system package database and Python installation were not modified. The host's Ubuntu 26.04 apt packages were downloaded and unpacked into an isolated user-space prefix:

```sh
mkdir -p /tmp/opencode/ocr-ci-03/debs
cd /tmp/opencode/ocr-ci-03/debs
for pkg in tesseract-ocr libtesseract5 libleptonica6 \
           tesseract-ocr-eng tesseract-ocr-ara tesseract-ocr-osd; do
  apt-get download "$pkg"
done
mkdir -p /home/rawda-yassin/.cache/ocr-ci-03/tesseract-root
for deb in *.deb; do
  dpkg-deb -x "$deb" /home/rawda-yassin/.cache/ocr-ci-03/tesseract-root
done
```

`tesseract-ocr-osd` was included because Ubuntu's `tesseract-ocr` depends on it; ADR 0002 states `osd.traineddata` is not required by the application, and its presence is not relied on. In a normal CI apt install on a standard Ubuntu filesystem, `/usr/share/tesseract-ocr/5/tessdata` is on the compiled search path. In the isolated prefix, verification used:

```sh
TROOT=/home/rawda-yassin/.cache/ocr-ci-03/tesseract-root
export PATH="$TROOT/usr/bin:$PATH"
export LD_LIBRARY_PATH="$TROOT/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export TESSDATA_PREFIX="$TROOT/usr/share/tesseract-ocr/5/tessdata"
```

### Verified versions, commands, and outputs

| Check | Observed result |
| --- | --- |
| Package versions | `tesseract-ocr 5.5.0-1build1` (amd64), `libtesseract5 5.5.0-1build1`, `libleptonica6 1.86.0-1`, `tesseract-ocr-eng 1:4.1.0-2build1` (all), `tesseract-ocr-ara 1:4.1.0-2build1` (all), `tesseract-ocr-osd 1:4.1.0-2build1` |
| `tesseract --version` | `tesseract 5.5.0`; `leptonica-1.86.0` |
| `tesseract --list-langs` | `List of available languages in ".../tessdata/" (3): ara, eng, osd` |
| Traineddata location | `/home/rawda-yassin/.cache/ocr-ci-03/tesseract-root/usr/share/tesseract-ocr/5/tessdata/{eng,ara}.traineddata` |
| Traineddata sizes and checksums | `eng.traineddata` 4,113,088 bytes, SHA-256 `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`; `ara.traineddata` 1,432,056 bytes, SHA-256 `e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729` |
| Python wrapper compatibility | In `local-ocr`: `pytesseract 0.3.13`, `get_tesseract_version()` returned `5.5.0`, `get_languages(config="")` returned `['ara', 'eng', 'osd']`; `create_engine("tesseract")` returned `TesseractEngine` with `version=5.5.0`, `langs=eng+ara`, `available=True` |
| Arabic language smoke test | Rendered `رقم الهاتف: 01012345678` with `NotoNaskhArabic-Regular.ttf` and English email with `DejaVuSans.ttf`; `pytesseract.image_to_string(..., lang="eng+ara")` returned both lines correctly |
| Test font | `ImageFont.truetype("DejaVuSans.ttf", 40)` resolved `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`; `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` size 742K; Noto Naskh Arabic and Liberation fonts also present |
| Benchmark font note | `/usr/share/fonts/truetype/freefont/FreeSerif.ttf` referenced by `ocr_bench/corpus.py` was not present on this host; `DejaVuSans`, `DejaVuSerif`, and Liberation fonts are present |

### Comparison with ADR 0002

ADR 0002 records engine selection evidence using **Tesseract 5.3.4** on Ubuntu 24.04 under WSL2, with `eng+ara` and noise-gated denoise. The audited local runtime is **Tesseract 5.5.0** on Ubuntu 26.04 with leptonica 1.86.0. This is a minor-version and OS-package difference. The major version and LSTM Tesseract 5 path match, the default language selection matches, the traineddata file sizes match the ADR's stated consequences (`eng` ~4.1 MB, `ara` ~1.4 MB), and the real-engine test passes. The traineddata packages are Ubuntu's `1:4.1.0-2build1` data (files dated 2019), which is the `tessdata` fast-model lineage used in the benchmark. No claim is made that the ADR's benchmark metrics were reproduced under 5.5.0; OCR-CI-05/06 should pin or record the exact Tesseract/language-data versions used in Integration CI and keep host provisioning consistent.

## 7. Version and reproducibility assessment

The repository's existing Python dependency strategy is **not fully reproducible** for the OCR runtime:

1. **Exact pins:** only `.github/requirements-ci.txt` uses exact `==` pins. Application, OCR extra, cloud, shared extras, and benchmark manifests use lower bounds only.
2. **Constraints / lockfiles / hashes:** no Python constraints file, lockfile, hash-checked install, or dependency freeze artifact convention exists. The new OCR extra is not referenced by any workflow or cache path.
3. **Observed resolution drift:** a fresh Python 3.12.15 install today resolved `torch==2.16.0+cpu`, `pymupdf==2.3`, and transitive `filelock==4.6.1`, while the preserved workspace `.venv` and local container baseline contain `torch==2.15.0+cpu`, `pymupdf==2.2`, `filelock==4.2.4`, and additional tooling packages. All tests passed under the fresh resolution, but CI installs are not byte-for-byte repeatable over time.
4. **Python and base-image drift:** CI specifies Python `"3.12"` via `actions/setup-python`, local runtime is 3.12.15, the existing `doppel-local-ci` image reports Python 3.12.16, and the Dockerfile uses the floating `python:3.12-slim` tag. Python 3.12 compatibility itself is verified; patch-level drift is a reproducibility consideration, not an environment blocker.
5. **Native versions and language data provenance:** native Tesseract, libtesseract, leptonica, traineddata, and fonts are not declared or pinned in repository dependency files (only package-name hints in `requirements-ocr.txt`). The verified runtime is Tesseract 5.5.0/leptonica 1.86.0 with Ubuntu package data `1:4.1.0-2build1`; checksums are recorded only in this report, not enforced by CI.
6. **Cache-key implications:** `actions/setup-python` caching currently keys the local jobs on root `requirements*.txt` and cloud on `cloud-backend/requirements.txt` plus `packages/dlp_core/pyproject.toml`. Any workflow that installs `local-backend/requirements-ocr.txt` must add that exact path to `cache-dependency-path`; otherwise a changed OCR pin would reuse a stale Python cache. If an OCR-enabled container target is added, Docker cache keys must include the Dockerfile, base image reference/digest, OCR requirements, and native package installation configuration.
7. **Python 3.12 compatibility:** all audited packages resolved as cp312 wheels/installations under Python 3.12.15; `pip check` passed; OCR deterministic and real-engine tests passed. `packages/dlp_core` declares `requires-python >=3.10`. No package required downgrading to support host Python 3.14, and Python 3.14 was not used.

### Smallest maintainable proposed configuration (not applied in this task)

- Keep the existing base manifests and lower-bound style; do not introduce a repository-wide lockframework or upgrade unrelated application packages.
- Treat `local-backend/requirements-ocr.txt` as the single OCR Python declaration. Fast CI and OCR Integration CI should install it after the base requirements; the benchmark manifest can later reference it with `-r ../requirements-ocr.txt` to remove the repeated OCR core lines.
- For OCR Integration CI reproducibility, explicitly pin or record the native runtime: choose an explicit Ubuntu runner/image (rather than relying on `ubuntu-latest` drift), install only `tesseract-ocr`, `tesseract-ocr-eng`, `tesseract-ocr-ara`, and `fonts-dejavu-core`, assert the expected Tesseract major/version contract and language list, and record traineddata checksums. If exact version matching with ADR 0002 (Tesseract 5.3.4) is required, select an Ubuntu 24.04-based job/container and document the chosen version; otherwise explicitly accept and verify the newer minor version. Do not create a new dependency-management framework.
- If Python-side drift becomes unacceptable after OCR-CI-05, the smallest scoped option is exact pins for the OCR-introduced packages (`pytesseract==0.3.13`, `Pillow==13.0.0`) with `numpy>=1.26` left shared with the base environment, documenting that the pins were validated under Python 3.12.15 and require deliberate review for future security updates. This report does not change those declarations.
- Add `local-backend/requirements-ocr.txt` (and any OCR-enabled Docker target inputs) to CI cache keys when workflows are updated in OCR-CI-04/05/06.

## 8. Security audit results

### Scanner and configuration

The existing CI scanner configuration and version were reused: `pip-audit==2.9.0`, installed from `.github/requirements-ci.txt` or by the workflow's `python -m pip install pip-audit==2.9.0` step. Audits used the same flags as `.github/scripts/dependency_report.py`:

```sh
pip-audit --path <site-packages> --format=json --progress-spinner=off
```

The reporter was invoked with the existing script and timeout:

```sh
PATH="<env>/bin:$PATH" python .github/scripts/dependency_report.py pip-audit \
  --component <component> --path "<env-purelib>" --timeout 300
```

The advisory service was reachable; raw `pip-audit` returned the expected exit 1 for findings and exit 0 for clean environments. No vulnerabilities were suppressed and no dependencies were upgraded in repository files. `pip-audit` emitted an environment warning about a pre-existing shell-level `.venv`; the explicit `--path` target was audited and package counts match the intended environments.

### Audit results

| Environment | Component | Resolved dependencies | Vulnerable packages | Advisory records | Result |
| --- | --- | ---: | ---: | ---: | --- |
| Fresh CI-equivalent default local (`local-default`, with pinned scanner) | `local-backend` | 112 | 1 | 3 | Findings: only `setuptools 78.1.0` (inherited) |
| OCR-enabled local (`local-ocr`, with pinned scanner) | `local-backend-ocr` | 114 | 1 | 3 | Same inherited `setuptools` findings; no new findings |
| Isolated OCR extra (`ocr-extra-only`) | `ocr-extra-only` | 5 | 0 | 0 | Clean (exit 0) |
| Preserved workspace `.venv` (supplementary existing-environment audit) | existing workspace | 138 | 3 | 37 | Existing inherited findings: `filelock`, `orjson`, `setuptools` |
| Native OCR packages | native prefix | n/a | not scanned | n/a | Local scanner unavailable; carried forward to OCR-CI-06 |

Package-set delta between default and OCR-enabled environments: only `pillow 13.0.0` and `pytesseract 0.3.13` were added; nothing was removed or changed; neither added package has a finding. The isolated OCR extra resolved `numpy 2.5.5`, `packaging 26.4` (pytesseract transitive), `pillow 13.0.0`, `pytesseract 0.3.13`, and pip; it is clean. `pip check` passed in all environments.

### Findings and advisory details

| Package | Installed | Environment / status | Advisory identifiers | Affected version / fixed version | Classification |
| --- | --- | --- | --- | --- | --- |
| `setuptools` | 78.1.0 | Default and OCR-enabled (inherited; required by `torch`; also CI build/tooling) | `PYSEC-2025-49` (aliases `GHSA-5rjg-fvgr-3xxf`, `BIT-setuptools-2025-47273`, `CVE-2025-47273`) | Installed 78.1.0; fixed 78.1.1 | Inherited, not OCR-introduced; report-only per existing policy |
| `setuptools` | 78.1.0 | Same | `PYSEC-2026-3447` (aliases `CVE-2026-59890`, `BIT-setuptools-2026-59890`, `GHSA-h35f-9h28-mq5c`) | Installed 78.1.0; fixed 83.0.0 | Inherited |
| `setuptools` | 78.1.0 | Same | `GHSA-xmj3-9gf7-h52w` | Installed 78.1.0; fixed 84.1.0 | Inherited |
| `filelock` | 4.2.4 | Preserved workspace `.venv` only; fresh resolution has 4.6.1 | 30 GHSA records including `GHSA-v72p-9mx4-gh3c` and the Task 05B set | Installed 4.2.4; fixed 4.2.12 or 4.3.0 depending on record | Existing inherited environment; not present in fresh CI-equivalent default |
| `orjson` | 3.13.0 | Preserved workspace `.venv` only; absent from fresh CI-equivalent default | `PYSEC-2026-4403` through `PYSEC-2026-4406` | No fixed version supplied in audit output | Existing inherited environment |
| `Pillow` | 13.0.0 | OCR-enabled environment and isolated extra | None | — | Clean; OCR-introduced package |
| `pytesseract` | 0.3.13 | OCR-enabled environment and isolated extra | None | — | Clean; OCR-introduced package |

The pip-audit JSON did not supply severity ratings; no severity is invented. Native packages (`tesseract-ocr 5.5.0-1build1`, `libtesseract5 5.5.0-1build1`, `libleptonica6 1.86.0-1`, traineddata packages `1:4.1.0-2build1`) could not be scanned with available local tools (no `trivy`, `grype`, `syft`, or `osv-scanner` executable on the host). No OCR-enabled container target exists yet. Native package and container scanning should use the existing pinned Trivy 0.77.0 workflow in OCR-CI-06 rather than ad-hoc suppression.

## 9. Actual test execution results

All commands below used the isolated Python 3.12 environments. Durations are local-host observations, not GitHub-hosted guarantees. Feature flag `DLP_OCR_ENABLED` remained unset (default false) for the workflow-equivalent runs; tests that exercise OCR monkeypatch it inside the test. The local full-suite commands set the existing CI environment `DLP_VAULT_PERSIST=false` and `DLP_FILE_STRICT=false`.

| ID | Exact command (working directory) | Environment / feature flag | Collected | Passed | Failed | Skipped / deselected | Skip reasons | Collection errors | Duration |
| --- | --- | --- | ---: | ---: | ---: | --- | --- | ---: | ---: |
| A | `DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false <local-default>/bin/python -m pytest -q --strict-markers -m "not postgres"` (`local-backend`) | Fresh default, Python 3.12.15; `DLP_OCR_ENABLED` unset/false | 742 tests + 1 module skip | 729 | 0 | 14 skipped | 1 × `tests/test_ocr_pdf.py:15: could not import 'PIL': No module named 'PIL'`; 13 × `test_bakeoff.py` tests because bake-off eval data `tier2_v1/holdout_v1/dev_v1/candidates.example` not present | 0 | 18.99 s |
| B | `<cloud>/bin/python -m pytest -q --strict-markers -m "not postgres"` (`cloud-backend`) | Fresh cloud, Python 3.12.15; no OCR flags; no Torch/PyMuPDF | 153 (1 deselected) | 152 | 0 | 0 skipped; 1 deselected (`postgres`) | PostgreSQL test deselected by marker by design; 5 existing deprecation warnings | 0 | 16.68 s |
| C | `<local-default>/bin/python -m pytest -q --strict-markers` (`packages/dlp_core`) | Fresh default, Python 3.12.15; shared core | 492 | 479 | 0 | 13 skipped | All 13: `test_bakeoff.py` lines 42–183, bake-off eval data not present | 0 | 7.40 s |
| D | `<local-ocr>/bin/python -m pytest -q --strict-markers tests/test_ocr_scaffold.py tests/test_ocr_pdf.py -rs` (`local-backend`) | Fresh OCR Python extra, Python 3.12.15; **no native Tesseract**; `DLP_OCR_ENABLED` unset/false (tests monkeypatch) | 42 | 41 | 0 | 1 skipped | `tests/test_ocr_pdf.py:347: tesseract not installed` | 0 | 4.59 s |
| E1 | With `PATH`, `LD_LIBRARY_PATH`, `TESSDATA_PREFIX` pointing to verified Tesseract prefix: `<local-ocr>/bin/python -m pytest -q --strict-markers tests/test_ocr_pdf.py -rs` (`local-backend`) | Fresh OCR Python extra + native Tesseract 5.5.0 `eng+ara`; `DLP_OCR_ENABLED` unset/false (test monkeypatches True) | 32 | 32 | 0 | 0 | None; includes real Tesseract test | 0 | 14.71 s |
| E2 | Same native env, plus `DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false`: `<local-ocr>/bin/python -m pytest -q --strict-markers -m "not postgres"` (`local-backend`) | Fresh OCR + native Tesseract; default-off OCR flag | 774 | 761 | 0 | 13 skipped | 13 × `test_bakeoff.py` eval data not present | 0 | 28.14 s |
| E3 | Same native env: `<local-ocr>/bin/python -m pytest -q --strict-markers tests/test_ocr_pdf.py::test_real_tesseract_masks_a_rendered_scan -rs` (`local-backend`) | Fresh OCR + native Tesseract; test enables OCR via monkeypatch | 1 | 1 | 0 | 0 | None | 0 | 6.80 s |

Additional diagnostics: rerunning A and C with `-rs` confirmed the skip reasons above with identical outcomes (`729 passed, 14 skipped in 17.99s`; `479 passed, 13 skipped in 6.83s`). `--collect-only` confirmed 742 local items, 153 cloud items (1 deselected), 492 `dlp_core` items, and 42 OCR items.

Classification: there were no application failures and no collection errors in any executed suite. The default-environment OCR PDF skip is an environment/dependency gap (`Pillow` absent from base requirements and Fast CI), not an OCR application failure. The D real-engine skip is the intended optional-native guard when Tesseract is absent. Once native requirements and Python extras are present, all 32 OCR PDF tests and the full 761-test local suite pass. No OCR security regression was exposed by the executed tests; application-level OCR security review remains with the OCR feature owner.

## 10. Existing versus OCR-introduced issues

| Issue | Origin | Impact / owner | Action in this task |
| --- | --- | --- | --- |
| Fast CI installs root requirements but not `requirements-ocr.txt`, so `test_ocr_pdf.py` skips entirely due missing `PIL` | Existing CI gap exposed by OCR merge | Deterministic OCR tests silently absent from Fast CI; CI owner | Documented; recommend OCR-CI-04 install OCR Python deps and update test selection/marker |
| Real Tesseract test is guarded only by `shutil.which`/`importorskip`, with no dedicated marker or JUnit execution check | OCR-introduced test design gap | Real-engine test can skip without failing a mandatory gate; OCR/CI owner | Documented; recommend marker + mandatory JUnit verification in OCR-CI-05 |
| OCR dependencies/native runtime not provisioned in Integration CI or containers | OCR integration gap | Real OCR path unverified in hosted CI/container; CI owner | Documented; recommend OCR-CI-05/06 |
| `requirements-ocr.txt` and benchmark list duplicate Pillow/numpy/pytesseract declarations | Existing F3 source duplication | Drift risk only; maintenance owner | Documented; propose benchmark include `-r ../requirements-ocr.txt` later |
| Unpinned Python lower bounds, floating `python:3.12-slim`/`ubuntu-latest`, no native/traineddata pins or checksums | Pre-existing repository-wide reproducibility limitation, extended to OCR native runtime | Resolution drift and native version drift (observed Tesseract 5.5.0 vs ADR 5.3.4); owners | Documented; propose smallest scoped pins/verification for OCR-CI-05/06; no version changes applied |
| `setuptools 78.1.0` advisories (3 records) | Pre-existing inherited dependency (required by Torch) | Inherited, also in default and OCR env; security owner per Task 05B report-only policy | Reported without suppression; no unrelated dependency upgrade |
| Existing workspace `.venv` has `filelock 4.2.4` (30 records), `orjson 3.13.0` (4), `setuptools` (3) | Pre-existing workspace environment | Inherited; fresh CI resolution has fixed `filelock 4.6.1` and dropped `orjson`; prior Task 05B baseline | Reported; preserved `.venv`, no changes |
| Native package/container vulnerability scan unavailable locally | Environment/tooling limitation; no OCR container target exists | Must be covered by OCR-CI-06 Trivy workflow; CI/security owner | Recorded exact native versions/checksums; deferred with explicit owner |
| OCR application-level security findings (including visual PII gaps and pending real-scan validation per ADR 0002) | OCR feature owner | Not changed, not fixed, and not folded into CI dependency audit | Preserved as feature-owner scope |

## 11. Recommended CI integration architecture

### Fast CI (OCR-CI-04)

- Keep Python 3.12 and the existing root local dependency installation, CPU Torch index, and environment variables.
- Add `pip install -r local-backend/requirements-ocr.txt` to the `local-backend` job so `Pillow`, `numpy`, and `pytesseract` are present for deterministic/fake-engine coverage. Native Tesseract is explicitly **not** installed in Fast CI.
- Update `actions/setup-python` `cache-dependency-path` to include `local-backend/requirements-ocr.txt` alongside the root requirements. The cache key must change whenever OCR Python declarations change.
- Register a dedicated marker, for example `ocr_native: requires native Tesseract and language data`, in the pytest configurations (local, cloud, and shared `dlp_core` maintain the same marker set), and mark `test_real_tesseract_masks_a_rendered_scan` with it (the existing `shutil.which`/`importorskip` guards can remain for developer ergonomics). Fast CI should run the workflow-equivalent command with `-m "not postgres and not ocr_native"` so deterministic OCR tests are guaranteed to collect and run while native tests are excluded by policy rather than by accidental skip.
- Keep the existing `dependency_report.py pip-audit --component local-backend` step after installing the OCR extra; it will audit the OCR-enabled Fast environment. Do not suppress findings or upgrade unrelated packages.
- Add a deterministic execution check if desired (JUnit or collection guard) confirming `tests/test_ocr_pdf.py` and `tests/test_ocr_scaffold.py` are collected and passed, so a future missing-Pillow regression cannot silently skip the module again.

### OCR Integration CI (OCR-CI-05)

- Extend the existing `local-integration` job rather than changing the required-check graph: keep Python 3.12, install base requirements plus `local-backend/requirements-ocr.txt`, install native packages with explicit commands such as:
  `sudo apt-get update && sudo apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara fonts-dejavu-core`
  (the dependency may also install `tesseract-ocr-osd`; it is not relied upon). Do not install PaddleOCR, RapidOCR, docTR/OnnxTR, MLflow, or all benchmark engines.
- Verify native runtime before tests: `tesseract --version`, `tesseract --list-langs` contains both `eng` and `ara`, Python wrapper reports version/languages, `create_engine("tesseract")` succeeds with `eng+ara`, and `ImageFont.truetype("DejaVuSans.ttf", ...)` resolves. Record exact package versions and traineddata checksums in logs/artifacts.
- Select deterministic + real OCR tests in the integration selection (e.g. `-m "postgres or integration or contract or ocr_native"` or a separately approved marker selection) and emit JUnit XML. Verify mandatory real-engine execution by parsing JUnit XML for `test_real_tesseract_masks_a_rendered_scan` and requiring it to be present once with no `failure`, `error`, or `skipped` child, analogous to the existing cloud PostgreSQL JUnit verifier. Add a check for the deterministic OCR tests as well so a missing OCR Python extra cannot hide them.
- Add an OCR-specific pip-audit step using the existing `dependency_report.py` component name `local-backend-ocr` after the OCR environment is installed; keep it report-only per the existing policy. Native package/container scanning belongs in OCR-CI-06 using pinned Trivy 0.77.0.
- Keep `DLP_OCR_ENABLED` default-off in the workflow environment; tests explicitly enable it in their fixtures. Do not enable OCR by default or change application behavior.

### Separate OCR-enabled container target (OCR-CI-06)

A separate OCR-enabled local container target is **justified** but should remain optional and separate from the default local image. Repository evidence: OCR is default-off, its Python extra is explicitly optional, ADR 0002 says installers ship Tesseract + traineddata + Pillow, and the current local/cloud Dockerfiles deliberately exclude OCR/native dependencies. Adding Tesseract, traineddata, and fonts to the default image would increase size and native attack surface for users who never enable OCR, while a dedicated `local-ocr` target (or clearly named build stage based on a pinned digest) can be built and scanned by OCR-CI-06 and exercised by OCR Integration CI. The OCR target should install only `requirements-ocr.txt` plus the native Tesseract packages and `fonts-dejavu-core`; it must not install benchmark engines. If the team instead decides the product installer must ship OCR capability, document that decision separately and still keep benchmark dependencies isolated.

### Cache keys and dependency audit placement summary

- Fast CI local Python cache: root `requirements.txt` (or `requirements*.txt` matching root) plus `local-backend/requirements-ocr.txt`; preserve setup-python Python version in the cache key automatically.
- OCR Integration CI local cache: same inputs; native apt install is outside pip cache and should be pinned in the job/image; container build cache must include Dockerfile/base digest/OCR requirements.
- Benchmark environment cache (if ever CI-run, not normal CI): `local-backend/ocr_bench/requirements.txt` and `local-backend/requirements-ocr.txt` if referenced.
- Audit placement: existing Fast `local-backend` pip-audit step covers default+OCR Python after OCR-CI-04; add `local-backend-ocr` pip-audit in OCR Integration CI; apply Trivy/OS package scanning to the OCR container target in OCR-CI-06. Preserve report-only findings policy and fail-closed handling for scanner execution/incomplete results.

## 12. Risks and unresolved blockers

- **Hosted validation not performed:** all test, native, and audit results are local on Ubuntu 26.04/x86_64 with user-space Tesseract extraction. GitHub-hosted runner behavior (especially package availability and exact Tesseract version) is not claimed.
- **Tesseract version drift:** verified 5.5.0/leptonica 1.86.0 differs from ADR 0002's 5.3.4 benchmark environment. Real tests pass and Arabic/English smoke checks pass, but benchmark metrics are not re-established under 5.5.0; OCR-CI-05/06 must choose and verify an explicit native version.
- **Native package/container security scanning unavailable locally:** no local native vulnerability scanner or OCR container target exists; carried forward to OCR-CI-06.
- **Python resolution drift:** lower-bound manifests and floating base tags allow future installs to differ from the audited versions (torch/pymupdf/filelock already differed between workspace `.venv` and fresh environments). Pinning policy should be decided before claiming exact reproducibility.
- **Inherited setuptools advisories:** three records remain report-only in default and OCR environments; no remediation was applied in this task and no severity is asserted beyond pip-audit output.
- **OCR application security review:** visual/application-level findings, real-scan validation, and ADR open items remain with the OCR feature owner; this CI audit did not modify OCR detection/redaction behavior.
- **External testing remains inactive:** verifier scaffolding is preserved, but no external repository or job is activated; Deep Testing remains unchanged.

None of these is a blocker to preparing Fast CI/Integration CI changes in OCR-CI-04/05; the main unresolved decisions are the native version pin/runner strategy and mandatory JUnit verification wording.

## 13. Acceptance criteria for OCR-CI-04

OCR-CI-04 can be accepted when:

1. The Fast CI `local-backend` job explicitly installs `local-backend/requirements-ocr.txt` (or an equivalently documented minimum deterministic OCR dependency set) in Python 3.12 after the existing local requirements, with no native Tesseract installation and no benchmark engines.
2. The setup-python cache dependency path includes `local-backend/requirements-ocr.txt`, so OCR dependency changes invalidate the cache.
3. Deterministic OCR tests (`tests/test_ocr_scaffold.py` and the deterministic tests in `tests/test_ocr_pdf.py`) collect and execute in Fast CI with no missing-`PIL`/`numpy` skip and no collection error; the recorded result distinguishes deterministic tests from the excluded real-engine test.
4. A native-engine marker (for example `ocr_native`) is registered in the relevant pytest configurations and applied to `test_real_tesseract_masks_a_rendered_scan`; Fast CI excludes that marker explicitly rather than depending on `tesseract` being absent.
5. The existing local-backend pip-audit step runs against the OCR-enabled Fast environment using `pip-audit==2.9.0` and `dependency_report.py`; findings remain report-only and no suppression or unrelated upgrade is introduced.
6. No application behavior, OCR detection/redaction logic, default-off `DLP_OCR_ENABLED` behavior, security policy, required-check gate, Integration CI workflow, or benchmark environment is changed in OCR-CI-04.
7. Local validation and the Fast CI workflow definition agree on the exact pytest command, marker expression, environment variables, and Python 3.12 runtime; documentation and test evidence record passed/failed/skipped counts and collection errors.
8. Existing Fast CI non-OCR tests and required-check aggregation remain intact and fail-closed; no claims are made for hosted execution until an actual workflow run is recorded.
