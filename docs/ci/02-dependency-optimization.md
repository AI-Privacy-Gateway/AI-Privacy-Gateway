# 02 — Cloud dependency optimization

- **Date:** 2026-12-13
- **Scope:** Task 02 only. Fast CI and Integration CI remain combined in `.github/workflows/ci.yml`.
- **Implementation state:** Implementation-complete and fully locally runtime-validated.
- **Workflows inspected:** `.github/workflows/ci.yml` and Task 01 baseline.
- **Workflows changed:** `.github/workflows/ci.yml` only. `testing-gate.yml` was not modified.

## Previous dependency installation architecture

Before this task, both the local and cloud Python jobs installed CPU PyTorch explicitly, then installed the repository-root `requirements.txt` union:

- CPU PyTorch via `pip install torch --index-url https://download.pytorch.org/whl/cpu`
- Repository-root `requirements.txt`, which includes both service and model dependencies

The cloud job therefore installed packages that are only needed by the local Tier 2 model runtime: `torch`, `gliner2`, `transformers`, and `sentence-transformers`. The setup-python cache key was `requirements*.txt`, which matched the root file but did not accurately represent the service requirements or shared package metadata.

## Dependency audit findings

### Cloud runtime dependencies

`cloud-backend/requirements.txt` provides the cloud runtime and test dependencies:

- FastAPI and Uvicorn
- Pydantic
- pytest and httpx
- SQLAlchemy and Alembic
- psycopg binary
- editable `dlp_core` base package

The package metadata declares `cryptography` as the base dependency. It is therefore resolved through the editable `dlp_core` install.

### Cloud test dependencies

Existing cloud tests use pytest, FastAPI's TestClient/httpx, SQLAlchemy, Alembic, and psycopg for the PostgreSQL test. These are all present in `cloud-backend/requirements.txt`. No additional test dependency configuration was needed.

### Model dependency exclusion

Cloud application imports do not import PyTorch or model runtimes. `dlp_core.policy` and `dlp_core.features` are base-package imports. Tier 2 imports are lazy and remain in the `tier2` optional extra in `packages/dlp_core/pyproject.toml`.

`cloud-backend/tests/test_dlp_core_import.py` verifies:

- the cloud requirements file excludes the four model package names
- `dlp_core.policy` imports with `torch` blocked

No `cloud-backend` application or test source requires direct imports of `torch`, `transformers`, `gliner2`, or `sentence-transformers`.

### Relative editable path

Installing from `cloud-backend` with `pip install -r requirements.txt` resolves `-e ../packages/dlp_core` correctly. The resulting `dlp-core==0.1.0` editable installation was successful in clean Python 3.12 and Python 3.14 validation environments.

## New cloud dependency architecture

The cloud job now:

1. Uses `actions/setup-python` with cache inputs for:
   - `cloud-backend/requirements.txt`
   - `packages/dlp_core/pyproject.toml`
2. Runs `pip install -r requirements.txt` with `cloud-backend` as the working directory.
3. Does not install CPU PyTorch or any model runtime.
4. Keeps `pytest -q`, PostgreSQL 16 service configuration, `TEST_POSTGRES_URL`, and the mandatory required-checks gate unchanged.

The local backend installation remains unchanged. Extension, dashboard, and website jobs remain unchanged.

## Required dependencies

### Runtime

- fastapi
- uvicorn[standard]
- pydantic
- sqlalchemy
- alembic
- psycopg[binary]
- cryptography, through the `dlp_core` base package
- editable `dlp-core` package

### Test and integration

- pytest
- httpx
- PostgreSQL driver and SQLAlchemy/Alembic support already used by PostgreSQL tests

No additional CI-only test requirements file was introduced.

## Model dependency exclusion verification

A clean Python 3.12 environment had no importable distributions/specifications for:

- `torch`
- `transformers`
- `gliner2`
- `sentence_transformers`

Relevant application and policy imports succeeded, `pip check` passed, and the cloud model-runtime import test passed.

## Cache configuration changes

The cloud job cache dependency path was changed from the inaccurate `requirements*.txt` glob to two explicit inputs:

- `cloud-backend/requirements.txt`
- `packages/dlp_core/pyproject.toml`

The local job's cache and installation configuration were not changed.

## Files modified

- `.github/workflows/ci.yml`
- `docs/ci/02-dependency-optimization.md`

No application logic, tests, feature flags, privacy behavior, `testing-gate.yml`, or additional workflow files were changed.

## Validation commands

- Clean virtual environment: `python3 -m venv /tmp/doppel-cloud-task02`
- Cloud install: `cd cloud-backend && python -m pip install -r requirements.txt`
- Dependency check: `python -m pip check`
- Cloud import checks: `create_app`, `dlp_core.policy` and model-package specification checks
- Collection: `python -m pytest --collect-only -q`
- Suite without PostgreSQL URL: `python -m pytest -q`
- PostgreSQL test: `TEST_POSTGRES_URL=... python -m pytest -q tests/test_postgres.py`
- Full suite with PostgreSQL URL: `TEST_POSTGRES_URL=... python -m pytest -q`
- Python 3.12 container install and full suite: `python:3.12-slim` with the PostgreSQL 16 test database
- Workflow YAML parse with PyYAML
- `git diff --check`
- `git diff` review

`actionlint` was not available on `PATH` and was not installed.

## Actual test results

### Clean environment, Python 3.14.4

- `pip check`: passed, no broken requirements
- Installed distributions: 39
- Model runtime specifications: all absent (`torch`, `transformers`, `gliner2`, `sentence-transformers`)
- Cloud collection: 153 tests collected
- Suite without `TEST_POSTGRES_URL`: 152 passed, 1 skipped
- Explicit PostgreSQL test: 1 passed
- Full suite with PostgreSQL URL: 153 passed

The Python 3.14.4 run was useful local validation, while the exact CI runtime was separately validated with Python 3.12.

### Clean Python 3.12 container matching CI

- `pip check`: passed
- Installed distributions: 39
- Model runtime specifications: all absent
- Collection: 153 tests collected
- Full suite with PostgreSQL 16: 153 passed, 6 warnings
- PostgreSQL test executed and passed; it was not skipped

### PostgreSQL validation

PostgreSQL 16 was started in an isolated Docker container with synthetic `doppel/doppel` credentials and a synthetic `doppel_test` database. The integration test passed.

## Baseline comparison

Task 01 did not execute the cloud pytest suite, so there is no prior local executable test baseline in the documentation. The new environment result is therefore compared against collection/runtime observations available in this task:

- Before environment with no `TEST_POSTGRES_URL`: 152 passed, 1 skipped
- New environment with isolated PostgreSQL URL: 153 passed, 0 skipped
- Collected test count: 153
- The additional passing test is `test_postgres.py::test_postgres_end_to_end`

Full equivalence with an earlier baseline cannot be claimed, but the complete existing cloud suite now passed under the optimized environment.

## Measured installation comparison

Both measurements used a clean `python:3.12-slim` container.

| Architecture | Installed distributions | Measured install time |
| --- | ---: | ---: |
| Previous root union + explicit CPU PyTorch | 97 | 311 seconds |
| Cloud-specific requirements | 39 | 51 seconds |

Observed reduction:

- 58 fewer installed distributions
- 260 seconds fewer in the isolated measurement
- 83.6% lower elapsed install time

These are local Docker measurements, not GitHub-hosted runner guarantees. They demonstrate the dependency-architecture reduction without claiming runner-network or cache performance from GitHub Actions.

## Remaining blockers

- `actionlint` was unavailable locally, so it was not run.
- GitHub-hosted runner behavior, runner cache behavior, and exact runner package timing were not observed.
- Local validation used synthetic credentials and an isolated database, not production data or credentials.

No application or test blocker remains for the cloud lightweight environment.

## Recommendations for Task 03

Task 03 may proceed with the established cloud dependency split. Recommended follow-up scope:

- Separate Fast CI and Integration CI only as a new workflow-design task, not as an edit to this implementation.
- Preserve `test_postgres.py` in an explicit required PostgreSQL integration job.
- Keep service-specific caches and installs service-specific.
- Continue to leave local, extension, dashboard, website, and `testing-gate.yml` behavior outside the split until Task 03 explicitly defines it.
