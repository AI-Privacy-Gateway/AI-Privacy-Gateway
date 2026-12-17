# RT01 CI/CD Integration Boundary

**Status:** Intentional scope boundary, not a defect or blocker.  
**Date:** 2026-12-17  
**Branch:** `feat/f7-redteam-agent`

## Boundary Statement

RT01 delivers the red-team harness, corpus, scoring, local target adapter, report schema, tests,
and baseline. It deliberately does **not** modify `.github/workflows/`, cherry-pick or recreate
CI/CD work from other branches, or introduce dependencies on workflows unavailable on this branch.
The absence of the latest Fast/Integration CI infrastructure on this branch is expected and
intentional for this scope, not a red-team defect, blocker, or missing requirement.

Actual CI/CD integration, workflow edits, and required security-gate policy changes are deferred
to a separately authorized integration phase after branches merge. No workflow file was modified
in RT01; `git diff -- .github/workflows` is empty.

## What RT01 Provides for Future Integration

| Integration need | RT01 interface |
|---|---|
| Stable CLI entry point | `python -m dlp_core.eval.redteam` (campaign) and `python -m dlp_core.eval.redteam_corpus` (manifest check/temp generation). |
| Deterministic execution | `--deterministic` omits timestamps/timings/latency so repeated reports are byte-identical; corpus seeds and checksums are fixed and verified. |
| Meaningful exit codes | `0` clean complete; `1` leak gate failure; `2` usage/input error (including report write failure); `3` empty/incomplete/timeout/budget remainder; `4` target unavailable. |
| Machine-readable report | Versioned metadata-only JSON (`report_type="redteam_campaign"`, `report_version="rt01-report-1"`, `schema_version=1`) written atomically when `--report` is supplied, including failure/incomplete reports. |
| Separate failure semantics | Empty, unavailable, timed-out, erroring, or budget-truncated runs use explicit non-complete statuses/error codes and non-zero exit codes; they never serialize as a clean zero-leak report. |
| Execution/financial budgets | `--max-cases`, `--case-timeout-s`, `--max-wall-seconds`, `--max-cost-usd` (local target cost is 0); unexecuted remainder is reported per case as `not_run`. |
| Privacy controls | Reports contain synthetic IDs, labels, fixed error/detail codes, counts, timings, and effective config only; no case text, expected values, masked output, prompts, or raw exception messages. Safe local defaults prevent model downloads/external calls. |
| Independent regression suite | `packages/dlp_core/eval/test_redteam.py`, `test_redteam_corpus.py`, `test_redteam_local.py` (86 tests) run without depending on workflow files and cover false-green prevention, privacy-safe errors, zero-case handling, deterministic reruns, CLI exit codes, corpus checksums, and local `mask_text` integration. |
| Explicit dependencies | Standard Python 3.12 environment used by the repository tests (`pytest`, package dependencies already in `requirements.txt`, local `faker`; no external framework/model/network dependency). |
| Reproducible baseline | `benchmarks/redteam/run_rt01_baseline.py` + `benchmarks/redteam/results/rt01/rt01_baseline.json` with corpus checksums, commands, config, metrics, and report checksums. |

## Existing Workflow State (Untouched)

The workflow files on this branch remain exactly as found:

- `.github/workflows/testing-gate.yml` contains an existing step that invokes
  `python -m dlp_core.eval.redteam --fail-above 0.0 --report redteam-report.json` and uploads
  `redteam-report.json` with `if: always()`.
- `.github/workflows/ci.yml` is unchanged.
- Additional workflows/security gates present on other refs (for example `integration.yml` and
  `.gitleaks.toml` on `ci/cd-optimization`) are not present on this branch and were not imported,
  recreated, or made prerequisites.
- RT01 does not treat this absence or the lack of workflow edits as a failure to satisfy the
  red-team task. The harness-level contract is complete and verified locally; repository-wide
  workflow policy is intentionally outside this change.

The existing `testing-gate.yml` command path is compatible with the RT01 CLI contract from the
repository root (it uses generated in-memory corpus, safe local-only target defaults, and writes
the requested report). Whether/how to update workflow triggers, required checks, artifact policy,
thresholds, caching, or additional security gates is left to the separately authorized integration
phase.

## Suggested Integration Contract (For the Later Authorized Phase)

When the integration phase is authorized, wire CI to the existing stable interface rather than
changing harness internals:

1. Run from the repository root with safe local-only environment variables (for example Tier 2
   disabled/offline when no pinned model is intentionally provisioned) and
   `python -m dlp_core.eval.redteam --fail-above 0.0 --report redteam-report.json`.
2. Treat any non-zero exit code as a failed gate; distinguish gate failure (`1`), input error
   (`2`), incomplete/empty execution (`3`), and unavailable target (`4`) in CI logs/annotations if
   policy requires.
3. Always retain/upload the metadata-only report artifact for failures and successes, and optionally
   validate `status == "complete"`, `error_code is null`, and `report_version`/`schema_version`
   before accepting a pass.
4. Use `--deterministic` when stable report checksums are desired, and declare/verify budgets
   (`--max-cases`, `--case-timeout-s`, `--max-wall-seconds`, `--max-cost-usd`) appropriate to the
   runner.
5. Decide threshold policy and separate holdout gating in the authorized integration change; RT01
   defaults to `--fail-above 0.0` on the generated dev split and supports `--split holdout` with
   frozen checksums.

## Verification

- Workflow files untouched: `git diff -- .github/workflows` is empty; `git status` shows no
  workflow entries.
- Dedicated red-team tests: 86 passed (part of the 797 passed / 13 skipped relevant local suite).
- CLI deterministic reruns produce byte-identical reports; empty/incomplete/unavailable/input-error
  paths exit non-zero and never serialize as clean runs.
- Baseline artifact records `workflow_files_modified: false` and `tracked_working_tree_dirty: true`
  for the uncommitted RT01 work.
