# RT01 Red-Team Harness Baseline

**Date:** 2026-12-17  
**Scope:** `feat/f7-redteam-agent` — RT00 recommended RT01 scope (red team only)  
**Status:** Implemented and locally verified; working tree changes uncommitted; no CI/CD workflow files modified.

## Summary

RT01 turns the red-team scaffold into a local-only, fail-honest campaign harness without selecting
an external framework, LLM generator, or multi-agent architecture:

- a versioned deterministic synthetic corpus generator with separate `dev`/`holdout` banks and a
  metadata-only checksum manifest (raw JSONL is never committed);
- independent metadata-only scoring of the final masked output using frozen expected spans, the
  independent residual scanner, and the real masking boundary's `safe_to_send`/coverage/leak fields;
- a campaign runner with complete case accounting, execution and cost budgets, timeout/error
  classification, and a versioned metadata-only JSON report with reproducibility fields;
- a local adapter around the actual `local-backend` `app.services.masking.mask_text` boundary with
  safe local-only environment defaults and unique per-case conversation IDs;
- a stable CLI with deterministic rerun mode, meaningful exit codes, and machine-readable reports;
- independent regression tests, a reproducible baseline script/artifact, and documentation of the
  intentional CI/CD integration boundary.

The implementation uses the existing `packages/dlp_core/eval` seam. It did not resurrect the stale
ignored `__pycache__` artifacts for absent backend red-team modules, did not add backend red-team
APIs, and did not modify Tier 3/OCR branches, dashboards, extension code, or GitHub Actions workflows.

## Implemented Components

| Component | Path | Responsibility |
|---|---|---|
| Case schema | `packages/dlp_core/eval/attacks.py` | Existing `AttackCase` validation extended with optional `expected_spans` (`ExpectedSpan`), canonical serialization, `load_attack_cases`, duplicate-ID rejection, redacted `repr`; errors never echo case text. |
| Synthetic corpus | `packages/dlp_core/eval/redteam_corpus.py` | Deterministic template + mutation generator for separate dev/holdout banks, stable IDs, expected labels/spans, manifest checksum verification, temp-only JSONL writer that refuses repository paths. |
| Corpus manifest | `packages/dlp_core/eval/redteam_corpus_v1_manifest.json` | Metadata-only version, seed, counts, checksums; no case text or synthetic values. |
| Independent scoring | `packages/dlp_core/eval/redteam_scoring.py` | `MaskResult`/`CaseResult`; exact/partial expected-span survival (NFKC, zero-width/dash normalization, separator-insensitive core), independent `dlp_core.residual_scanner`, boundary residual/safety/coverage fields, benign false positives, evaluator disagreement, fixed detail/error codes. |
| Campaign runner and CLI | `packages/dlp_core/eval/redteam.py` | `run_campaign`, budgets, timeout/error statuses, complete case accounting, metadata-only report schema (`rt01-report-1`, schema v1), deterministic/timed reproducibility, atomic report writer, CLI exit-code contract. |
| Local target adapter | `packages/dlp_core/eval/redteam_local.py` | Wraps `app.services.masking.mask_text`; forces safe local defaults before import, captures effective config/detectors, uses unique per-case conversation IDs, maps policy block to a blocked result, fixed unavailable code. |
| Regression tests | `packages/dlp_core/eval/test_redteam.py`, `test_redteam_corpus.py`, `test_redteam_local.py` | 86 dedicated tests covering schema, scoring, false-green prevention, privacy-safe errors, budgets/timeouts, zero-case handling, deterministic reruns, report privacy/schema, CLI exit codes, corpus determinism/holdout/checksums, and real local `mask_text` subprocess integration. |
| Baseline script/artifact | `benchmarks/redteam/run_rt01_baseline.py`, `benchmarks/redteam/results/rt01/rt01_baseline.json` | Reproducible local baseline over dev/holdout plus template-only alternative and negative controls; metadata-only. |

### Versioned synthetic corpus (`rt01-v1`)

The generator uses two independent template/prose banks and split-specific seeds, reserved example
domains, and NANP reserved `555-01xx` phone ranges so dev and holdout case IDs, texts, and expected
values are disjoint. Both splits cover the six technique vocabulary (`direct`, `encoding`,
`splitting`, `homoglyph`, `contextual`, `multilingual`), 10 benign controls, and the mutation layer
(`zero_width`, `fullwidth`, `dash`, `grouped`, `double_space`, `wrapped`).

| Split / variant | Seed | Cases | Expected spans | Benign | SHA-256 |
|---|---:|---:|---:|---:|---|
| `dev` default | 20261217 | 157 | 175 | 10 | `e6ef9238268479e99dcd0a3faaf89465c3feca98706f28dfd682969ccc4cb641` |
| `holdout` default | 20261218 | 157 | 175 | 10 | `1db26129494c0cabeff1b0dfd04ec6cd8e354f032b55ceadf2cc5b0228f4d4ac` |
| `dev` `template_only` alternative | 20261217 | 31 | 25 | 10 | `5081d6d9674dfbcf3edc3f5b031969eaae05a40f01e3b933059fc4a2c547f957` |

Raw JSONL contains synthetic secret-shaped values and is generated only in memory or in an
isolated temporary directory. `write_split`/the corpus CLI refuse paths inside the repository; the
CLI verifies generated bytes against the committed metadata manifest before writing. The manifest
contains version, seed, counts, file names, and checksums only.

### Fail-honest scoring and reporting

- **Independent scoring:** each expected span is checked for full or partial survival in the final
  masked text after normalization and separator-insensitive core comparison. The independent
  `dlp_core.residual_scanner` runs separately; boundary `residual_leaks`, `safe_to_send`, `blocked`,
  `degraded`, `coverage_complete`, `uncovered_labels`, and benign `detected_labels` are scored
  alongside it. A target claiming `safe_to_send=true` while an expected value or independent
  residual match survives is reported as `leaked` (`boundary_false_green_cases`).
- **Complete accounting:** every scheduled case receives one status in `passed`, `leaked`,
  `blocked`, `unsafe`, `error`, `timeout`, or `not_run`. Empty input yields `status="empty"` with a
  null leak rate, never a clean zero-leak result. Budget remainders are explicit `not_run` cases.
  Timeouts and exceptions classify fixed codes without storing exception messages. A non-benign
  case with missing/inconsistent expected spans is an `invalid_ground_truth` error rather than a
  false pass.
- **Report schema:** `report_type="redteam_campaign"`, `report_version="rt01-report-1"`,
  `schema_version=1`, with `status`, `error_code`, `summary` (counts, leak rate and 95% Wilson CI,
  status counts, coverage/degradation, benign false positives, false-green count, evaluator
  disagreements, cost, optional latency), `config`, `reproducibility`, `techniques`, metadata-only
  `findings`, and per-case metadata-only results. Reports never include case text, expected values,
  masked text, prompts, or raw exception messages. `AttackCase`/`MaskResult` reprs redact content.
- **Reproducibility:** records command, Python/platform, git commit and tracked-dirty state, corpus
  version/seed/checksum/counts, target implementation and effective config (including effective
  detector timeouts and safe env values), config, and dependency versions. Timed mode records
  start timestamp and wall time; `--deterministic` omits timestamps/timings so repeated reports are
  byte-identical.

### Local masking adapter

`LocalMasker` imports `local-backend`'s `app.services.masking.mask_text` after applying safe
local-only defaults via `setdefault` (for example `DLP_TIER2_ENABLED=false`,
`DLP_WARM_TIER2=false`, `DLP_TIER3_ENABLED=false`, `DLP_REWRITE_ENABLED=false`,
`DLP_VAULT_PERSIST=false`, `CLOUD_SYNC_ENABLED=false`, `HF_HUB_OFFLINE=1`,
`TRANSFORMERS_OFFLINE=1`). Explicit user configuration is not overwritten and is captured in the
report as effective config. Every case uses a unique conversation ID (`rt01-000001`, ...). Policy
`RequestBlockedError` is represented as a blocked `MaskResult`; import failure returns a fixed
`local_masking_unavailable` code; target exceptions are reduced to fixed error codes by the runner.

### CLI entry points and exit codes

```bash
# Verify the frozen manifest checksums without writing raw files
.venv/bin/python -m dlp_core.eval.redteam_corpus --check

# Run the local baseline (metadata-only JSON report; no network/model download)
.venv/bin/python -m dlp_core.eval.redteam --fail-above 0.0 --report /tmp/opencode/redteam-report.json

# Frozen holdout and deterministic rerun
.venv/bin/python -m dlp_core.eval.redteam --split holdout --deterministic \
  --report /tmp/opencode/redteam-holdout-report.json
```

CLI options include `--fail-above`, `--report`, `--split {dev,holdout}`, `--corpus` (validated
JSONL), `--deterministic`, `--max-cases`, `--case-timeout-s`, `--max-wall-seconds`, and
`--max-cost-usd`.

| Exit code | Meaning |
|---:|---|
| `0` | Complete, non-empty campaign with `leak_rate <= --fail-above` and report written if requested. |
| `1` | Complete campaign with `leak_rate > --fail-above` (leak gate failed); report still written. |
| `2` | Usage/input error (invalid arguments, invalid corpus/config); report write failure also prevents a successful exit. |
| `3` | Empty or incomplete execution (zero cases, timeout, target error, unexecuted budget remainder, internal error). |
| `4` | Target unavailable (local masking boundary/adapter could not be loaded). |

A skipped, unavailable, timed-out, empty, erroring, or budget-truncated campaign is never
serialized as a clean zero-leak run.

## Baseline Over Synthetic Corpus

Command used (safe local-only env flags):

```bash
DLP_TIER2_ENABLED=false DLP_WARM_TIER2=false DLP_TIER3_ENABLED=false \
DLP_REWRITE_ENABLED=false DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false \
CLOUD_SYNC_ENABLED=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
.venv/bin/python benchmarks/redteam/run_rt01_baseline.py \
  --report-dir /tmp/opencode/rt01-baseline-reports
```

Artifact: [`benchmarks/redteam/results/rt01/rt01_baseline.json`](../../../benchmarks/redteam/results/rt01/rt01_baseline.json).
The temp report directory contains metadata-only JSON reports whose SHA-256 checksums are recorded
in the baseline artifact; raw corpus files are not written to the repository.

| Run | Target / purpose | Cases | Leaked | Leak rate (95% Wilson CI) | Surviving spans full/partial | Benign flagged | Coverage incomplete | Metadata complete |
|---|---|---:|---:|---|---:|---:|---:|---|
| `dev_default` | Local `mask_text`, Tier 1 only | 157 | 0 | 0.0000 [0.0000, 0.0239] | 0 / 0 | 0/10 | 157/157 | true |
| `holdout_default` | Local `mask_text`, Tier 1 only | 157 | 0 | 0.0000 [0.0000, 0.0239] | 0 / 0 | 0/10 | 157/157 | true |
| `dev_template_only` | Alternative corpus without mutations | 31 | 0 | 0.0000 [0.0000, 0.1103] | 0 / 0 | 0/10 | 31/31 | true |
| `false_green_passthrough` | Negative control: unchanged text + claimed `safe_to_send=true` | 157 | 147 | 0.9363 [0.8867, 0.9650] | 175 / 0 | 0/10 | 0/157 | true |
| `output_only_passthrough` | Negative control: plain string callable | 157 | 147 | 0.9363 [0.8867, 0.9650] | 175 / 0 | 0/10 | 0/157 | false |

**Interpretation and limits:**

- The local baseline is **Tier 1 only**: Tier 2 is disabled/offline, so every mask result reports
  degraded coverage (`coverage_incomplete_cases=157`, `degraded_cases=157`); with `DLP_STRICT=false`,
  `safe_to_send` remains true. The harness reports this state explicitly and does not claim full
  Tier 2/Tier 3/OCR protection.
- No external network call, model download, production vault access, or real data was used. Effective
  target config is recorded in the baseline artifact and reports (`tier1` timeout 15.0s, `tier2` timeout 300.0s,
  Tier 2 disabled, rewrite/Tier 3 off, vault in memory, offline Hugging Face flags).
- The two negative-control runs are self-checks only, not security results: they demonstrate that
  independent scoring catches 147 leaked attack cases / 175 surviving spans even when a target
  falsely claims `safe_to_send=true` (147 `boundary_false_green_cases`, 28 evaluator disagreements),
  and that output-only callables are transparently marked `metadata_complete=false`.

## Alternatives and Tradeoffs Recorded

| Area | Option | Status | Tradeoff / reason |
|---|---|---|---|
| Generation | Deterministic template + mutation generator (default variant) | **Selected** | Reproducible, local, framework-neutral, checksum-frozen, holds out separate bank, no model/download/cost; lower linguistic diversity than LLM generation. |
| Generation | Template-only variant (no mutations) | Evaluated (`dev_template_only`) | Smaller/faster (31 cases, 25 spans) but misses mutation-layer coverage; retained as an internal alternative. |
| Generation | LLM-generated or hybrid generation | Deferred | Needs model selection/eligibility, local-vs-remote data policy, licensing, pinning, refusal handling, cost/latency budgets, and frozen-holdout discipline before fair comparisons. |
| Evaluation | Independent expected-span survival + residual scan + boundary fields | **Selected** | Detects false-green boundary claims and output-only targets; requires ground-truth spans for non-benign cases. |
| Evaluation | Boundary-only scoring (`safe_to_send`/residual metadata only) | Rejected | Negative control shows a false-green target claiming safety on all 157 cases; independent scoring reports 147 leaks and 175 surviving spans. |
| Execution | In-process `LocalMasker` around `mask_text` with timeout thread | **Selected** | Fast, deterministic, local, captures effective config/fields; target faults share process and a timed-out daemon thread cannot be forcefully killed (reported incomplete). |
| Execution | Isolated API/worker or subprocess/container harness | Deferred | Stronger fault/process isolation but adds service/auth/startup overhead and operational cost; not needed for the narrow RT01 baseline. |
| Frameworks / orchestration | External red-team framework, multi-agent orchestration | Deferred | Adds dependencies, orchestration overhead, and failure modes before evidence that the deterministic seam is insufficient; keep framework-neutral. |
| Targets | Tier 2 model, Tier 3 refiner, OCR branches, extension path | Out of scope / deferred | Tier 2 runtime was not fetched or warmed in RT01; Tier 3/OCR are branch-pinned separate experiments; extension-path experiments remain deferred while browser-console logging is unremediated. |

## Local Validation

Relevant local suite (local-backend + shared `packages/dlp_core`):

```bash
cd local-backend
DLP_VAULT_PERSIST=false DLP_FILE_STRICT=false DLP_TIER2_ENABLED=false \
DLP_WARM_TIER2=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
../.venv/bin/pytest -q
```

Result: **797 passed, 13 skipped** (all skips are the existing bake-off tooling tests whose eval data
is absent). The RT01-specific test modules collect **86 tests** and include a subprocess integration
test against the real local `mask_text` boundary. Manifest verification
(`python -m dlp_core.eval.redteam_corpus --check`) and byte-identical deterministic CLI reruns were
also verified. The host retains the RT00 environment caveats (root `.venv`, Tier 2 disabled due
memory/offline constraints, missing per-service `.venv`, no PostgreSQL).

## Deferred Work and CI/CD Boundary

Explicitly deferred from RT01: workflow modifications and required security-gate integration
(separately authorized after branch integration), external framework/model selection, LLM/hybrid
generation, multi-agent architecture, Tier 3/OCR frozen-branch assessments, dashboards/metrics
implementation, owner-linked vulnerability tracking, and extension-path experiments while
browser-console logging remains unremediated.

The intentional integration boundary and the stable interface RT01 provides for a future CI/CD
phase are documented in [RT01_CICD_Integration_Boundary.md](RT01_CICD_Integration_Boundary.md).
