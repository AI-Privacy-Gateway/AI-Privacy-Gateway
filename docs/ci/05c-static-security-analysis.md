# 05C — Python static security analysis

- **Date:** 2026-12-13
- **Scope:** Bandit static security analysis for Python source code.
- **Application changes:** none. No application, cryptographic, privacy, test assertion, or feature-flag behavior was changed.
- **Hosted validation:** no GitHub-hosted workflow run was observed.
- **Enforcement:** report-only. Historical findings do not fail the mandatory code-quality job.

## Scanner version and installation

- **Bandit:** `bandit==1.9.4`
- **Python:** 3.12; verified in the workspace with Python 3.12.15.
- **Installation:** `.github/requirements-ci.txt` is installed in the existing code-quality environment with the pinned Ruff, mypy, pip-audit, and Bandit tooling.
- **Method:** `python -m bandit -r local-backend cloud-backend packages/dlp_core scripts .github/scripts -f json -q`.
- **Dependencies:** Bandit 1.9.4 brings its small PyYAML, stevedore, rich, markdown-it-py, pygments, and mdurl runtime dependency chain. No application, Torch, Transformers, GLiNER2, cryptography, database, or other ML packages are installed solely for Bandit.
- **Integrity:** the exact PyPI package pin is verified locally by `python -m bandit --version`; CI installs the same exact requirements file. A package hash pin was not available in the existing tool installation pattern and was not added as an application lock.

## Scan scope and inventory

Bandit scanned 180 Python files in the live scan, with no broad exclusions. The scope is:

| Scope | Purpose and sensitive surfaces |
| --- | --- |
| `local-backend/app` | PII masking/de-masking, mapping vault, authentication, document processing, temporary files, local network requests, logging, and fail-closed behavior |
| `cloud-backend/app` | Authentication and authorization, database access, tenant isolation, audit trails, API routing, and external communication |
| `packages/dlp_core` | Fernet sealing, vault and key storage implementations, detection, masking, spans, routing, and residual scanning |
| `packages/dlp_core/eval` | Synthetic evaluation and red-team utilities, subprocesses, hashing, and generated test data |
| Test modules | pytest assertions and synthetic credentials, keys, database values, IP addresses, subprocesses, and temporary files |
| `scripts` | Model fetching and repository utility behavior |
| `.github/scripts` | Existing quality, dependency, and static-security reporting and subprocess infrastructure |

Generated virtual environments, notebooks, JavaScript, TypeScript, and containers are outside this Python source task. Test modules and evaluation/red-team utilities are scanned and reported separately rather than excluded.

## Security baseline

The live local scan completed on Python 3.12.15 with Bandit 1.9.4.

- **Exit code:** 1, because findings were present.
- **Duration:** 4.63 seconds.
- **Files scanned:** 180.
- **Findings:** 1,323.
- **Errors:** 0; no syntax or scanner scan errors were reported.

### Findings by severity and confidence

| Severity | Count | Confidence | Count |
| --- | ---: | --- | ---: |
| HIGH | 1 | HIGH | 1,305 |
| MEDIUM | 4 | MEDIUM | 16 |
| LOW | 1,318 | LOW | 2 |
| UNDEFINED | 0 | UNDEFINED | 0 |

Bandit severity and confidence are scanner classifications, not exploitability ratings. A finding is not asserted to be exploitable without reachability and context evidence.

### Findings by component

| Component | Findings |
| --- | ---: |
| Test-related | 1,247 |
| Evaluation/red-team | 48 |
| CI tooling | 10 |
| dlp_core production source | 7 |
| Local backend production source | 6 |
| Cloud backend production source | 4 |
| Local utilities | 1 |

### Findings by rule

| Rule | Count | Primary context |
| --- | ---: | --- |
| `B101` assert-used | 1,263 | Predominantly pytest asserts and test contracts |
| `B105` hardcoded-password-string | 15 | Synthetic test values and test names; requires no credential exposure |
| `B404` import-subprocess | 12 | Reporting scripts and test/evaluation subprocess usage |
| `B603` subprocess-without-shell-equals-true | 11 | Controlled subprocess calls and test execution |
| `B110` try-except-pass | 8 | Best-effort/degraded-mode exception handling |
| `B311` random | 7 | Evaluation, generator, and test randomness not used as cryptographic randomness |
| `B608` hardcoded-sql-expressions | 2 | Synthetic SQL in credential-migration tests |
| `B607` partial-executable-path | 1 | CI reporting script executable resolution |
| `B324` hashlib-insecure-hash-function | 1 | Evaluation candidate deduplication hash |
| `B310` urllib-urlopen | 1 | Cloud sync external HTTP communication |
| `B104` hardcoded-bind-all-interfaces | 1 | IP-address test parameter |
| `B112` try-except-continue | 1 | Document-processing resilience path |

## High-priority review

### 1. `B324` — weak SHA1 in evaluation utility

- **Location:** `packages/dlp_core/eval/bakeoff.py:44`
- **Severity/confidence:** HIGH/HIGH
- **CWE:** CWE-327
- **Evidence:** `text_key` truncates a SHA-1 digest for an evaluation-candidate mapping. Searches show the result is used to deduplicate and index predicted text during bake-off processing, not to authenticate data or protect a cryptographic secret.
- **Assessment:** confirmed false positive for cryptographic use. It is context-dependent only to the extent that future code must not begin using this helper for security-sensitive identity or integrity.
- **Remediation:** if the helper remains explicitly non-security use, document that intent and consider `usedforsecurity=False` in a future separate cleanup. No change was made in this task.

### 2. `B310` — URL open in cloud sync

- **Location:** `local-backend/app/cloud_sync.py:223`
- **Severity/confidence:** MEDIUM/HIGH
- **CWE:** CWE-22
- **Evidence:** `urllib.request.urlopen` sends JSON to the configured cloud URL. Startup validates HTTPS or loopback HTTP, and cloud sync exits unless it is enabled with credentials. The finding is below the High-severity category but is high-confidence and network-sensitive.
- **Assessment:** context-dependent. It is not a confirmed SSRF: URL source is environment configuration and startup performs a scheme/host check. Redirect behavior, DNS rebinding, and private-network policy are not fully proven by Bandit.
- **Remediation:** responsible owner should review redirect handling, URL canonicalization, DNS/IP policy, and TLS configuration. Prefer an explicit approved-host policy and fail closed if redirects leave the configured security boundary. No application source was changed.
- **Triage:** further investigation.

### 3. `B608` — SQL string construction in credential test

- **Location:** `cloud-backend/tests/test_credentials.py:90` and `:97`
- **Severity/confidence:** MEDIUM/LOW
- **CWE:** CWE-89
- **Evidence:** synthetic SQL migration test uses `executescript` and inserts a fixed 64-character test token literal.
- **Assessment:** confirmed false positive for production SQL injection; these statements execute only in an isolated temporary SQLite test database.
- **Remediation:** no production remediation. A future test cleanup may make fixture construction clearer, but test assertions and behavior must remain unchanged.

### 4. `B104` — hardcoded all-interface address in test routing

- **Location:** `packages/dlp_core/test_routing.py:112`
- **Severity/confidence:** MEDIUM/MEDIUM
- **CWE:** CWE-605
- **Evidence:** the value `0.0.0.0` is part of a parameterized IP-address classification test. It does not create a listening socket or alter network binding.
- **Assessment:** confirmed false positive for a live bind operation.
- **Remediation:** none.

## Context-dependent and false-positive assessment

- **B101 asserts:** 1,263 findings are test/assert patterns. Bandit cannot distinguish pytest test assertions from production assertions. Test assertions remain in scope and are reported separately.
- **B105 hardcoded password strings:** reviewed as synthetic test data and redacted examples. No real credential value is reproduced here.
- **B311 random:** evaluation and test randomness is not used for cryptographic key, nonce, or authentication generation based on file context. Treat as context-dependent if a utility moves into production.
- **B404/B603/B607 subprocess:** subprocess calls are controlled tool/test invocations or evaluation utility subprocesses. CI tests do not pass attacker-derived command strings. Retain for review if subprocess input boundaries change.
- **B110/B112 exception pass/continue:** degraded document-processing and cloud-resilience behavior requires reachability review. These findings are not automatically defects.
- **B608 SQL tests:** synthetic test SQL only.
- **B104 test IP:** synthetic classifier input only.

No finding was declared false positive solely because it appeared in a test or synthetic utility. The classifications above are supported by source intent and call context.

## Reporting and failure handling

`.github/scripts/static_security_report.py` executes Bandit under the existing code-quality job and publishes counts to `GITHUB_STEP_SUMMARY`.

Bandit findings are report-only. The step returns 0 for valid exit 0 with zero findings or valid exit 1 with findings. It returns 2 for:

- missing Bandit executable;
- missing or invalid scan target;
- malformed or empty JSON;
- invalid JSON structure or finding entries;
- Bandit `errors` entries;
- unexpected exit codes;
- scanner crashes;
- timeout over 300 seconds;
- exit/findings mismatches;
- unrecognized severity or confidence values.

The reporter emits component, severity, confidence, rule, CWE, and file counts. It does not print source snippets or values. Invalid and infrastructure failures are blocking at the code-quality job boundary; known findings are not blanket-continued or hidden.

Synthetic fixture tests cover clean JSON, finding JSON, malformed JSON, invalid structure, exit/findings mismatch, scanner scan errors, timeout, missing target, unexpected exit, and reporter entry-point failure.

## CI architecture

Bandit remains in `code-quality`; no separate security job was introduced.

- **Seven mandatory upstream jobs:** unchanged.
- **Required gate:** unchanged and still requires `code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, and `website`.
- **Least privilege:** workflow and job permissions remain read-only.
- **Timeout:** code-quality remains 10 minutes; the Bandit subprocess has an explicit 300-second timeout.
- **Integration/testing gate:** unchanged; `integration-required` and `testing-gate.yml` were not modified.
- Bandit cannot be silently skipped: missing target, missing executable, malformed output, timeout, unexpected exit, or scan errors return nonzero from code-quality.

## Performance impact

The live scan completed in 4.63 seconds for 180 files. The CI impact should remain small and is primarily the lightweight Bandit package installation plus recursive source analysis. Bandit does not install application or ML dependencies and does not import application modules.

## Remediation backlog

| Finding | Component | Severity/confidence | Evidence | Potential impact | Recommended remediation | Owner | Triage |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B310 | local-backend cloud sync | Medium / High | `urllib.request.urlopen` with environment-configured cloud URL | Redirects, DNS policy, TLS downgrade or unintended network access | Review URL, redirect, DNS, private-network and TLS boundaries; fail closed outside approved HTTPS/localhost policy | Local backend/network owner | Further investigation |
| B324 | dlp_core eval | High / High | SHA-1 candidate deduplication key | Misuse if copied into authentication or integrity code | Keep explicitly non-security or add `usedforsecurity=False`; document prohibition from security use | dlp_core eval owner | Confirmed false positive |
| B608 | cloud-backend test | Medium / Low | Synthetic SQLite migration SQL | None in production test context | No production fix; preserve test isolation | Cloud test owner | Confirmed false positive |
| B104 | dlp_core test | Medium / Medium | Parameterized IP classifier input | None; no socket binding | No remediation | dlp_core test owner | Confirmed false positive |

No cryptography or privacy implementation source was changed to remediate these findings.

## Validation

| Check | Actual result |
| --- | --- |
| Bandit pin | `1.9.4` verified under Python 3.12.15 |
| Full source scan | 180 files, 1,323 findings, exit 1, 4.63 seconds, 0 scanner errors |
| Clean synthetic scanner result | Fixture test passed |
| Synthetic finding result | Fixture test passed |
| Malformed JSON fixture | Fixture test passed |
| Missing-target fixture | Fixture test passed |
| Scanner-failure fixture | Fixture test passed |
| Timeout fixture | Fixture test passed |
| Unexpected exit fixture | Fixture test passed |
| Static reporter fixture suite | 11 tests passed |
| Existing quality reporter suite | 8 tests passed |
| Existing dependency reporter suite | 12 tests passed |
| Ruff scripts | Passed |
| Blocking Ruff | Existing checked command passed locally |
| Actionlint | Passed on all `.github/workflows/*.yml` files |
| Workflow YAML parsing | Passed; seven-job required gate dependency list parsed and matched exactly |
| Mandatory gate fixtures | Existing gate behavior was already fixture-validated in Tasks 04A/04B/05A/05B; no gate file or dependency list changed in this task |
| `git diff --check` | Passed |

## Future enforcement policy

Do not block on the reviewed historical baseline. A future task may introduce narrow enforcement only after:

1. baseline review is approved by application and security owners;
2. newly introduced findings are compared with the reviewed baseline;
3. confirmed genuine defects are fixed or explicitly blocked;
4. context-dependent findings receive documented reachability evidence;
5. exceptions name an owner, rule/location or narrow component, reason, review date, and expiration date;
6. configuration changes are reviewed and tested; and
7. B101/assert and synthetic test/evaluation baselines are not silently used to create broad exclusions.

Recommended blocking candidates are newly introduced High-severity/High-confidence findings and confirmed defects in cryptography, authentication, authorization, vault isolation, sensitive data handling, SQL execution, file processing, deserialization, logging, and external communication. Existing historical findings remain report-only until individually reviewed. No broad `nosec`, rule, or directory suppression should be approved.

## Remaining blockers

- No GitHub-hosted Bandit or Fast CI run was observed.
- The live baseline is point-in-time and 1,323 findings require owner-level review.
- B310 network handling needs a security review of URL/redirect/DNS/TLS boundaries.
- Test/assert-heavy findings should not be converted into blanket exclusions.
- No Bandit baseline report was approved as an exception inventory.
- Dependency, container, Deep Testing, release, and deployment work remain outside scope.

## Task 05 summary

Task 05 now contains:

- **05A:** Gitleaks secret baseline and exact scoped historical exceptions.
- **05B:** pip-audit/npm audit dependency baselines and report-only advisory handling.
- **05C:** Bandit Python static-security baseline and report-only infrastructure.

Secret scanning, dependency scanning, and static security scanning remain separate, report-only or fail-closed according to their own documented policies. Dependency and static findings do not block development merely because historical findings exist; scanner and reporting infrastructure failures do block mandatory jobs.

## Task 06 readiness

The repository is ready to proceed to a separately scoped Task 06 only after the user decides the scope of that task. This Task 05C does not start Task 06. No hosted-run claim is made.
