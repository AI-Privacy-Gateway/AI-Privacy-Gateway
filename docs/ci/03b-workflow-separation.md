# 03B — Fast CI and Integration CI separation

- **Date:** 2026-12-13
- **Scope:** separate Fast CI and Integration CI GitHub Actions workflows while preserving the verified Task 03A test contract.
- **Implementation state:** workflows and runtime validation completed locally; no GitHub-hosted workflow run was observed.
- **Marker-scope follow-up:** see [03a-test-classification.md](03a-test-classification.md) for the revised per-test `contract` scope and PostgreSQL-only `integration` marker; execution counts below were captured before that follow-up.

## Architecture

Before this task, `.github/workflows/ci.yml` combined five mandatory Fast jobs with a PostgreSQL 16 service in the cloud job. Integration and Fast coverage were not separable.

The updated architecture is:

- Fast CI remains `.github/workflows/ci.yml` and runs the existing five mandatory jobs. Only tests marked `postgres` are excluded.
- Integration CI is `.github/workflows/integration.yml` and runs dedicated local and cloud integration jobs plus `integration-required`.
- Deep Testing remains `.github/workflows/testing-gate.yml` and is unchanged.
- `packages/dlp_core` remains collected by `local-backend/pytest.ini`; no standalone dlp_core workflow job was added.
- Cloud dependencies remain the Task 02 lightweight `cloud-backend/requirements.txt` environment; no model runtime was reintroduced.

## Trigger matrix

| Workflow | Pull request target | Push branch | Manual dispatch |
| --- | --- | --- | --- |
| Fast CI (`ci.yml`) | `development`, `testing`, `main` | `development`, `testing`, `main` | yes |
| Integration CI (`integration.yml`) | `testing`, `main` | `development`, `testing`, `main` | yes |
| Testing gate (`testing-gate.yml`) | unchanged: `testing`, `main` | unchanged: none | unchanged: yes |

Fast CI and Integration CI use separate workflow-specific concurrency groups:

- Fast: `fast-ci-${{ github.workflow }}-${{ github.ref }}`
- Integration: `integration-ci-${{ github.workflow }}-${{ github.ref }}`

Both use `cancel-in-progress: true`. They cannot cancel each other merely through the workflow concurrency name.

## Fast CI job inventory

| Job ID | Status/check name | Timeout | Purpose |
| --- | --- | --- | --- |
| `local-backend` | `local-backend (pytest)` | 30 min | Local API plus shared dlp_core suite, `-m "not postgres"` |
| `cloud-backend` | `cloud-backend (pytest)` | 20 min | Optimized cloud suite without PostgreSQL, `-m "not postgres"` |
| `extension` | `extension (test + lint)` | 10 min | Unchanged Node tests and syntax lint |
| `dashboard` | `dashboard (typecheck + build)` | 10 min | Unchanged typecheck and build |
| `website` | `website (typecheck + lint + build)` | 15 min | Unchanged typecheck, lint, and build |
| `required` | `required-checks` | 5 min | Fail-closed aggregation of all five jobs |

Fast CI permissions are workflow-level `contents: read`. No job widens permissions.

## Integration CI job inventory

| Job ID | Status/check name | Timeout | Purpose |
| --- | --- | --- | --- |
| `local-integration` | `local-integration (pytest)` | 30 min | Local integration, contract and PostgreSQL marker selection |
| `cloud-integration` | `cloud-integration (pytest + postgres)` | 30 min | Cloud integration suite with PostgreSQL 16 |
| `integration-required` | `integration-required` | 5 min | Fail-closed aggregation of both integration jobs |

Integration CI permissions are workflow-level `contents: read`. No job widens permissions.

## Exact Fast CI test commands

Local backend, working directory `local-backend`:

```sh
python -m pytest -q --strict-markers -m "not postgres"
```

Environment:

```text
DLP_VAULT_PERSIST=false
DLP_FILE_STRICT=false
```

`local-backend/pytest.ini` preserves `testpaths = tests ../packages/dlp_core`, so it continues to collect both local and shared dlp_core tests.

Cloud backend, working directory `cloud-backend`:

```sh
python -m pytest -q --strict-markers -m "not postgres"
```

Fast CI deliberately sets no `TEST_POSTGRES_URL`, and the cloud PostgreSQL test is deselected by marker rather than silently skipped.

## Exact Integration CI test commands

Local backend, working directory `local-backend`:

```sh
python -m pytest -q --strict-markers -m "postgres or integration or contract"
```

Environment:

```text
DLP_VAULT_PERSIST=false
DLP_FILE_STRICT=false
```

The local job reuses the existing local root requirements install and shared dlp_core collection.

Cloud backend, working directory `cloud-backend`:

```sh
python -m pytest -q --strict-markers -m "postgres or integration or contract" --junitxml=integration-results.xml
```

Environment:

```text
TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test
```

## Dependency and cache configuration

Fast and Integration local jobs preserve the existing local installation:

- Python 3.12
- CPU-only PyTorch wheel index
- Repository-root `requirements.txt`
- Setup-python pip cache dependency input `requirements*.txt`
- Existing `DLP_VAULT_PERSIST=false` and `DLP_FILE_STRICT=false` environment

Fast and Integration cloud jobs preserve the Task 02 optimization:

- Python 3.12
- Working directory `cloud-backend`
- `python -m pip install -r requirements.txt`
- Setup-python cache inputs:
  - `cloud-backend/requirements.txt`
  - `packages/dlp_core/pyproject.toml`
- No CPU PyTorch or model-runtime install

Node jobs preserve Python/Node versions and caches: Node 20, one lockfile cache input per existing Node job.

## PostgreSQL configuration

Integration CI starts PostgreSQL 16 with:

```text
POSTGRES_USER=doppel
POSTGRES_PASSWORD=doppel
POSTGRES_DB=doppel_test
port 5432
pg_isready -U doppel
health interval 5s, timeout 5s, retries 10
```

The URL is:

```text
postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test
```

The database must be empty. `test_postgres.py` drops views/tables it owns and rebuilds through Alembic.

A PostgreSQL test skipped by the module `skipif` would also become visible in JUnit XML. The cloud integration job therefore emits `integration-results.xml` and then runs a small parser that requires exactly one testcase containing `test_postgres_end_to_end` and forbids `failure`, `error`, or `skipped` children. Missing XML, malformed XML, duplicate matches, or a skipped/failing test fails the verification step. This verification is based on actual pytest/JUnit results and does not hardcode a permanent test count.

## Mandatory gate behavior

Both gates use `if: always()` and environment-variable transfer of `needs` JSON so shell interpolation does not parse the payload. They parse JSON, require an object, require each named upstream job to exist, and require `result == "success"`.

A gate fails for:

- upstream `failure`
- upstream `cancelled`
- upstream `skipped`
- a missing upstream job
- an unexpected result
- malformed or non-object needs JSON

The gates are fail-closed and contain no blanket `continue-on-error`.

## Coverage preservation assessment

Task 03A baseline and expected selections are preserved:

| Suite | Full baseline | Fast selection | Integration selection |
| --- | ---: | ---: | ---: |
| Local including dlp_core | 742 | 742 | 88 |
| Cloud | 153 | 152 | 106 |

The selection counts are checkpoint expectations, not permanent quality gates.

Set verification from Task 03A found:

- no baseline local or cloud node removed
- no standalone dlp_core job duplicated in local CI
- PostgreSQL excluded only from Fast via `not postgres`
- PostgreSQL included in the Integration expression and direct test path
- deterministic security, contract and regression marks remain in the Fast suite
- 13 bake-off tests remain documented existing skips because all required evaluation data files are absent
- no unexpected new skips were introduced

Actual local validation in this task matched the expected node counts:

- Local Fast: 729 passed, 13 skipped, 742 collected
- Local Integration: 88 passed
- Cloud Fast: 152 passed, 1 deselected
- Cloud Integration: 106 passed, 47 deselected

The 13 local skips are existing `test_bakeoff.py` bake-off skips; the PostgreSQL test was deselected by Fast and executed successfully in Integration.

## Existing skip conditions

- `packages/dlp_core/test_bakeoff.py`: skipped when evaluation JSON/candidate files are absent. This accounts for 13 existing local skipped nodes.
- `cloud-backend/tests/test_postgres.py`: skipped if `TEST_POSTGRES_URL` is unset. Fast deliberately deselects it by marker; Integration sets the URL and verifies JUnit execution.
- `local-backend/tests/test_security.py`: two Windows-only permission skips do not apply on Linux.
- `local-backend/tests/test_audit_events.py`: remains a conditional Tier 2 availability skip and did not skip in the validated local Fast environment.
- Testing-gate behavior remains unchanged and outside this workflow separation.

## Actual validation commands and results

Workflow YAML was parsed with PyYAML BaseLoader:

- `ci.yml`: trigger and job structure parsed; five upstream jobs plus `required` found.
- `integration.yml`: trigger and job structure parsed; `local-integration`, `cloud-integration`, and `integration-required` found.
- `git diff --check`: passed.
- `actionlint`: unavailable on `PATH`, so it was not executed.

Gate fixture logic was tested locally for success, failure, cancellation, skip, missing upstream job, malformed JSON, and non-object JSON. Every Fast and Integration fixture returned the expected exit status.

Python execution:

- Local Fast: `729 passed, 13 skipped` in 20.61 seconds.
- Local Integration: `88 passed, 654 deselected` in 2.31 seconds.
- Cloud Fast: `152 passed, 1 deselected` in 15.46 seconds.
- Cloud Integration: `106 passed, 47 deselected` in 11.14 seconds against PostgreSQL 16.
- JUnit verification: exactly one `tests.test_postgres.test_postgres_end_to_end`, with no skipped/failure/error child.

PostgreSQL used an existing isolated Task 03A PostgreSQL 16 container with synthetic `doppel/doppel/doppel_test` credentials and `172.22.0.2:5432`, because host port 5432 was already allocated. This matches the workflow service contract except for the GitHub runner's intended `localhost:5432` address.

Node checks:

- Extension: 95 tests passed; lint passed.
- Dashboard: typecheck and Vite production build passed.
- Website: typecheck, ESLint, and Next.js build passed.

## Expected versus measured execution times

Task 03A established pytest-only timing:

- Local Fast expected: 742 nodes, previously measured 20.55 seconds wall time.
- Local Integration expected: 88 nodes, previously measured 4.52 seconds wall time.
- Cloud Fast expected: 152 pass, previously measured 42.87 seconds wall time.
- Cloud Integration expected: 106 pass, previously measured 37.18 seconds wall time.

Actual Task 03B validation:

- Local Fast: 20.61 seconds.
- Local Integration: 2.31 seconds.
- Cloud Fast: 15.46 seconds.
- Cloud Integration: 11.14 seconds.

Workflow installation, GitHub-hosted runner startup, cache hits/misses, npm dependency installation, and service startup timing were not observed and cannot be claimed from local measurements.

## Remaining blockers

- No GitHub-hosted workflow run was available, so real `needs` context values, runner Python availability, and branch-protection behavior were not observed.
- `actionlint` was unavailable.
- The 13 bake-off fixture nodes remain skipped until evaluation data is supplied.
- The existing Testing gate's Deep Testing behavior remains unchanged and is outside this task.
- GitHub branch protection settings were not modified and must be configured separately.
- Host port 5432 was occupied locally; validation reused an isolated PostgreSQL 16 container rather than starting a new host-mapped container.

## Required GitHub branch protection configuration

Configure repository branch rules without changing remote settings in this implementation:

- `development` pull requests: require `required-checks`.
- `testing` pull requests: require both `required-checks` and `integration-required`.
- `main` pull requests: require both `required-checks` and `integration-required`.

Push rules do not use the required-check status concept in the same way as PR merge protection. The workflow triggers for pushes to all three branches remain as documented.

Do not add `local-integration` or `cloud-integration` separately as branch-protection checks if `integration-required` is intended to be the stable single integration gate.

## Recommended Task 04 scope

- Observe at least one real GitHub-hosted run of each workflow.
- Configure branch protection with the matrix above.
- Pin action versions to verified commit SHAs if organizational policy requires SHA pinning.
- Add evaluation data and define a real Deep Testing gate only if Task 04 explicitly includes it.
- Investigate the bake-off, Tier 2 availability, and Testing-gate owner decisions separately.
- Keep the Fast/Integration marker contract stable and continue to verify node-ID coverage in future workflow changes.
