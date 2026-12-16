# 04A — Workflow and Python lint validation

- **Date:** 2026-12-13
- **Scope:** validate existing GitHub Actions workflows, audit Python lint debt, and add incremental quality enforcement to Fast CI.
- **Architecture preserved:** Fast CI, Integration CI, and the separate Testing gate remain distinct. No application logic or test assertions were changed.
- **GitHub-hosted run:** none observed; all results below are local.

## Tool versions and installation

| Tool | Version | Installation and verification |
| --- | --- | --- |
| Actionlint | 1.7.12 | Downloaded the Linux amd64 release asset from the versioned GitHub release URL. Verified it against the release's `actionlint_1.7.12_checksums.txt` before execution. Fast CI repeats this version-pinned checksum check. |
| Ruff | 0.17.7 | Pinned as `ruff==0.17.7` in `.github/requirements-ci.txt`; installed with pip in the quality job's Python 3.12 environment. |
| Python for lint job | 3.12 | Set up with the existing `actions/setup-python@v7` and workflow `PYTHON_VERSION`. No application, ML, or model dependencies are installed. |

The Actionlint release and its published checksum were verified locally. The action references elsewhere in the workflows remain on their existing major tags; action SHA pinning was not part of this task.

## Actionlint findings

Actionlint 1.7.12 was run against every current workflow: `.github/workflows/ci.yml`, `.github/workflows/integration.yml`, and `.github/workflows/testing-gate.yml`.

**Result: passed with zero findings in all three workflows.** No issues were reported for workflow syntax, expressions, job dependencies, context references, environment declarations, service configuration, shell blocks, concurrency, or triggers. In particular, the existing `testing-gate.yml` has no finding that would require limiting enforcement to only Fast and Integration CI. That file was not modified; Fast CI runs Actionlint over all `*.yml` workflows.

## Ruff baseline audit

The pre-configuration audit used Ruff's default rule selection (`E4`, `E7`, `E9`, `F`) in isolated mode over `local-backend`, `cloud-backend`, `packages/dlp_core`, and `scripts`. This prevents the newly added config from affecting the baseline. No files were auto-fixed or reformatted.

**Total: 151 findings.** The breakdown below distinguishes style/readability from import findings that merit review. Severity is practical impact, not a security rating.

| Rule | Finding and practical impact | Severity | Local backend | Cloud backend | dlp_core | Scripts | Total |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| E401 | Multiple imports on one line; readability only. | Low, style | 2 | 0 | 1 | 0 | 3 |
| E402 | Import after module-level statements; can be order-sensitive. Current occurrences are test setup/import sequences and were not reordered. | Low to medium, review | 4 | 3 | 2 | 0 | 9 |
| E701 | Multiple statements on one line after a colon; readability only. | Low, style | 7 | 0 | 0 | 0 | 7 |
| E702 | Semicolon-separated statements; readability only. | Low, style | 66 | 7 | 11 | 0 | 84 |
| E731 | Lambda assigned to a name; style/readability. | Low, style | 0 | 0 | 4 | 0 | 4 |
| E741 | Ambiguous one-letter identifier; readability. | Low, style | 3 | 1 | 31 | 0 | 35 |
| F401 | Import unused in that file; may be stale code or intentional re-export. One local engine import is documented in source as an intentional `residual_scan` re-export; the other findings are not confirmed runtime defects from lint evidence alone. | Medium, review | 3 | 6 | 0 | 0 | 9 |
| **Total** |  |  | **85** | **17** | **49** | **0** | **151** |

The default audit identified no E9 parser/source errors and no other independently confirmed correctness defect. F401 findings remain visible as historical debt rather than being auto-fixed.

## Blocking Ruff policy

The root `.ruff.toml` enables `E9` and all `F` (Pyflakes) rules. These prioritize source/parser failures and likely correctness problems such as undefined names, invalid local-variable use, redefinitions, and malformed constructs. Formatting, naming, complexity, annotation, and docstring enforcement are not enabled.

The existing nine F401 findings prevent immediately blocking the entire `F` family without exceptions. The config therefore has a temporary, rule-specific F401 exception for exactly these seven files:

- `cloud-backend/app/db.py`
- `cloud-backend/tests/test_endpoints.py`
- `cloud-backend/tests/test_production.py`
- `cloud-backend/tests/test_seeding.py`
- `local-backend/app/observability/metrics.py`
- `local-backend/app/pipeline/engine.py`
- `local-backend/app/services/masking.py`

No other files or rules are excluded. Review and remove each exception when its import is confirmed necessary, removed, or explicitly marked as an intentional public re-export. Do not broaden these exceptions. The blocking command is:

```sh
python -m ruff check local-backend cloud-backend packages/dlp_core scripts
```

The command passed locally using the committed Ruff config and pinned Ruff version.

## Fast CI and quality gate

Fast CI retains all five existing mandatory jobs and adds `code-quality`:

| Job ID | Check name | Timeout | Purpose |
| --- | --- | ---: | --- |
| `local-backend` | `local-backend (pytest)` | 30 min | Existing local and shared dlp_core Fast tests. |
| `cloud-backend` | `cloud-backend (pytest)` | 20 min | Existing cloud Fast tests with optimized dependencies. |
| `extension` | `extension (test + lint)` | 10 min | Existing extension tests and syntax lint. |
| `dashboard` | `dashboard (typecheck + build)` | 10 min | Existing dashboard checks. |
| `website` | `website (typecheck + lint + build)` | 15 min | Existing website checks. |
| `code-quality` | `code-quality (Actionlint + Ruff)` | 10 min | Checksum-verified Actionlint on every workflow and the blocking Ruff command. |
| `required` | `required-checks` | 5 min | Fail-closed aggregate of all six jobs above. |

The new job inherits the workflow's least-privilege `contents: read` permission. Its only Python package is the pinned Ruff tool; it does not install application or ML dependencies. The existing required-check name is unchanged, and its expected job list now includes `code-quality`.

The actual gate script was extracted from `ci.yml` and executed against fixtures. All expected outcomes matched:

| Fixture | Result |
| --- | --- |
| All six jobs successful | Pass |
| Upstream failure | Gate fails |
| Upstream skipped | Gate fails |
| Upstream cancelled | Gate fails |
| Required job missing | Gate fails |
| Malformed JSON | Gate fails |
| Non-object JSON | Gate fails |

No `continue-on-error` or failure suppression was added. Integration CI's jobs and gate are unchanged.

## Validation commands and actual results

| Validation | Actual result |
| --- | --- |
| Actionlint 1.7.12 on `.github/workflows/*.yml` | Passed; zero findings across Fast, Integration, and Testing gate workflows. |
| Ruff default-rule baseline (`--isolated --select E4,E7,E9,F`) | 151 diagnostics: E401 3, E402 9, E701 7, E702 84, E731 4, E741 35, F401 9. Component totals: local 85, cloud 17, dlp_core 49, scripts 0. |
| Pinned Ruff install from `.github/requirements-ci.txt` in Python 3.12 | Passed; installed Ruff 0.17.7. |
| Blocking Ruff command | Passed; “All checks passed!” |
| YAML parse of all three workflows with PyYAML 6.0.4 | Passed. Structural assertions confirmed six upstream Fast jobs, the required gate dependency list, read-only permissions, and no ML/application dependency install in `code-quality`. |
| Updated `required-checks` fixtures | Passed all seven fixtures above. |
| Fast local Python tests | `729 passed, 13 skipped` in 17.61s. The 13 skips are the existing bake-off skips. |
| Fast cloud Python tests | `152 passed, 1 deselected` in 17.07s; PostgreSQL is intentionally excluded from Fast CI. Four existing Alembic deprecation warnings were emitted. |
| `git diff --check` | Passed. |
| `testing-gate.yml` unchanged check | Passed; no diff. |

No GitHub-hosted run was observed or is claimed.

## Remaining blockers and Task 04B recommendations

- Observe a real GitHub-hosted Fast CI run before treating runner download behavior, job status propagation, or branch protection as verified.
- Keep `required-checks` as the Fast CI branch-protection check. Confirm the existing Integration CI branch-protection requirements separately; repository settings were not changed.
- Review the seven exact F401 exceptions and remove them incrementally. Expand lint rules only after auditing their baseline; do not enable broad style or formatting gates without a reviewed migration plan.
- Decide Task 04B scope independently. Recommended starting points are hosted-run verification, branch-protection verification, and cleanup of the temporary lint baseline. Dependency/secret scanning, formatting, mypy, Docker validation, and Deep Testing remain outside this task.

**Readiness:** Task 04A implementation and local validation are complete. The change is ready for review and a hosted Fast CI run, but hosted/branch-protection behavior remains unverified. No Task 04B work was started.