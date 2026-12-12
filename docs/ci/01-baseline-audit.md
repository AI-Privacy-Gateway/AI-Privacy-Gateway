# 01 — Baseline audit and workflow hardening

- **Date:** 2026-12-12
- **Scope:** Task 01 only. Deep Testing, release automation, deployment, and dependency restructuring are out of scope.
- **Workflows inspected:** `.github/workflows/ci.yml`, `.github/workflows/testing-gate.yml`
- **Change boundary:** `.github/workflows/ci.yml` and this document. `testing-gate.yml` was not modified.

## Existing workflow architecture

Branch flow is `feature → development → testing → main`. Two workflows exist. Neither deploys.

`CI` (`.github/workflows/ci.yml`) runs on `pull_request` and `push` to `development`, `testing`, and `main`.

- Permissions: `contents: read` at workflow scope. Jobs do not widen that.
- Concurrency group: `ci-${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: true`.
- Shared env: `PYTHON_VERSION=3.12`, `NODE_VERSION=20`.
- Five test jobs run in parallel. `required` (`required-checks`) depends on all five and is the single branch-protection check.
- `dlp_core` has no job of its own. `local-backend/pytest.ini` sets `testpaths = tests ../packages/dlp_core`, so the shared suite runs only inside `local-backend`.
- `scripts/run_all_tests.sh` is the local equivalent of those five jobs. No workflow calls it. It uses each service's `.venv` and does not set `TEST_POSTGRES_URL`, so `cloud-backend/tests/test_postgres.py` skips locally.

`Testing gate` (`.github/workflows/testing-gate.yml`) runs on `pull_request` to `testing` and `main`, and on `workflow_dispatch`. It is the heavier lane (pinned-model fetch, marker-selected evals, red-team CLI). It has `contents: read`, a 90-minute job timeout, and no concurrency group. This task does not change it.

No workflow configures coverage collection. Mandatory execution today is `pytest -q` plus the Node scripts below. There is no `--cov` target to preserve.

## Current job inventory

| Job id | Check name | Timeout | Working directory | What it runs |
| --- | --- | --- | --- | --- |
| `local-backend` | `local-backend (pytest)` | 30 min | `local-backend` | CPU torch, then `pip install -r requirements.txt` from the repo root, then `pytest -q`. Env: `DLP_VAULT_PERSIST=false`, `DLP_FILE_STRICT=false`. |
| `cloud-backend` | `cloud-backend (pytest + postgres)` | 20 min | `cloud-backend` | `postgres:16` service (`doppel` / `doppel` / `doppel_test`, port 5432, `pg_isready` health check), same root install including CPU torch, then `pytest -q`. Env: `TEST_POSTGRES_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel_test`. |
| `extension` | `extension (test + lint)` | 10 min | `extension` | `npm ci`, `npm test` (`node --test`), `npm run lint` (`node --check` on listed sources). Cache path: `extension/package-lock.json`. |
| `dashboard` | `dashboard (typecheck + build)` | 10 min | `dashboard` | `npm ci`, `npm run typecheck`, `npm run build`. No test or lint script exists. Cache path: `dashboard/package-lock.json`. |
| `website` | `website (typecheck + lint + build)` | 15 min | `website` | `npm ci`, `npm run typecheck`, `npm run lint`, `npm run build`. No test script exists. Cache path: `website/package-lock.json`. |
| `required` | `required-checks` | 5 min (added in this task) | none | Fails unless every mandatory job result is `success`. `if: always()`. |

Python setup uses `actions/setup-python@v7` with `cache: pip` and `cache-dependency-path: requirements*.txt`. That glob matches only the root `requirements.txt`. It does not hash `local-backend/requirements.txt` or `cloud-backend/requirements.txt`. Both Python jobs install the root file, so the cache key matches today's install inputs. The explicit `pip install torch --index-url https://download.pytorch.org/whl/cpu` is not represented by that hash.

Node setup uses `actions/setup-node@v7` with `cache: npm` pointed at each lockfile. Checkout is `actions/checkout@v7`.

Action major tags were confirmed via the GitHub releases API on 2026-12-12. Latest tags seen: `actions/checkout` `v7.0.1` (2026-07-20), `actions/setup-python` `v7.1.0` (2026-10-22), `actions/setup-node` `v7.2.0` (2026-12-02). Testing-gate-only tags also exist: `actions/cache` `v6.1.0` (2026-06-26), `actions/upload-artifact` `v7.0.2` (2026-10-07). The workflows pin moving majors, not commit SHAs. The SHA a runner would resolve was not fetched.

`ubuntu-latest`, the `postgres:16` pull, and whether `python3` is on the runner image were not executed. The gate uses `python3` and fails closed if that interpreter is missing or the needs payload cannot be parsed.

## Test inventory and classification

55 Python modules named `test_*.py` and 7 extension `node:test` files. No test carries a `model` or `eval` marker. Neither `pytest.ini` registers markers.

Classification is by what the test needs in order to run, not by filename.

### Unit and in-process API

Collected by `local-backend` from `local-backend/tests` and `packages/dlp_core`:

- Engine and policy: `test_core.py`, `test_detection.py`, `test_segments.py`, `test_residual.py`, `test_routing.py`, `test_routing_storage.py`, `test_policy_config.py`, `test_features.py`, `test_refiners.py`, `tier1/test_tier1.py`, `tier1/test_tier1_extra_cues.py`, `tier3/test_scaffold.py`.
- Vault: `test_vault_persistence.py`, `test_vault_scaling.py`, `test_vault_hardening.py`.
- Tier 2 without weights: `test_tier2.py` and `test_tier2_sizing.py` inject fake models. `test_tier2_model_env.py` starts a subprocess with Tier 2 disabled and reads config only.
- Eval tooling without a downloaded model: `eval/test_eval.py`, `eval/test_case_format.py`, `eval/test_redteam.py`, `test_holdout_frozen.py` (regenerates holdout bytes and compares `eval/holdout_v1.sha256`).
- Local API, files, and flags: `test_api.py`, `test_mapping.py`, `test_policy_api.py`, `test_mask_characterization.py`, `test_mask_coverage.py`, `test_process_file_api.py`, `test_file_handling.py`, `test_multimodal.py`, `test_ooxml_and_images.py`, `test_audit_events.py`, `test_cloud_sync.py`, `test_gateway_observability.py`, `test_ocr_scaffold.py`, `test_rewrite_scaffold.py`, `test_visual_types.py`, `test_thresholds_tenant.py`, `test_tier3_wiring.py`, `test_model_manifest.py` (`fetch_model.py --list` and refusal cases; no download), `test_no_pii_in_logs.py`.

Collected by `cloud-backend` against a per-test SQLite file (`tests/conftest.py` sets `DATABASE_URL`, admin and enroll keys, and removes `CLOUD_COPILOT_ENABLED`, `CLOUD_INSIGHTS_ENABLED`, and `ANTHROPIC_API_KEY`):

- `test_auth.py`, `test_validation.py`, `test_endpoints.py`, `test_isolation.py`, `test_seeding.py`, `test_tenant_config.py`, `test_credentials.py`, `test_agents.py`, `test_production.py` (Alembic on temporary SQLite; the non-SQLite refusal path stubs the engine), `test_dlp_core_import.py`.

Extension unit tests, with `chrome.*` and the local backend mocked: `sw.test.js`, `sw-resilience.test.js`, `vault-id-race.test.js`, `body.test.js`, `resilience.test.js`, `content.test.js`, `demask.test.js`. No `process.env` reads and no skips.

### Integration

`cloud-backend/tests/test_postgres.py` is the only test that opens a real database. It runs when `TEST_POSTGRES_URL` is set. CI starts `postgres:16` and sets that variable. The URL value was not connected to from this audit.

### Security

`local-backend/tests/test_security.py`, `local-backend/tests/test_no_pii_in_logs.py`, `cloud-backend/tests/test_auth.py`, `cloud-backend/tests/test_credentials.py`, `cloud-backend/tests/test_isolation.py`, `packages/dlp_core/test_vault_hardening.py`, and the audit assertions in `packages/dlp_core/test_routing_storage.py`. `eval/test_redteam.py` locks the red-team contract (no echoed attack text, no fabricated clean report). It does not run a campaign.

### Contract

`local-backend/tests/test_policy_contract.py`, `packages/dlp_core/test_features.py`, `packages/dlp_core/eval/test_case_format.py`, `local-backend/tests/test_visual_types.py`, `packages/dlp_core/eval/test_redteam.py`, `cloud-backend/tests/test_dlp_core_import.py`.

### Regression and characterization

`local-backend/tests/test_mask_characterization.py` locks current `/mask` responses. `packages/dlp_core/test_holdout_frozen.py` locks generator bytes to `holdout_v1.sha256`.

### Model-dependent and evaluation

No fast-CI test loads the pinned GLiNER weights. `local-backend/conftest.py` defaults `DLP_TIER2_ENABLED` and `DLP_WARM_TIER2` to false before the app import so a machine-local cache cannot change fixtures.

`testing-gate.yml` selects `pytest -q -m "model or eval"` and treats pytest exit code 5 (nothing collected) as success. Nothing in the tree is marked `model` or `eval`, so that step currently collects nothing. The same workflow runs `python -m dlp_core.eval.redteam` because `packages/dlp_core/eval/redteam.py` exists. That CLI is still the F7 scaffold: it prints an explicit skip and returns 0 without writing a report. The model fetch step runs, because `scripts/fetch_model.py` contains `PINNED` (`PINNED_MANIFEST` and the module docstring). Its cache key is `models-${{ hashFiles('scripts/fetch_model.py') }}` and does not include `scripts/models.json`.

Those testing-gate behaviors were read from the workflow and source. The workflow was not executed, and no model was downloaded.

Dashboard and website jobs are build gates, not test suites.

## Existing skip conditions

| Location | Condition | Effect in CI |
| --- | --- | --- |
| `cloud-backend/tests/test_postgres.py` | Module `skipif` when `TEST_POSTGRES_URL` is unset. | CI sets the variable, so the test is not skipped there. `scripts/run_all_tests.sh` does not set it, so a local run skips it. |
| `packages/dlp_core/test_bakeoff.py` | Module `skipif` unless `eval/tier2_v1.jsonl`, `eval/holdout_v1.jsonl`, `eval/dev_v1.jsonl`, and `eval/candidates.example.json` all exist. | All four paths are absent in this checkout. `holdout_v1.sha256` is present. The bake-off module is skipped. It does not load a real model even when the files exist; it stubs `gliner`, `gliner2`, and `span_marker`. |
| `local-backend/tests/test_security.py` | Two tests `skipif` on `sys.platform == "win32"` (POSIX permission bits). | `ubuntu-latest` runs them. |
| `local-backend/tests/test_audit_events.py` | `test_strict_degraded_response_is_a_fail_closed_event` calls `pytest.skip` when the mask response has `safe_to_send` true, which the test treats as Tier 2 being available. | `conftest.py` defaults Tier 2 off. CI does not set `DLP_TIER2_ENABLED=true`. The skip is not the expected CI path. |
| `packages/dlp_core/eval/redteam.py` `main` | Scaffold returns 0 and writes no report. | This is a CLI result, not a pytest skip. `eval/test_redteam.py` asserts that behavior. The testing-gate step follows it and does not fail the build. |
| Testing-gate fetch step | Runs `fetch_model.py --all` only when that file contains the string `PINNED`. | The string is present, so the skip branch is dead. Not modified. |
| Testing-gate pytest step | Exit code 5 is accepted. Any other non-zero pytest status still fails the step. | With no `model` or `eval` tests, the step succeeds by collecting nothing. |

No `pytest.importorskip` calls were found. Extension tests have no skip paths.

## Identified defects

1. **`required-checks` could stay green when a mandatory job did not succeed.** The old step grepped `toJSON(needs)` for `"result": "(failure|cancelled)"`, including a space after the colon. Compact JSON does not contain that space. A local fixture of compact needs JSON with `failure` and `cancelled` did not match. The same pattern also ignores `skipped` and a missing job. Pretty-printed JSON with a space would match `failure` and `cancelled` only. The live runner's `toJSON` bytes were not captured; the replacement does not depend on whitespace.
2. **The needs payload was interpolated into a single-quoted shell string.** A `'` in a future job output could break the script. Current jobs publish no outputs. The payload is now `NEEDS_JSON`.
3. **`required` had no `timeout-minutes`.** The other jobs do. It now has 5 minutes.
4. **Testing gate does not yet enforce model, eval, or red-team results.** Marker selection matches nothing, and the red-team CLI is an explicit successful skip. Left unchanged on purpose.
5. **Testing-gate model cache ignores `scripts/models.json`.** A pin change that does not edit `fetch_model.py` can reuse a stale `local-backend/models` cache. Left unchanged.
6. **`dlp_core` runs only because `local-backend/pytest.ini` lists it.** Shrinking `testpaths` would drop the engine suite while `cloud-backend` stayed green. A comment in `ci.yml` records that. No second job was added.

`cancel-in-progress: true` can cancel `required-checks` itself before it reports. Branch-protection settings were not inspected. That concurrency setting was left as-is.

Action SHAs are not pinned. That is recorded as a later hardening item, not changed here.

Node.js 20 upstream support ended on 2026-04-30. This audit did not ask `setup-node` to install it, and the pin was not changed.

## Dependency inefficiencies

Deferred to Task 02. No install line was changed.

- Both Python jobs install CPU torch from the PyTorch wheel index and then `pip install -r requirements.txt` from the repository root.
- Root `requirements.txt` is the union of both services. It includes `torch`, `gliner2`, `transformers`, `sentence-transformers`, file parsers, `huggingface_hub`, and the cloud stack (`sqlalchemy`, `alembic`, `psycopg`).
- `cloud-backend/requirements.txt` states that the control plane has no torch or model runtime. `cloud-backend/tests/test_dlp_core_import.py` enforces that only for `cloud-backend/requirements.txt`. CI never installs that file, so the cloud job still downloads the model stack and the test can pass.
- `local-backend/requirements.txt` does include the Tier 2 stack. CI does not install that file either; the root union is what gets installed.
- `packages/dlp_core/pyproject.toml` keeps torch and GLiNER in the `tier2` extra. Base dependencies are `cryptography` only. The fast suite's Tier 2 tests use fakes. Whether a fast job can drop torch without losing a real import was not proven, because pytest was not executed.
- Pip caching hashes only root `requirements.txt`. After Task 02 splits install files, each job's `cache-dependency-path` has to list the file that job actually installs, or the cache key will be wrong.
- `keyring` and `huggingface_hub` are root install extras. Vault tests are written to fall back to a `0600` file. The manifest test does not download. Those packages are unused by the fast commands that were read. Removal is Task 02, after a real install and test run.

## Changes implemented

`.github/workflows/ci.yml` only:

- `required-checks` parses `NEEDS_JSON` and exits 1 unless `local-backend`, `cloud-backend`, `extension`, `dashboard`, and `website` are each present with result `success`. `failure`, `cancelled`, `skipped`, a missing job, malformed JSON, and a non-object payload fail the job.
- `timeout-minutes: 5` on that job.
- A comment that `local-backend` is the only CI collection of `packages/dlp_core`.

Not changed: pytest invocations, Node scripts, env vars, feature-flag defaults, install commands, `testing-gate.yml`, application code, and dependency versions. No `continue-on-error` was added. No new workflow was added.

## Fast CI and Integration CI split

Not implemented. The separation that preserves today's mandatory tests is:

**Fast CI** stays `.github/workflows/ci.yml` and keeps running on `development`, `testing`, and `main`:

- `local-backend` pytest, including `packages/dlp_core`, still with Tier 2 disabled and without a model download.
- `cloud-backend` SQLite tests only, once Task 02 installs `cloud-backend/requirements.txt` and the job stops installing torch.
- `extension`, `dashboard`, and `website` as they are.
- `required-checks` continues to require every job that Fast CI still contains. A job that is allowed to skip must not remain in that `needs` list, or this gate will fail it.

**Integration CI** should be a later workflow, not an optional job inside Fast CI:

- The `postgres:16` service and `cloud-backend/tests/test_postgres.py`, with `TEST_POSTGRES_URL` set, as its own required check. Moving that test out of Fast CI without a new required job would drop the only real PostgreSQL path. Leaving it in Fast CI and unsetting `TEST_POSTGRES_URL` would skip it under the module `skipif`.
- Do not mark it with a silent pytest skip in the fast job.

**Deep Testing** stays `.github/workflows/testing-gate.yml` until its owner defines the criteria. It already triggers only for `testing` and `main`. Before it can be a real gate it needs markers or an explicit file selection, a red-team CLI that fails above the leak threshold, and a model cache key that includes `scripts/models.json`. None of that is this task.

`scripts/run_all_tests.sh` should keep matching Fast CI. PostgreSQL and model lanes should stay explicit extra commands so a local run does not download weights or require a database unless asked.

## Validation commands and actual results

Executed locally on Python 3.12.15. PyYAML 6.0.3 was already installed and was used only as a parser. `actionlint` is not on `PATH` and was not installed.

1. Extracted the `required-checks` Python from `.github/workflows/ci.yml` and ran it against fixtures.

| Fixture | Exit | Expected |
| --- | --- | --- |
| All five jobs `success`, compact JSON | 0 | 0 |
| All five jobs `success`, pretty JSON | 0 | 0 |
| `cloud-backend=failure` | 1 | 1 |
| `website=cancelled` | 1 | 1 |
| `extension=skipped` | 1 | 1 |
| `dashboard` omitted | 1 | 1 |
| `{}` | 1 | 1 |
| Malformed JSON | 1 | 1 |
| JSON array | 1 | 1 |

2. Old regex `"result": "(failure|cancelled)"` against a compact needs object that contained `failure`, `cancelled`, and `skipped`: **no match**. The same object pretty-printed with spaces: **match**. That is why a compact payload could not fail the old gate, and why `skipped` could not fail it even in pretty JSON.

3. YAML parse of `ci.yml` (boolean keys kept as strings so `on` was not coerced): triggers are `pull_request` and `push` to `development`, `testing`, and `main`; permissions `contents: read`; the five test jobs keep their previous timeouts; `required` has `if: always()`, `needs` of those five jobs, and `timeout-minutes: 5`. The step env is `NEEDS_JSON: ${{ toJSON(needs) }}` and the run script contains `python3` and does not contain `grep`.

4. Confirmed `testing-gate.yml` still starts with `name: Testing gate`. `git diff` before this document showed changes only in `.github/workflows/ci.yml`.

5. Confirmed absent bake-off inputs: `packages/dlp_core/eval/tier2_v1.jsonl`, `holdout_v1.jsonl`, `dev_v1.jsonl`, `candidates.example.json`. `holdout_v1.sha256` and `redteam.py` are present.

Not executed, so not claimed as passed: `pytest`, `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`, `scripts/run_all_tests.sh`, a GitHub Actions run, a Postgres pull, a torch install, and a model download.

## Remaining blockers

- No GitHub-hosted run has shown the new gate against a real `needs` context. Local fixtures cover the script, not the runner.
- `python3` on `ubuntu-latest` was not observed. If the image ever dropped it, `required-checks` would fail closed.
- `actionlint` was unavailable, so workflow schema was checked with the parser and fixtures above, not with actionlint.
- Action tag SHAs, the `postgres:16` image, and Node 20 from `setup-node` were not resolved or installed.
- Bake-off data is not in the tree, so that module cannot run until the testing owner adds those files.
- Testing-gate eval and red-team steps do not fail on missing coverage. That is intentional until Deep Testing criteria exist.
- Whether Fast CI still passes after torch is removed from the cloud job is unverified. Task 02 has to run the suites.

## Recommended next steps

1. Commit the gate fix on its own. Suggested message: `Fix required-checks so a skipped or failed CI job cannot pass the gate.`
2. Task 02: install `cloud-backend/requirements.txt` in the cloud job and stop installing torch there. Point `cache-dependency-path` at the file that job installs. Re-run cloud pytest, including the Postgres test, before calling it equivalent.
3. Decide whether the local job can install `local-backend/requirements.txt` without the root union. Prove `dlp_core` and `local-backend` collection still succeed.
4. Add Integration CI as a separate workflow whose required check includes the Postgres test. Do not make that job skippable inside the current `needs` list.
5. Leave `testing-gate.yml` to its owner. When Deep Testing is defined, replace the empty marker selection and the red-team scaffold exit 0, and include `scripts/models.json` in the model cache key.
6. Pin actions to SHAs in a separate change. Do not mix that with the install split.
