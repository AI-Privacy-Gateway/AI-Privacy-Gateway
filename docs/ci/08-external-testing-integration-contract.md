# 08 — External Testing Integration Contract

- **Date:** 2026-12-13
- **Scope:** define and prepare a secure integration interface for a future external testing repository.
- **Application changes:** none. No application logic, test assertions, feature flags, Deep Testing profiles or deployment automation changed.
- **Workflow changes:** none. `.github/workflows/ci.yml`, `.github/workflows/integration.yml`, and `.github/workflows/testing-gate.yml` are unchanged.
- **Hosted validation:** no GitHub-hosted workflow run was observed.

## Existing testing architecture

### Workflows

| Workflow | Current role | Mandatory jobs/gate | Limitation for external testing |
|---|---|---|---|
| `.github/workflows/ci.yml` | Fast PR/push CI | Seven upstream jobs; `required-checks` requires all to succeed | No external repository interface and no external test execution |
| `.github/workflows/integration.yml` | PostgreSQL/API/container integration | Four upstream jobs; `integration-required` requires all to succeed | Internal tests and infrastructure only |
| `.github/workflows/testing-gate.yml` | Heavier eval/red-team lane | One `evals` job, not part of a mandatory gate | Intentionally unchanged; marker selection can collect nothing and the red-team CLI can report a successful scaffold skip |

The Fast CI mandatory upstream set remains exactly:

- `code-quality`
- `secret-scanning`
- `local-backend`
- `cloud-backend`
- `extension`
- `dashboard`
- `website`

The Integration CI mandatory upstream set remains exactly:

- `local-integration`
- `cloud-integration`
- `local-container`
- `cloud-container`

Both gates use `if: always()`, transfer the `needs` result as an environment variable and reject missing, failed, cancelled or skipped upstream jobs.

### Internal pytest interfaces

- Local pytest configuration (`local-backend/pytest.ini`) collects `tests` and `../packages/dlp_core` and registers `integration`, `postgres`, `contract`, `security`, and `regression` markers.
- Cloud pytest configuration (`cloud-backend/pytest.ini`) collects `tests` and registers the same markers.
- Fast CI runs `python -m pytest -q --strict-markers -m "not postgres"` for local and cloud backends.
- Integration CI runs `python -m pytest -q --strict-markers -m "postgres or integration or contract"` for local and cloud backends.
- Cloud integration emits `integration-results.xml` and independently verifies exactly one successful unskipped PostgreSQL testcase named `test_postgres_end_to_end`.
- PostgreSQL tests require `TEST_POSTGRES_URL`; the PostgreSQL test is deliberately deselected by Fast CI rather than silently run against the wrong database.

Existing JUnit and gate conventions are reusable:

- machine-readable XML is parsed without shell interpolation;
- missing, malformed and unexpected JUnit content fails closed;
- explicit execution verification is preferred over collection-count thresholds;
- integration gate job names and `needs` results are checked explicitly;
- cancellation, skip and missing jobs are not successful results.

### Result and reporting utilities

Reusable `.github/scripts` utilities exist for:

- integration mandatory-gate validation;
- quality, dependency, static-security and container-security result classification;
- synthetic failure-fixture testing;
- fail-closed infrastructure/timeout/malformed-output handling.

The external testing result verifier added in this task follows the same style: it accepts JUnit XML and process metadata, validates fail-closed conditions and has no external side effects.

### Environment provisioning

The existing CI can provision:

- Ubuntu runners;
- Python 3.12;
- Node 24;
- PostgreSQL 16;
- Docker and Buildx;
- disposable local/cloud Uvicorn processes;
- synthetic cloud API keys and PostgreSQL service credentials;
- Docker networks for container/PostgreSQL integration;
- pinned model manifest infrastructure through `scripts/fetch_model.py`;
- synthetic evaluation and red-team code already present in the repository.

Existing application readiness interfaces are:

- Local: `http://127.0.0.1:18765/health` for Uvicorn smoke and `http://127.0.0.1:18766/health` for container smoke.
- Cloud: `http://127.0.0.1:18000/health` for Uvicorn smoke and `http://127.0.0.1:18001/health` for container smoke.
- Local health: `status=ok`, `service=pii-gateway-backend`, `version=1.0.0`.
- Cloud health: `status=ok`, `service=cloud-control-plane`, `version=1.0.0`.

Existing synthetic feature flags used for CI include:

- `DLP_VAULT_PERSIST=false`
- `DLP_FILE_STRICT=false`
- `DLP_TIER2_ENABLED=false`
- `DLP_WARM_TIER2=false`
- `DLP_OTEL_ENABLED=false`
- `CLOUD_COPILOT_ENABLED=false`
- `CLOUD_INSIGHTS_ENABLED=false`
- `CLOUD_SYNC_ENABLED=false` where local behavior requires sync isolation

No application feature flag default is changed by this task.

### External testing scaffolding

There is no external testing repository integration in this repository. Existing scaffolding is limited to:

- the unchanged self-skipping/testing-gate workflow;
- pinned model manifest support;
- synthetic eval/red-team source and test data;
- JUnit result verification for PostgreSQL;
- reusable fail-closed scripts and gate utilities;
- a result-verification utility and synthetic fixture suite added for future external JUnit reports.

There is no confirmed external repository URL, revision, authentication contract, installation command or test command.

## Ownership boundaries

### Testing engineer owns

- external repository identity and approved access policy;
- external test source and test assertions;
- dependency and lockfile maintenance;
- test profiles and execution profiles;
- test selection and expected execution duration;
- synthetic test data and model resources;
- machine-readable result format and artifact names;
- pass/failure/skip semantics for each profile;
- required testcase guarantees and any future thresholds;
- cleanup behavior and known limitations;
- remediation of application failures observed by approved tests.

### CI/CD engineer owns

- secure workflow checkout and immutable revision pinning;
- bounded execution and runner provisioning;
- service readiness and PostgreSQL/container lifecycle;
- secrets and permissions boundary;
- fixed workflow command contract after testing handoff;
- JUnit/result verification and artifact publication;
- mandatory gate wiring after approval;
- infrastructure failure classification and cleanup;
- hosted run observation and branch-protection validation.

The CI/CD engineer must not invent test commands, suites, acceptance thresholds or external repository identity.

## External testing integration contract

The following fields are **PENDING TESTING ENGINEER CONFIRMATION** unless marked as derived from this repository.

### Repository identity

| Field | Status / requirement |
|---|---|
| Repository owner | Pending |
| Repository name | Pending |
| Visibility: public or private | Pending |
| Authentication requirements | Pending; documented options are below |
| Approved immutable commit SHA or release reference | Pending; must be full immutable revision, never branch name |
| Supported Doppel revision or compatibility range | Pending |
| Code review and ownership policy | Pending |

### Execution environment

| Field | Status / requirement |
|---|---|
| Supported operating systems | Pending |
| Python version | Pending; 3.12 is the current Doppel CI baseline |
| Node version, if used | Pending; 20 is the current Doppel baseline |
| Dependency installation command | Pending |
| Dependency lockfiles or hashes | Pending |
| Required system packages | Pending |
| Docker requirements | Pending |
| PostgreSQL requirements | Pending; existing CI provides PostgreSQL 16 |
| Required application services | Pending |
| Required model resources | Pending; model revisions must be immutable |
| Expected CPU | Pending |
| Expected memory | Pending |
| Expected disk | Pending |
| Network access requirements | Pending; must be deny-by-default where possible |

### Application interfaces

| Field | Status / requirement |
|---|---|
| Local backend base URL | Derived: `http://127.0.0.1:18765` for Uvicorn or `http://127.0.0.1:18766` for container smoke |
| Cloud backend base URL | Derived: `http://127.0.0.1:18000` for Uvicorn or `http://127.0.0.1:18001` for container smoke |
| Health endpoints | Derived: `/health` |
| API authentication | Pending for external suite; existing local/cloud test keys must remain synthetic |
| Required feature flags | Pending; defaults must not be changed silently |
| Synthetic test configuration | Pending testing engineer definition |
| Service readiness conditions | Ready requires existing `/health` contract and any documented dependency-specific readiness |

### Test execution

| Field | Status / requirement |
|---|---|
| Test entry point | Pending |
| Supported test profiles | Pending; no Deep Testing profile is defined here |
| Test selection arguments | Pending |
| Expected execution duration | Pending |
| Timeout requirement | Pending; must become a bounded explicit workflow/job timeout before activation |
| Exit-code contract | Pending; verifier requires process exit 0 plus a valid report |
| Retry policy | Pending; retries must not hide infrastructure or assertion failure |
| Cleanup behavior | Pending; cleanup must run after success and failure |

### Test outputs

| Field | Status / requirement |
|---|---|
| JUnit XML or equivalent | Required or pending until testing engineer confirms format |
| Execution summary | Pending |
| Failed test identifiers | Pending format |
| Skipped test identifiers | Pending format |
| Coverage report | Optional and pending |
| Security findings | Optional and pending |
| Model evaluation report | Optional and pending |
| Artifact paths | Pending |
| Artifact retention | Pending |

### Acceptance criteria

No acceptance threshold is invented in this task. The following values are pending confirmation:

- minimum required test execution;
- required test profiles;
- failure threshold;
- skip policy;
- missing-report policy;
- malformed-report policy;
- infrastructure-failure policy;
- partial-execution policy;
- retry policy;
- approval/ownership requirements;
- branch/environment eligibility;
- release-blocking exception process.

No external job may be enabled until these fields are explicit and reviewed.

## Integration approach comparison

| Approach | Security | Reproducibility | Authentication | Ownership separation | Result collection | CI complexity | Maintenance | Assessment |
|---|---|---|---|---|---|---|---|---|
| Checkout external repo at immutable SHA/release | Good if code review, isolation and no secrets | Strong | PAT/GitHub App/private deploy credentials; public repo needs none | Clear source ownership | Upload/report in current job | Low to medium | Simple | **Recommended initial approach** |
| Cross-repository reusable workflow | Caller controls environment but external workflow code is another trust boundary | Strong when workflow SHA-pinned | GitHub App/PAT or repository allowlisting | Strong ownership separation | Caller can consume artifacts/results | Medium to high | Requires workflow contract and version synchronization | Consider only after checkout approach is insufficient |
| Git submodule | Pinned by parent commit, but submodule updates require parent review | Strong | Separate private-submodule credentials may be needed | Weak/moderate | Local artifacts | Medium | Submodule update/credential maintenance | Not recommended initially |
| Versioned package | Good if package provenance and signatures are enforced | Good at locked version | Package registry credentials | Strong test ownership | Package emits/report uploads | Medium | Registry and release process | Deferred until a real package contract exists |
| Separate remote workflow/trigger | Depends on remote isolation and callback trust | Can pin remote workflow/revision | Need cross-workflow identity and least privilege | Strong | Remote artifacts or callback | High | Two systems and eventual consistency | Deferred pending cross-repository need |

## Recommended integration architecture

Use a dedicated job inside Integration CI only after the external testing contract exists. The initial implementation should:

1. checkout the existing Doppel integration commit;
2. provision PostgreSQL and application services using the existing local/container patterns;
3. check out the external repository with `actions/checkout@v7` and an immutable full commit SHA;
4. install dependencies only from testing-engineer-provided lockfiles/manifests;
5. run only the fixed entry point and reviewed profile from the handoff contract;
6. bound execution with explicit workflow/job timeout and process-level timeout;
7. emit JUnit XML or another previously approved machine-readable artifact;
8. verify the report and process metadata with the fail-closed verifier;
9. upload reports and summaries with `if: always()`;
10. run cleanup and surface infrastructure/test failures distinctly;
11. add the job to `integration-required.needs` only after real execution is proven;
12. leave the Fast CI gate unchanged and leave `testing-gate.yml` unchanged.

Do not add an inactive external job, placeholder success or `continue-on-error`. Do not represent an uncollected or skipped suite as success.

## Authentication and repository access

The default `GITHUB_TOKEN` is not assumed to access a separate private repository.

Approved options, in least-privilege order:

1. Public repository: immutable checkout with repository contents read-only.
2. Private repository: a short-lived, repository-scoped GitHub App installation token limited to read contents on the approved repository.
3. If GitHub App installation is unavailable: a narrowly scoped deploy credential or read-only credential with repository/asset scope limited to the external testing repository.

Credentials must:

- be issued by the repository owner;
- be short-lived or automatically rotated;
- grant only contents/read access needed for checkout;
- never be logged or uploaded;
- not be passed to untrusted test code;
- not be available to forked pull requests;
- not be broad organization credentials or long-lived personal access tokens;
- be replaced through approved secret tooling rather than embedded in workflow files.

No credential was created or requested for this task.

## Security and trust boundaries

- External source must be pinned to an approved immutable revision and reviewed in the external repository.
- External code must run only after Doppel and testing ownership approve it for CI execution.
- Workflow permissions remain read-only except narrowly scoped artifact upload operations already provided by Actions.
- Do not use `pull_request_target` to execute external testing or application code.
- Forked PR runs must not receive repository secrets or private-repository installation tokens.
- Prefer running external tests for trusted refs (`push`/approved review) until the trust model is approved.
- Never expose production database credentials, real PII, production API keys or external LLM credentials.
- The external testing job may use only disposable PostgreSQL, synthetic test keys and synthetic test records.
- External tests must not be given write access to repository secrets or unrestricted network access beyond an approved contract.
- Artifact uploads must be treated as untrusted content and must not execute as part of the gate.
- JUnit and summaries must not contain secret values, real prompt text or real PII.
- External code must not receive the default credential with broader permissions than checkout needs.
- External code must not be able to alter the mandatory gate definition or substitute workflow results.

Team approval is required for:

- the repository trust boundary and private-repository authentication method;
- exact secret availability, if any;
- PR/fork trigger eligibility;
- network policy and model download policy;
- synthetic PII and test-data classification;
- required profile and threshold semantics;
- artifact retention and redaction.

## Execution interface

No external test command is activated today. The future workflow interface should be a fixed, reviewed entry point rather than shell text supplied by pull requests or workflow dispatch inputs.

Required interface fields:

- `external_repository_revision`: approved full commit SHA or immutable release reference;
- `external_working_directory`: fixed path under the runner workspace;
- `test_command`: fixed repository-reviewed command and argument vector, not a shell string;
- `timeout_seconds`: positive bounded value supplied by the workflow contract;
- `junit_report_path`: fixed machine-readable artifact path;
- `summary_report_path`: optional fixed summary path;
- `required_testcases`: optional explicit testcase identities agreed by the testing engineer;
- `synthetic_environment`: fixed environment/feature flags supplied by workflow files;
- `readiness`: existing service readiness checks;
- `cleanup`: fixed cleanup steps that run on success and failure.

The interface must not use `eval`, shell-string interpolation or `shell=True`. An untrusted PR must not be able to supply an arbitrary command. Repository-owned workflow configuration may be changed only through normal review and approval.

The existing `.github/scripts/external_test_report.py` implements fixed JUnit/process verification. It is intentionally independent of checkout and test execution. It accepts a JUnit path, process exit code and explicit timeout/cancellation/cleanup flags, and optional exact required testcase identifiers. It does not permit permanent test-count thresholds.

## Result verification

Use the external report verifier with the process exit code and execution metadata.

| Condition | Required behavior |
|---|---|
| Successful execution | Exit code 0, report parses, at least one testcase executes, no failure/error/skipped testcase in the enforced profile and agreed required testcase guarantees are present |
| Assertion failure | Fail the external test job and gate; preserve failed testcase IDs |
| Infrastructure failure | Fail closed and distinguish it from assertions |
| Missing report | Fail closed |
| Malformed report | Fail closed |
| Zero collected tests | Fail closed; never infer success |
| All tests skipped | Fail closed for an enabled external check |
| Partial execution | Fail unless the testing-engineer-approved required testcase/profile guarantee is satisfied |
| Timeout | Fail closed; kill the process and run cleanup |
| Unexpected exit code | Fail closed regardless of report content |
| Cancelled execution | Fail; cancelled upstream/step/job is not success |
| Cleanup failure | Fail closed even if tests passed; cleanup failure is infrastructure failure |

All tests skipped and zero collected tests are explicitly rejected. No permanent test count is imposed. Required testcase identities and thresholds must be supplied by the testing engineer as an approved contract for a profile.

## Artifact collection

Future activation should publish, where available:

- JUnit XML;
- concise JSON/text execution summary;
- failed and skipped testcase identifiers;
- optional approved coverage report;
- optional security findings;
- optional model evaluation report;
- bounded external-run logs with secret/PII redaction;
- cleanup status;
- external revision and Doppel revision identity.

Artifacts must use `if: always()` and must not be mistaken for a passing gate if verification fails. Retention and names require testing-engineer confirmation.

## Future CI activation plan

1. Obtain the testing-engineer handoff and repository contract.
2. Verify public/private visibility and authentication requirements.
3. Verify and record an approved immutable external commit SHA or release reference.
4. Add a dedicated Integration CI job without changing Fast CI.
5. Use the existing integration service provisioning and readiness steps.
6. Add the external checkout and dependency installation steps in the dedicated job.
7. Run external tests with a fixed command vector and bounded timeout.
8. Place JUnit/results under a fixed artifact path.
9. Run external-test and JUnit verification.
10. Upload artifacts even on failure.
11. Add cleanup for the external process, application services, containers and database.
12. After at least one genuine hosted run, add the job ID to `integration-required.needs`.
13. Only then let branch protection require `integration-required`.
14. Do not modify `required-checks`, Fast CI upstream names or `testing-gate.yml`.

The external job should not replace or duplicate the existing four mandatory Integration upstream jobs.

## Testing engineer handoff checklist

Testing engineer must deliver:

- [ ] Repository owner and repository name
- [ ] Repository visibility and authentication requirements
- [ ] Approved immutable commit SHA or immutable release reference
- [ ] Compatible Doppel revisions and supported revision policy
- [ ] Supported operating systems
- [ ] Python and Node versions
- [ ] Dependency installation commands
- [ ] Dependency lockfiles/manifests and integrity policy
- [ ] Required system packages
- [ ] Docker/PostgreSQL requirements
- [ ] Required application services and health endpoints
- [ ] Required model resources and immutable model revisions
- [ ] CPU, memory and disk requirements
- [ ] Local/cloud base URLs and API authentication requirements
- [ ] Required feature flags and synthetic environment configuration
- [ ] Synthetic test data and PII-safe fixtures
- [ ] Fixed test entry point
- [ ] Supported test profiles and selection arguments
- [ ] Expected runtime and bounded timeout
- [ ] Exit-code contract
- [ ] Retry and cleanup policy
- [ ] JUnit/equivalent report location and schema
- [ ] Execution summary and failed/skipped identifier format
- [ ] Optional coverage/security/model report paths
- [ ] Artifact retention expectations
- [ ] Minimum required execution guarantee
- [ ] Required testcase/profile guarantees agreed with CI/CD owner
- [ ] Failure, skip and partial-execution policy
- [ ] Infrastructure failure policy
- [ ] Approval owners and exception process
- [ ] Known limitations and unsupported platforms

CI/CD responsibilities after receipt:

- review the contract and service readiness;
- implement a fixed workflow entry point;
- provision and isolate services;
- securely check out the external revision;
- execute the approved command with timeout/cleanup;
- verify machine-readable results;
- publish artifacts;
- add to `integration-required` only after real hosted validation;
- preserve existing gates and testing-gate behavior.

## Actual validation

The following validation should be run after implementation. These are documented results only when the command actually executes.

| Check | Status |
|---|---|
| External verifier synthetic success, assertion-failure, missing, malformed, zero, all-skipped, partial, timeout, exit-code, cancellation and cleanup fixtures | Passed: 11 unittest cases |
| Existing integration gate fixtures | Passed: success, missing, malformed, non-object, skipped, cancelled and failed needs cases |
| Existing quality reporter fixtures | Passed: 8 unittest cases |
| Existing dependency reporter fixtures | Passed: 12 unittest cases |
| Existing static-security reporter fixtures | Passed: 11 unittest cases |
| Existing container-security reporter fixtures | Passed: 10 unittest cases |
| Repository blocking Ruff scope | Passed |
| New external verifier files Ruff scope | Passed |
| Actionlint all workflows | Not run: no local binary was available on `PATH` or at `/tmp/actionlint` |
| Workflow YAML parsing | Passed for `ci.yml`, `integration.yml`, and `testing-gate.yml` |
| `git diff --check` | Passed |
| GitHub-hosted workflow run | Not observed |

No external testing repository was available or executed. No hosted workflow success is claimed.

## Deferred items and blockers

Remaining blockers:

- external repository owner, name and visibility are unknown;
- authentication method and credentials are unresolved;
- immutable external revision is unknown;
- compatible Doppel revisions are unknown;
- installation commands and lockfiles are unknown;
- test entry point and profiles are unknown;
- infrastructure/runtime requirements are unknown;
- expected artifact schemas and retention are unknown;
- acceptance thresholds and required testcase guarantees are unknown;
- PR/fork trust eligibility is unapproved;
- no hosted run or branch-protection result is available.

Deferred by scope:

- Deep Testing profiles and thresholds;
- testing-gate activation or modification;
- release automation;
- deployment automation;
- real external test repository integration;
- real external test execution;
- production database or external LLM credentials;
- arbitrary-test-count enforcement.

## Reusability assessment

Mechanisms that can be reused:

- existing Fast and Integration gate failure classification;
- existing pytest marker and JUnit conventions;
- existing PostgreSQL and Uvicorn/container provisioning;
- existing synthetic cloud credentials and feature flags;
- existing artifact upload patterns;
- existing fixed timeout and cleanup traps;
- existing pinned model manifest validation;
- existing report scripts and synthetic fixture style.

Mechanisms that must be confirmed before activation:

- external checkout credentials and repository trust;
- external dependencies and lockfiles;
- external command entry point;
- external profile selection;
- external report format and required testcase contract;
- external cleanup and data lifecycle;
- external retention and redaction requirements.
