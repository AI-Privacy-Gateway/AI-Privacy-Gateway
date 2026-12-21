# 03A — Test classification and execution contract

- **Date:** 2026-12-13
- **Scope:** test inventory, pytest classification, Fast CI and Integration CI execution contracts.
- **Change boundary:** three pytest configurations and justified marker placement: `integration` only on infrastructure tests, `contract` per test, and descriptive module markers unchanged.
- **Not changed:** `.github/workflows/ci.yml`, `.github/workflows/testing-gate.yml`, application logic, dependencies, test assertions, feature flags, or Deep Testing configuration.

## Summary

Task 03A establishes an executable, node-ID-verifiable split while keeping every test previously collected by existing CI accounted for.

- The five pytest markers are registered consistently in all three Python pytest configurations.
- Existing unclassified tests remain eligible for Fast CI.
- `security`, `contract`, `regression`, and `integration` do not remove tests from Fast CI.
- Only `postgres` excludes a test from the Fast CI marker expression.
- `integration` is reserved for tests that require real infrastructure; in this repository that is only `cloud-backend/tests/test_postgres.py`.
- `contract` is applied per test to explicit API/data/cross-component contract tests, not module-wide.
- Fast CI retains all non-PostgreSQL tests, including descriptive security, regression, and contract markers.
- Integration CI selects real-infrastructure tests plus per-test contract tests.
- Local Fast CI continues to collect `packages/dlp_core` through `local-backend/pytest.ini`; it is not collected a second time by that job.
- No test assertion or application behavior was changed.

## Existing test inventory

### Local backend CI suite

Working directory: `local-backend`

Original CI collection command:

```sh
pytest -q
```

This suite uses `local-backend/pytest.ini`, whose `testpaths = tests ../packages/dlp_core` preserves collection of both local API tests and the shared dlp_core suite.

Validated original collection: **742 test nodes**.

Environment values used by the existing CI job:

```text
DLP_VAULT_PERSIST=false
DLP_FILE_STRICT=false
```

The local conftest also defaults `DLP_TIER2_ENABLED=false` and `DLP_WARM_TIER2=false`. Tier 2 tests use synthetic fake models or subprocess configuration checks. No real model download is required.

Test groups collected here:

- Local API and endpoint tests: detect, mask, demask, mapping, file processing, multimodal, OCR/OXML/image scaffolds, policy API, cloud sync, observability.
- Deterministic security/privacy tests: install-token and origin checks, CORS, permission handling, PII absence in logs.
- Shared dlp_core engine tests: core, detection, merge, residual, routing, storage, vault, Tier 1, Tier 2 fake-model tests, Tier 3 scaffold, and evaluation helpers.
- Contract tests: local/cloud policy catalog, feature flags, eval-case format, red-team contract, cloud import behavior.
- Regression/characterization tests: frozen holdout bytes and `/mask` characterization.
- No real PostgreSQL test is present in this suite.

### Standalone shared dlp_core suite

Working directory: `packages/dlp_core`

Diagnostic collection command:

```sh
pytest --collect-only -q
```

Validated collection: **492 test nodes**. This is a package-level diagnostic suite. It is also the 492-node subset represented in the local backend CI suite and must not be added to local CI as a second collection.

### Cloud backend CI suite

Working directory: `cloud-backend`

Original CI collection command:

```sh
pytest -q
```

Validated collection: **153 test nodes**.

Fixtures use a fresh temporary SQLite database per test. `conftest.py` sets tenant/admin/enrollment credentials and removes Anthropic and optional cloud feature environment variables. No network call is required by the normal control-plane tests.

Test groups:

- Authentication and route authorization.
- Credential role separation.
- Tenant isolation.
- Policy and tenant configuration.
- Audit and fleet endpoints.
- Agent feature flags with mocked/excluded external provider behavior.
- SQLite/Alembic production-path tests.
- Cloud import verification proving model runtimes are absent.
- Real PostgreSQL end-to-end test in `tests/test_postgres.py`.

## Fixtures and execution dependencies

### Local

- Root `local-backend/conftest.py` sets vault persistence, strict file handling, Tier 2 enablement, and warm loading before app imports.
- Test-only fixtures and mocks replace models, cloud sync behavior, vaults, and pipeline components where real model or service infrastructure would otherwise be required.
- Synthetic email, card, phone, file, conversation, and key data is used.
- `test_audit_events.py` dynamically skips strict degraded-response coverage if Tier 2 is available, because the test interprets that response as coverage being complete.
- No test uses real external HTTP in the current Fast suite; gateway observability asserts that gateway stubs make no network call.

### Cloud

- `tests/conftest.py` creates isolated SQLite databases and fresh TestClient applications.
- PostgreSQL is the only test dependency that requires a real external database.
- Anthropic API and agent feature flags are removed/disabled except in tests that explicitly enable synthetic feature behavior.
- No real model download is used by the cloud suite.
- The optimized Task 02 environment contains no importable PyTorch, Transformers, GLiNER2, or Sentence Transformers distributions.

### PostgreSQL

Required environment variable:

```text
TEST_POSTGRES_URL
```

PostgreSQL 16 service contract:

```text
POSTGRES_USER=doppel
POSTGRES_PASSWORD=doppel
POSTGRES_DB=doppel_test
URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test
```

The URL must point to an empty database. The test drops views/tables it owns and recreates schema through Alembic.

## Existing skip conditions

| Suite/location | Existing condition | Observed CI effect |
| --- | --- | --- |
| `packages/dlp_core/test_bakeoff.py` | Module is skipped unless `eval/tier2_v1.jsonl`, `eval/holdout_v1.jsonl`, `eval/dev_v1.jsonl`, and `eval/candidates.example.json` exist. | 13 tests skipped; those files are absent. This is existing behavior, not a new skip. |
| `cloud-backend/tests/test_postgres.py` | `skipif(not TEST_POSTGRES_URL)`. | 1 skipped without `TEST_POSTGRES_URL`; 1 passed with a real PostgreSQL URL. |
| `local-backend/tests/test_security.py` | Two permission tests are skipped on Windows (`sys.platform == win32`). | Linux CI does not skip them; no skip on the validated environment. |
| `local-backend/tests/test_audit_events.py` | `pytest.skip` if Tier 2 makes strict degraded coverage complete. | Does not skip with the existing Tier 2-disabled Fast environment. It remains an existing conditional skip. |
| Testing gate red-team/eval behavior | Existing workflow may accept an empty marker selection or successful scaffold skip. | Not modified; Deep Testing remains outside this task. |

No `pytest.importorskip` usage was found in the Python suites. No new skip condition was introduced.

## Marker definitions

Registered identically in:

- `local-backend/pytest.ini`
- `cloud-backend/pytest.ini`
- `packages/dlp_core/pytest.ini`

```text
integration: requires cross-component or real integration infrastructure
postgres: requires a real PostgreSQL instance
contract: verifies an API or data contract
security: deterministic security and privacy coverage
regression: covers a previously identified defect or characterization
```

## Conservative classification decisions

The following module-level marks are execution-descriptive and minimal:

| Area | Marker | Rationale |
| --- | --- | --- |
| Local `test_security.py` | `security` (module) | Deterministic token, origin, CORS, permission and browser isolation tests. |
| Local `test_no_pii_in_logs.py` | `security` (module) | Synthetic PII must never appear in production-formatted logs. |
| Local `test_policy_contract.py` | `contract` (per test, 3 nodes) | Cross-component cloud/local policy catalog contract. |
| Local `test_policy_api.py` | none | In-process FastAPI route tests; no external infrastructure and no explicit cross-component contract marker. |
| Local `test_api.py` | none | In-process API tests through TestClient; no running service is required. |
| Local `test_mask_characterization.py` | `regression` (module) | Locks observable route shape and previously characterized behavior; no infrastructure marker. |
| Cloud `test_auth.py` | `security` (module) | Authentication protection and key/origin security tests. |
| Cloud `test_credentials.py` | `security` (module) | Credential role and privilege separation. |
| Cloud `test_isolation.py` | `security` (module) | Tenant data isolation. |
| Cloud `test_endpoints.py` | none | Fleet API behavior through FastAPI and temporary SQLite; no infrastructure or contract marker. |
| Cloud `test_validation.py` | none | In-process API input and data validation tests; remain in Fast CI without duplicate Integration selection. |
| Cloud `test_production.py` | none | Alembic, schema, audit and time-series tests on temporary SQLite; no infrastructure marker. |
| Cloud `test_dlp_core_import.py` | `contract` (per test, 2 nodes) | Cloud/package import and requirements contract. |
| Cloud `test_postgres.py` | `integration`, `postgres` (module) | The only test that requires real infrastructure: PostgreSQL 16, Alembic and production API behavior. |
| dlp_core `test_vault_hardening.py` | `security` (module) | Vault and keystore security behavior. |
| dlp_core `test_routing_storage.py` | `security` (module) | Storage, audit, BLOCK and demasking security behavior. |
| dlp_core `test_features.py` | `contract` (per test, 16 nodes) | Feature registry contract. |
| dlp_core eval `test_case_format.py` | `contract` (per test, 23 nodes) | Typed synthetic evaluation case-format contract. |
| dlp_core eval `test_redteam.py` | `security` (module), `contract` (per test, 18 nodes) | Deterministic red-team leak-contract behavior. |
| dlp_core `test_holdout_frozen.py` | `regression` (module) | Locks frozen holdout bytes. |

No filename-only classification was used. All classifications follow test implementation and fixture behavior. After review, no module declares `integration` or `contract` in `pytestmark`: `integration` appears only on `test_postgres.py`, and `contract` is attached to explicit test functions.

Unclassified tests remain unclassified and remain eligible for Fast CI.

## Fast CI execution contract

Fast CI excludes only tests marked `postgres`.

### Local backend fast tests

Working directory: `local-backend`

```sh
DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
  ../.venv/bin/pytest -q -m "not postgres"
```

Preserved shared suite command context:

```text
pytest.ini testpaths = tests ../packages/dlp_core
```

Do not also run `packages/dlp_core` as another local CI step.

### Shared dlp_core fast tests

Working directory: `packages/dlp_core`

```sh
../../.venv/bin/pytest -q -m "not postgres"
```

This standalone command is primarily an executable package contract. Normal local CI should continue collecting dlp_core through `local-backend/pytest.ini` to avoid duplicate collection.

### Cloud backend fast tests

Working directory: `cloud-backend`

```sh
../.venv/bin/python -m pytest -q -m "not postgres"
```

Do not set `TEST_POSTGRES_URL` in Fast CI. The PostgreSQL test will be deselected by marker rather than silently skipped. No model download or PyTorch stack is required.

The cloud environment must use `cloud-backend/requirements.txt`; Task 02's optimized 39-distribution environment is preserved.

## Integration CI execution contract

Integration CI uses only marker selection plus infrastructure setup.

Marker expression:

```text
postgres or integration or contract
```

### PostgreSQL integration tests

Working directory: `cloud-backend`

```sh
TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test \
  ../.venv/bin/python -m pytest -q tests/test_postgres.py
```

PostgreSQL marker selection:

```sh
TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test \
  ../.venv/bin/python -m pytest -q -m "postgres or integration or contract"
```

The PostgreSQL test is collected and executed because `TEST_POSTGRES_URL` is set. An integration command that collects zero tests is not a successful contract.

### Existing cross-component and feature integration tests

Working directory: `local-backend`

```sh
DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
  ../.venv/bin/pytest -q -m "postgres or integration or contract"
```

Working directory: `packages/dlp_core`

```sh
../../.venv/bin/pytest -q -m "postgres or integration or contract"
```

Working directory: `cloud-backend`

```sh
TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test \
  ../.venv/bin/python -m pytest -q -m "postgres or integration or contract"
```

The cloud Integration command reuses existing API, Alembic, SQLite/SQLAlchemy, contract and PostgreSQL tests; it does not add replacement suites.

## Collection comparison

Exact node-ID set comparisons, not only totals:

| Suite | Original collected | Fast CI collected | Integration CI collected | Both stages | Neither |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local backend including shared dlp_core | 742 | 742 | 60 (682 deselected) | 60 | 0 |
| Standalone dlp_core diagnostic suite | 492 | 492 | 57 (435 deselected) | 57 | 0 |
| Cloud backend | 153 | 152 (1 deselected) | 3 (150 deselected) | 2 | 0 |

For cloud, the 3 Integration nodes include `test_postgres.py` plus 2 per-test contract nodes already eligible in Fast; therefore 2 overlap nodes are intentional. The PostgreSQL node is excluded from Fast and included in Integration only. Without PostgreSQL, the marker expression selects only those 2 contract nodes.

The standalone dlp_core suite is not an extra local CI owner. It is shown separately for package-level verification and to prove the 492-node shared suite remains intact.

## Exact marker-selection counts

- Local Fast: `742/742` collected, `0` deselected.
- Local Integration: `60/742` collected, `682` deselected.
- Standalone dlp_core Fast: `492/492` collected, `0` deselected.
- Standalone dlp_core Integration: `57/492` collected, `435` deselected.
- Cloud Fast: `152/153` collected, `1` deselected.
- Cloud Integration with PostgreSQL: `3/153` collected, `150` deselected.
- Cloud Integration without PostgreSQL: `2/153` collected, `151` deselected.

## Coverage preservation verification

Set comparisons against baseline node IDs returned:

- Local baseline/updated: 742 baseline, 742 updated, 0 added, 0 removed.
- Cloud baseline/updated: 153 baseline, 153 updated, 0 added, 0 removed.
- dlp_core baseline/updated: 492 baseline, 492 updated, 0 added, 0 removed.

Coverage set results:

- Local: every original node is in Fast; 60 per-test contract nodes are duplicated in Integration; 0 nodes absent from both.
- dlp_core: every original node is in Fast; 57 per-test contract nodes are duplicated in Integration; 0 nodes absent from both.
- Cloud: 152 original nodes are in Fast and 3 are in Integration; the one PostgreSQL node is in Integration but excluded from Fast. 0 nodes are absent from both.

Intentional duplication is documented rather than treated as double coverage by accident:

- All 60 local Integration nodes are also Fast nodes.
- All 57 standalone dlp_core Integration nodes are also Fast nodes.
- 2 cloud contract nodes are also Fast nodes.
- The PostgreSQL test is intentionally classified as both Integration and PostgreSQL, and is removed only from Fast via `not postgres`.

## Marker registration validation

The following strict collection commands completed successfully:

```sh
(cd local-backend && ../.venv/bin/pytest --strict-markers --collect-only -q)
(cd cloud-backend && ../.venv/bin/pytest --strict-markers --collect-only -q)
(cd packages/dlp_core && ../../.venv/bin/pytest --strict-markers --collect-only -q)
```

Counts:

- Local: 742 collected.
- Cloud: 153 collected.
- dlp_core: 492 collected.

No unregistered or unknown marker errors were reported.

## Actual validation results

Python runtimes: local suite with workspace Python `3.12.15`; cloud suite in a clean Python `3.12` container using Task 02's optimized requirements.

### Baseline collection

| Suite | Collected | Duration |
| --- | ---: | ---: |
| Local including dlp_core | 742 | 1.50 s |
| Cloud | 153 | 0.60 s |
| dlp_core standalone | 492 | 0.45 s |

### Updated strict collection

| Suite | Collected | Duration |
| --- | ---: | ---: |
| Local including dlp_core | 742 | 2.51 s |
| Cloud | 153 | 1.05 s |
| dlp_core standalone | 492 | 0.53 s |

### Fast execution

| Suite/command | Collected/selected | Passed | Failed | Skipped | Deselected | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Local Fast | 742 | 729 | 0 | 13 | 0 | 17.89 s pytest / 20.55 s timed |
| dlp_core standalone Fast | 492 | 479 | 0 | 13 | 0 | 6.36 s pytest / 8.67 s timed |
| Cloud Fast, no PostgreSQL URL | 152 | 152 | 0 | 0 | 1 | 39.16 s pytest / 42.87 s timed |

The local 742-node result means **729 passed plus 13 skipped**. It does not mean 729 nodes collected including 13 skipped: 742 nodes were collected, 729 passed, and 13 existing bake-off nodes skipped.

### Integration collection/execution

| Suite/command | Collected/selected | Passed | Failed | Skipped | Deselected | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Local Integration | 60 | 60 | 0 | 0 | 682 | 2.54 s pytest / 4.52 s timed |
| dlp_core standalone Integration | 57 | 57 | 0 | 0 | 435 | 0.86 s pytest / 2.75 s timed |
| Cloud Integration contract subset, `TEST_POSTGRES_URL` unset | 3 | 2 | 0 | 1 | 150 | 1.34 s pytest |
| Direct PostgreSQL test | 1 | 1 | 0 | 0 | n/a | 1.55 s pytest / 3.12 s timed |

The cloud Integration expression selects the same 3 nodes when PostgreSQL is configured; the PostgreSQL node is validated separately below. Review follow-up re-ran strict collection and the selected suites: local Fast `729 passed, 13 skipped`; cloud Fast `152 passed, 1 deselected`; local Integration `60 passed, 682 deselected`; dlp_core Integration `57 passed, 435 deselected`; cloud contract subset without a PostgreSQL URL `2 passed, 1 skipped, 150 deselected`.

### Existing CI-equivalent cloud execution

| Environment | Passed | Failed | Skipped | Deselected | Duration |
| --- | ---: | ---: | ---: | ---: | ---: |
| No `TEST_POSTGRES_URL` | 152 | 0 | 1 | 0 | 35.94 s pytest / 38.30 s timed |
| PostgreSQL 16 URL set | 153 | 0 | 0 | 0 | 39.60 s pytest / 41.81 s timed |

Cloud Fast intentionally produced 152 pass and 1 deselected rather than 152 pass and 1 skipped. The existing full cloud command with no URL retains the existing module skip for compatibility.

## PostgreSQL validation

PostgreSQL 16 was available in an isolated Docker container on the validation network. The existing test:

```text
cloud-backend/tests/test_postgres.py::test_postgres_end_to_end
```

was collected and passed directly with `TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@172.22.0.2:5432/doppel_test`.

The final Integration CI contract should use the PostgreSQL 16 GitHub Actions service URL `localhost:5432`, not the local container IP used for validation.

## Task 02 dependency preservation

The cloud validation used the optimized Task 02 environment:

- 39 distributions in the clean cloud environment.
- No PyTorch, Transformers, GLiNER2, or Sentence Transformers distributions/specifications.
- `pip check` behavior and the existing cloud model-runtime import test remained valid.
- Cloud collection remained 153 test nodes.

The local backend installation remains unchanged.

## Diff and workflow validation

- `git diff --check`: passed.
- `.github/workflows/ci.yml`: unchanged.
- `.github/workflows/testing-gate.yml`: unchanged.
- No application file or dependency file was changed.
- No test assertion or feature flag default was changed.
- No Deep Testing or Docker validation workflow was introduced.

## Remaining blockers

- GitHub-hosted runner timing and runner cache behavior were not observed; PostgreSQL validation used local isolated Docker containers.
- The bake-off fixture files remain absent, so 13 existing bake-off tests remain skipped until evaluation data is supplied. This is an existing blocker, not a classification result.
- The existing audit-event dynamic Tier 2 skip should be monitored on local environments that enable real or available Tier 2 behavior.
- Windows-only permission skip behavior was not executed; Linux CI showed no such skip.
- `actionlint` was unavailable locally.
- No GitHub-hosted workflow run has yet tested the future Fast/Integration job topology. Workflow separation is intentionally deferred to Task 03B.

## Recommended workflow job structure for Task 03B

### Fast CI

- Keep local backend Fast pytest as a required job, including `packages/dlp_core` through `pytest.ini`; use `-m "not postgres"`.
- Keep cloud backend Fast pytest as a required job with the optimized service requirements and no `TEST_POSTGRES_URL`; use `-m "not postgres"`.
- Keep existing extension, dashboard, and website jobs unchanged.
- Keep the mandatory required-checks gate but update its upstream job list only if the workflow topology changes.

### Integration CI

- Add a separate PostgreSQL 16 job.
- Set `TEST_POSTGRES_URL` to `postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test`.
- Require `tests/test_postgres.py` as an explicit test target or a non-empty marker selection.
- Keep integration selection limited to tests that need real infrastructure and select contract tests by per-test marks; preserve Fast duplication explicitly.
- Do not accept collection exit code 5 or zero collected tests as success.
- Do not add model downloads to Fast CI.

Deep Testing and model/eval runner behavior remain under `testing-gate.yml` and outside this classification contract.

## Final readiness

Task 03A is implementation- and runtime-validated. The classification is conservative, every original node remains accounted for, and real PostgreSQL 16 is proven to pass.

Recommended commit message:

```text
Add Fast and Integration pytest classification contract
```
