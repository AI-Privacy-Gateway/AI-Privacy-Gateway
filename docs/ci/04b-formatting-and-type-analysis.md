# 04B — Formatting and type-analysis baseline

- **Date:** 2026-12-13
- **Scope:** establish report-only Ruff formatting and mypy baselines in the existing Fast CI quality job.
- **Architecture preserved:** six Fast CI upstream jobs remain mandatory; Integration CI and the Testing gate are unchanged.
- **Application changes:** none. No application or existing test source, imports, annotations, or assertions were modified.
- **Hosted validation:** no GitHub-hosted workflow run was observed.

## Tool versions and dependencies

| Tool | Version | Use |
| --- | --- | --- |
| Ruff | 0.17.7 | Existing pinned formatter and blocking lint tool from `.github/requirements-ci.txt`. |
| mypy | 1.19.1 | Pinned static analyzer, configured for Python 3.12 in `.mypy.ini`. A CPython 3.12 manylinux wheel was downloaded successfully for compatibility verification. |
| Actionlint | 1.7.12 | Existing checksum-verified workflow linter, still blocking. |

The quality environment installs only Ruff and mypy. Mypy brings its lightweight pip-managed runtime dependencies (`mypy_extensions`, `pathspec`, and `typing_extensions`); no application dependencies, type-stub packages, cryptography, or model/ML packages are installed. There are no additional stubs required for the selected modules.

## Formatting baseline

Ruff Format ran in check-only mode over `local-backend`, `cloud-backend`, `packages/dlp_core`, and `scripts`. No files were formatted or changed. Ruff examined 174 tracked Python files:

| Component | Files checked | Correctly formatted | Need formatting |
| --- | ---: | ---: | ---: |
| `local-backend` | 74 | 4 | 70 |
| `cloud-backend` | 40 | 2 | 38 |
| `packages/dlp_core` | 59 | 0 | 59 |
| `scripts` | 1 | 0 | 1 |
| **Total** | **174** | **6** | **168** |

There were no formatter crashes or parsing/IO diagnostics. The direct check exits 1 because files need formatting; this is an expected baseline result, not a blocking CI failure. Ruff’s structured output is checked to contain only `unformatted` findings before it is treated as reportable.

## Initial mypy scope

The dedicated `.mypy.ini` targets these five model-independent shared-core modules:

| Module | Reason for inclusion |
| --- | --- |
| `packages/dlp_core/features.py` | Feature-flag registry and environment parser; deterministic configuration contract. |
| `packages/dlp_core/span.py` | Shared span and evidence data contract, with validation in its dataclass. |
| `packages/dlp_core/policy.py` | Shared action/schema types and deterministic policy/routing logic. |
| `packages/dlp_core/tier1/config.py` | Immutable Tier 1 configuration schema. |
| `packages/dlp_core/tier1/validators.py` | Pure deterministic validators using the Python standard library. |

These modules directly cover feature configuration, contracts, and deterministic validation without the Tier 2 model runtime. The configuration targets Python 3.12, checks function bodies (`check_untyped_defs`), reports error codes, and does not require full annotations or enable strict mode.

Two narrow import exceptions are declared: `follow_imports = skip` for the package modules `dlp_core` and `dlp_core.tier1`. The selected files live beneath those packages, whose `__init__.py` files re-export a wide runtime surface including vault, detector, residual scanner, and model-facing modules. Following those initializers caused an exploratory wider run to leave the five-module boundary, report missing optional `keyring`/`cryptography` imports, and surface an unrelated `vault.py` argument diagnostic. Skipping only the two package initializer modules prevents those unrelated modules from becoming accidental targets; it does not suppress diagnostics in the five selected files. No blanket `ignore_missing_imports` or `ignore_errors` is configured.

The configured mypy command parsed all five named files and completed with **zero type errors**. Its verbose log reports 76 total modules including interpreter/stub dependencies; that count is not the selected project scope. No source annotation was changed to obtain this baseline.

Deferred pending later scope review: `vault.py`, `keystore.py`, detection and merge runtime modules, Tier 1 engine/recognizers, Tier 2/model modules, backends, scripts, and tests. The exploratory package traversal findings are not hidden as a repository-wide clean baseline; they remain outside this initial scope for separate review.

## CI reporting and enforcement

The existing `code-quality` job now installs the pinned Ruff and mypy tools, then preserves the blocking checks:

```sh
actionlint .github/workflows/*.yml
python -m ruff check local-backend cloud-backend packages/dlp_core scripts
```

After those blocking checks, one reporting step runs `.github/scripts/quality_report.py`. It runs Ruff Format `--check` over all four components and mypy with `.mypy.ini`. It appends a concise counts-only table to `GITHUB_STEP_SUMMARY`; outside GitHub Actions it prints that same table. Formatting and selected-scope type errors do not fail the job during this adoption stage.

Expected exit classification is explicit:

- Ruff Format exit 0 with an empty JSON list means clean; exit 1 with only structured `unformatted` findings means a reportable baseline.
- mypy exit 0 with no diagnostics means clean; exit 1 is reportable only when every output line is a recognized mypy `error`/`note` diagnostic and at least one type error is present.
- Missing executables, timeouts, other exit codes, stderr from Ruff, malformed or unexpected JSON, invalid mypy output, and diagnostic/exit-code mismatches fail the reporting step. They are never converted to success.
- The reporter emits counts and diagnostic codes only, not source lines or application values.

Eight focused reporter tests cover clean results, expected baseline findings, malformed output, unexpected exit codes, and fatal errors returned through the reporter entry point. The existing required-checks gate still requires exactly `local-backend`, `cloud-backend`, `extension`, `dashboard`, `website`, and `code-quality`; no new job, `continue-on-error`, or gate exemption was added.

## Existing F401 exemptions

The seven file-specific F401 exemptions from Task 04A suppress nine findings. Ruff’s current diagnostics and classification are:

| File | Suppressed import(s) | Review |
| --- | --- | --- |
| `cloud-backend/app/db.py` | `sqlalchemy.func` | Historical unused import; remove when the file can be cleaned independently. |
| `cloud-backend/tests/test_endpoints.py` | `datetime.datetime` | Historical unused test import; remove with a test-only cleanup. |
| `cloud-backend/tests/test_production.py` | `datetime.datetime`, `datetime.timedelta` | Two historical unused test imports; remove with a test-only cleanup. |
| `cloud-backend/tests/test_seeding.py` | `pytest`, `app.db.Organization` | Two historical unused test imports; remove with a test-only cleanup. |
| `local-backend/app/observability/metrics.py` | `typing.Iterable` | Historical unused import; remove when convenient. |
| `local-backend/app/pipeline/engine.py` | `dlp_core.residual_scanner.scan as residual_scan` | Intentional compatibility re-export. Source documentation names both `engine.residual_scan` and `from app.pipeline.engine import residual_scan` consumers. Preserve the API; later replace the file-level exception with an explicit export declaration or a narrowly documented line-level exemption, covered by import tests. |
| `local-backend/app/services/masking.py` | `dlp_core.detection.DetectionResult` | Historical unused import; remove when the module can be cleaned independently. |

Eight imports across six files are historical unused-import debt; one is an intentional public compatibility re-export. This task does not edit any import or exemption. Remove the six-file historical debt in small reviewable changes, then delete each corresponding exemption. Keep the intentional export explicit and test its import path before narrowing its exception.

## Validation results

All checks below were run locally. Exit 1 for Ruff Format is expected because historical formatting findings are present; the CI reporter correctly converts only that recognized result into a successful report-only step.

| Check | Command / method | Result |
| --- | --- | --- |
| Actionlint version and checksum | Download `actionlint_1.7.12_linux_amd64.tar.gz`; `grep 'actionlint_1.7.12_linux_amd64.tar.gz$' /tmp/actionlint_checksums.txt \| (cd /tmp && sha256sum --check)` | Checksum matched; Actionlint reported version 1.7.12. |
| Actionlint all workflows | `/tmp/actionlint .github/workflows/*.yml` | Exit 0; zero findings across `ci.yml`, `integration.yml`, and `testing-gate.yml`. |
| Blocking Ruff | `/tmp/doppel-ci-venv/bin/python -m ruff check local-backend cloud-backend packages/dlp_core scripts` | Exit 0; “All checks passed!”. |
| Ruff Format baseline | `/tmp/doppel-ci-venv/bin/python -m ruff format --check local-backend cloud-backend packages/dlp_core scripts` | Exit 1 as expected; 168 would be reformatted, 6 already formatted, 174 checked. No source changes. |
| Initial mypy | `/tmp/doppel-ci-venv/bin/python -m mypy --config-file .mypy.ini --no-incremental` | Exit 0; five target modules parsed, zero type errors. |
| Python 3.12 wheel availability | `/tmp/doppel-ci-venv/bin/python -m pip download --no-deps --only-binary=:all: --python-version 3.12 --dest /tmp mypy==1.19.1` | Exit 0; CPython 3.12 manylinux wheel resolved. |
| Workflow YAML and job structure | PyYAML `BaseLoader` parse plus assertions on `.github/workflows/ci.yml` | Passed; exactly six upstream jobs and unchanged required dependency list. `integration.yml` and `testing-gate.yml` unchanged. |
| Reporter classification | `python3 .github/scripts/test_quality_report.py` | Exit 0; 8 tests passed, including expected diagnostics and simulated unexpected Ruff/mypy tool failures. |
| Reporter and summary | `/tmp/doppel-ci-venv/bin/python .github/scripts/quality_report.py` and `GITHUB_STEP_SUMMARY` fixture | Exit 0; correct counts published without source diagnostics. |
| Required gate fixtures | Extracted and ran the actual gate script for success, failure, cancellation, skip, missing job, unexpected result, malformed JSON, and non-object JSON | All 8 expected exit statuses matched. |
| Ruff on reporting scripts | `python -m ruff check .github/scripts` | Exit 0; no findings. |
| Git whitespace validation | `git diff --check` | Exit 0; no whitespace errors. |

Local validation used system Python 3.14.4 because Python 3.12 was not installed on this host. The mypy configuration explicitly targets Python 3.12, and the pinned wheel was separately resolved for 3.12. No full Fast CI suite or GitHub-hosted run was performed for this task.

## Remaining blockers and future enforcement

- Formatting debt is substantial (168/174 files), so formatting remains report-only. Do not format the repository as part of this baseline task.
- The selected mypy scope is clean, but package initializers and broader runtime surfaces remain deferred. Review the narrow import exceptions before expanding the scope.
- Observe a real GitHub-hosted Fast CI run to verify summary publication, runner behavior, and final required-check status. Branch-protection settings remain outside this repository change.
- Keep report-only until each component reaches a reviewed zero-finding baseline. Promote formatting or mypy to blocking in a separately reviewed change after the baseline is clean and new findings can be prevented from reappearing.
- Remove the eight unused imports incrementally and preserve the `residual_scan` re-export with an explicit, tested public export before removing its exemption.

## Task 05 recommendations

1. First observe hosted Fast CI and verify the configured `required-checks` branch-protection context; do not infer hosted or branch-protection behavior from local runs.
2. Clean the eight historical F401 imports in small changes and make the intentional re-export explicit, then delete the exact exemptions.
3. Decide whether formatting debt is addressed component-by-component or via an approved formatter baseline/ratchet before changing enforcement.
4. Expand mypy only to additional deterministic modules whose imports and diagnostics have been reviewed. Keep model-dependent code out until a concrete, lightweight typing boundary exists.
5. Scope any security/dependency scanning or Docker validation as its own task; none is introduced here.

**Readiness:** Task 04B implementation and local validations are complete for review. Formatting and typing findings remain report-only by design. Hosted CI and branch-protection behavior are still unverified. No Task 05 work was started.