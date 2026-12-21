# 06 — Database and API Integration Assurance

- **Date:** 2026-12-13
- **Scope:** Integration CI infrastructure audit and minimal strengthening.
- **Application changes:** none. No application logic, SQLAlchemy models, migrations, test assertions, or feature defaults were changed.
- **Hosted validation:** no GitHub-hosted workflow run was observed. Results below are local or disposable-container validation only.
- **Marker-scope follow-up:** integration/contract marker counts below predate the [03A review follow-up](03a-test-classification.md); the workflow commands and infrastructure checks are unchanged.

## Audit summary

The existing Integration CI had two mandatory pytest jobs and a fail-closed integration gate. It already supplied PostgreSQL 16, `TEST_POSTGRES_URL`, JUnit PostgreSQL execution verification, registered integration markers, and local shared `dlp_core` collection.

Two infrastructure gaps justified minimal additions:

1. Migration lifecycle was covered partly by tests, but the workflow did not independently verify a fresh PostgreSQL migration, the intended head, repeated execution, or PostgreSQL migration-versus-model consistency before pytest.
2. The applications had existing `/health` endpoints and TestClient startup coverage, but CI did not exercise their supported Uvicorn entry points or enforce bounded real-process readiness cleanup.

## Integration coverage matrix

| Assurance | Existing verified coverage | Existing unverified coverage | Missing infrastructure guarantee | Missing application test / owner |
|---|---|---|---|---|
| Local API routes and contracts | Local integration selection: 88 passed locally | Real process startup semantics | Uvicorn `/health` smoke now added | Cross-origin and external-service negative coverage — testing engineer |
| Shared dlp_core suite | Collected through local pytest configuration | No independent full package job (not required) | None; preserve collection only | Model/eval expansion remains testing gate scope |
| Cloud API routes/contracts | Cloud integration selection: 106 passed locally | Hosted execution | None; existing pytest and JUnit coverage | Authz edge cases and agent provider failures — testing engineer |
| PostgreSQL service readiness | PostgreSQL 16 service health check and local readiness | Hosted runner timing | Bounded service-ready check exists in service options | No application test gap |
| PostgreSQL JUnit execution | Mandatory JUnit parser | Hosted run behavior | None; preserve exactly one successful case | No application test gap |
| Fresh PostgreSQL migration | `test_postgres.py` drops/rebuilds and `test_production.py` uses SQLite migration checks | Was not workflow-enforced before the suite | Fresh upgrade, head/current match, repeat upgrade now added | Migration upgrade/downgrade edge data — backend engineer |
| Schema consistency | SQLite `compare_metadata` test passed; PostgreSQL comparison passed locally | PostgreSQL hosted execution | PostgreSQL blocking comparison now added | Migration defect triage — backend engineer |
| Cloud real-process startup | TestClient and `/health` test | Uvicorn startup/readiness | Bounded Uvicorn smoke now added | Startup failure matrix — testing engineer |
| Local real-process startup | TestClient `/health` and tier status tests | Uvicorn startup/readiness and cleanup | Bounded Uvicorn smoke now added | Real model startup strategy — testing engineer/backend/MLOps |
| Cloud feature flags | Tests remove/disable optional agents | Real process flag matrix | Smoke explicitly disables optional agents | Feature flag behavior expansion — testing engineer |
| Disposable database cleanup | PostgreSQL test owns schema cleanup | Hosted database isolation beyond service lifetime | PostgreSQL service remains disposable | No application test gap |

## Database migration lifecycle

The actual migration chain is linear:

```text
0001 -> 0002 -> 0003 -> 0004 (head)
```

There is one head: `0004`. Multiple heads are not present and no branch merge is required.

Validation used disposable PostgreSQL 16 in Docker:

| Check | Result | Duration |
|---|---|---:|
| Database readiness (`pg_isready`) | Passed | bounded 30-second wait |
| First `alembic upgrade head` | Passed | 13.57 seconds |
| `alembic heads` | `0004 (head)` | <1 second |
| `alembic current` | `0004 (head)` | <1 second |
| Repeated `alembic upgrade head` | Passed | 1.39 seconds |
| PostgreSQL metadata comparison | `[]`, passed | 1.41 seconds |

Existing migration evidence:

- `cloud-backend/tests/test_postgres.py` validates an unmigrated PostgreSQL refusal, Alembic upgrade to head, application startup, and PostgreSQL application behavior.
- `cloud-backend/tests/test_production.py` validates migration-versus-model metadata consistency on temporary SQLite and unmigrated non-SQLite refusal.
- `cloud-backend/tests/test_agents.py` validates agent tables and the read-only audit view.

New workflow enforcement does not generate or modify migrations. It starts from the fresh PostgreSQL service database, upgrades head, compares the current and intended heads, compares migrated PostgreSQL metadata to models, repeats upgrade head, and verifies revision stability.

## Schema consistency

Alembic autogenerate metadata comparison is supported and reliable for this repository baseline:

- Local PostgreSQL 16 result: `[]` differences.
- Temporary-SQLite existing test baseline: passed in `test_alembic_upgrade_matches_the_models`.
- No actual migration/model discrepancy was found.
- The `audit_events_v` read-only view is database-specific and intentionally created by migration `0004`; it is not a SQLAlchemy model table.

The workflow therefore blocks only on `compare_metadata` differences after the baseline has been validated. Historical migration SQL remains authoritative. Intentional database-specific objects must be documented rather than silently suppressed.

## API startup and readiness

Existing health semantics:

- Cloud: `/health` returns `status=ok`, `service=cloud-control-plane`, `version=1.0.0`.
- Local: `/health` returns `status=ok`, `service=pii-gateway-backend`, `version=1.0.0`, tier codes and cloud-sync status.

Existing startup coverage:

- Cloud TestClient tests confirm `/health` and `/` public behavior.
- Local TestClient tests confirm `/health`, `/token`, tier status and loopback behavior.

New infrastructure smoke checks exercise the actual Uvicorn entry points with synthetic configuration:

- Cloud: PostgreSQL URL, synthetic admin/enroll keys, optional agents disabled.
- Local: Tier 2 disabled, warm load disabled, observability disabled, vault persistence disabled, strict file handling disabled, and cloud sync left disabled.
- Each uses a 30-second bounded readiness loop against the existing `/health` endpoint.
- Startup failure prints bounded startup diagnostics and fails the job.
- Background Uvicorn processes are killed and waited through an `EXIT` trap.

Local smoke result: passed; `/health` reported tier1 ready and tier2 disabled.

Cloud smoke result: passed; `/health` reported the cloud control plane status.

No external LLM request, real PII, production credential, or model download was used.

## Workflow changes

Only `.github/workflows/integration.yml` was changed.

Added to `local-integration`:

- Bounded real-process Uvicorn startup smoke for `/health`.
- Existing exact local pytest marker command remains unchanged.
- Existing environment defaults remain unchanged.

Added to `cloud-integration`:

- Fresh PostgreSQL Alembic upgrade to head.
- Current-head versus intended-head verification.
- PostgreSQL migration-versus-SQLAlchemy metadata verification.
- Repeated upgrade-head and revision drift verification.
- Bounded real-process Uvicorn startup smoke for `/health`.
- Existing PostgreSQL service, `TEST_POSTGRES_URL`, pytest command, JUnit XML, and JUnit parser remain unchanged.
- Existing `integration-required` and Fast CI behavior remain unchanged.

No additional mandatory job was introduced.

## Preserved integration coverage

Local command remains:

```text
python -m pytest -q --strict-markers -m "postgres or integration or contract"
```

Cloud command remains:

```text
python -m pytest -q --strict-markers -m "postgres or integration or contract" --junitxml=integration-results.xml
```

Preserved:

- PostgreSQL 16 service configuration.
- `TEST_POSTGRES_URL`.
- PostgreSQL JUnit execution verification.
- Existing pytest marker registration.
- Local `testpaths = tests ../packages/dlp_core` collection.
- Existing test assertions and fixture behavior.
- Feature flag defaults.
- Integration required gate.

## Failure handling

- Migration, head, repeated migration, and schema comparison failures stop the cloud integration job.
- API startup failures stop their respective integration job.
- Readiness loops are bounded to 30 seconds.
- Uvicorn output is written to runner temp storage and startup diagnostics are limited to the first bounded log lines on failure.
- Service databases are isolated by the PostgreSQL service lifecycle and not production databases.
- JUnit verification remains mandatory and rejects missing, duplicate, failed, errored or skipped PostgreSQL cases.
- No step uses blanket `continue-on-error`.

## Execution validation

| Check | Actual result | Duration |
|---|---|---:|
| PostgreSQL 16 container readiness | Passed | bounded 30-second wait |
| Fresh migration first upgrade | Passed at head `0004` | 13.57 seconds |
| Repeated migration upgrade | Passed with no drift | 1.39 seconds |
| PostgreSQL metadata comparison | Passed, no differences | 1.41 seconds |
| Local API Uvicorn smoke | Passed | 30-second loop, local result immediate |
| Cloud API Uvicorn smoke | Passed | 30-second loop, local result immediate |
| Local integration suite | 88 passed, 654 deselected | 10.64 seconds wall time; pytest 4.21 seconds |
| Cloud integration suite | 106 passed, 47 deselected, 3 warnings | 23.55 seconds wall time; pytest 17.88 seconds |
| PostgreSQL JUnit verification | Exactly one successful unskipped test | Passed |
| Actionlint 1.7.12 | All workflows passed | Not separately timed |
| Blocking Ruff | Passed | <1 second |
| Workflow YAML parsing | Passed | <1 second |
| `git diff --check` | Passed | <1 second |

Actionlint was downloaded, checksum-verified and run against every workflow. The previous local result that Actionlint and Ruff were unavailable was replaced by successful installed verification. No hosted workflow run was observed.

## Testing engineer handoff

| Component | Missing test or assurance | Required infrastructure | Expected test contract | Responsible engineer | Priority |
|---|---|---|---|---|---|
| Local API startup | Startup with real unavailable model resources | Synthetic model manifest/test subprocess, no production weights | Startup remains bounded and security fail-closed behavior is preserved | Testing engineer, MLOps review | High |
| Local API startup | External cloud-sync startup failure matrix | Synthetic loopback HTTP endpoint or stub | Invalid/failed sync cannot expose PII or bypass local safeguards | Testing engineer | Medium |
| Cloud API startup | Unmigrated and stale-schema startup failure matrix | Disposable PostgreSQL versions and synthetic keys | Startup fails closed before data operations | Testing engineer / backend | High |
| Cloud API | Readiness semantics under database/seed failure | Disposable PostgreSQL with fixture-controlled seeds | Health/readiness contract distinguishes process health from dependency health | Testing engineer | High |
| Migration lifecycle | Upgrade/downgrade/data-preservation scenarios | Disposable PostgreSQL and synthetic fixture rows | Upgrade succeeds; downgrades only meet owner-approved contract | Backend + testing engineers | Medium |
| Schema consistency | Ongoing migration/model drift policy | PostgreSQL metadata comparison fixture | New intentional differences are classified; defects fail CI | Backend + testing engineers | High |
| Cloud authz | Endpoint authorization edge matrix | Synthetic test tenants and keys | Existing boundaries remain tenant-isolated | Testing engineer | High |
| Model/privacy | Real model regression without downloads in mandatory CI | External testing repository and pinned model cache | Explicit pass/fail thresholds; no mandatory-network dependency | Testing engineer | Deferred to Task 08 |

These are application-level tests and are not implemented in this task.

## Remaining blockers

- No GitHub-hosted workflow run was observed, so hosted runner timing and branch protection remain unverified.
- PostgreSQL 16 readiness and migration/schema checks are now workflow-local infrastructure, but hosted service behavior still needs a real run.
- Real local Tier 2 model startup was not loaded. Safe validation should use synthetic or cached non-production model fixtures; mandatory CI should not download ML weights.
- Schema comparison is a PostgreSQL blocking baseline now that it has been locally verified. Future database-specific objects require explicit review.
- Downgrade and upgrade-with-existing-fixture data coverage remain application/backend test concerns, not infrastructure smoke coverage.
- External testing repository, Deep Testing, Trivy, Docker image validation and deployment remain outside this task.

## Recommended Task 07 scope

Task 07 may proceed with security hardening or further CI assurance that is explicitly justified. It should:

1. Preserve the migration, schema and readiness steps added here.
2. Use a real hosted workflow run before asserting hosted timings or branch protection.
3. Keep application test expansion with the testing engineer.
4. Avoid duplicate pytest suites or adding a separate migration job.
5. Do not introduce Docker image validation, Trivy, external repository integration or deployment automation unless separately scoped.
