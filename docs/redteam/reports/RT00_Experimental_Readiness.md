# RT00 Experimental Readiness

The repository has useful seams for controlled comparisons, but not a functioning red-team campaign. No framework, model, generator, evaluator, or orchestration architecture is selected here.

## Existing Interfaces and Required Experiment Work

| Comparison area | Existing seam | Required before a fair experiment |
|---|---|---|
| Synthetic data generation | `AttackCase` schema; deterministic `make_holdout.py` for the separate Tier 1 detection holdout (reproduces committed checksum) | Create a versioned synthetic red-team attack corpus and generator (hand-authored templates, programmatic mutations, and later LLM-generated candidates on the same held-out split). Store seed, prompt/template version, and generator/model metadata without storing protected data. Keep raw secret-bearing fixtures out of Git. |
| Independent security evaluation | `DetectionPipeline`, `mask_text`, residual scanner, `eval.metrics` | Build an evaluator independent of the generator and target. Score final sendable output (`safe_to_send`, masked text, residual leaks), not merely detector spans. Include exact/partial leak measures, false positives, coverage/degradation, confidence intervals, latency, and evaluator disagreement. |
| Red-team frameworks | `run_campaign(cases, mask)` signature and fixed-code `RedTeamUnavailable` | Implement adapters behind a stable boundary; compare candidates on identical synthetic cases, timeouts, reproducibility, local-only execution, content-free logging, and ease of retaining case-level metadata. |
| Harness execution methodologies | Python callable seam; FastAPI `TestClient` fixtures in backend tests | Compare in-process callable, isolated API/worker, and subprocess/container approaches for determinism, fault containment, measurement fidelity, cleanup, and operational cost. Begin with local isolated tests; no production traffic. |
| LLM selection | Tier 2 model configuration and model-manifest/fetch tooling exist for detection | No red-team generation model is configured. Define candidate eligibility, local-vs-remote data policy, licensing, model/version pinning, safety refusal behavior, cost/latency recording, and synthetic-only prompts before benchmarking. Do not assume the Tier 2 detector model is an appropriate generator or judge. |
| Agent orchestration | No red-team orchestrator interface found | Benchmark simple deterministic pipelines before multi-agent orchestration. If orchestration is evaluated, constrain tool permissions and budgets, and compare reproducibility, overhead, failure modes, and leakage risk. |
| Tier 3 assessment | Refiner protocol and suppression-only pipeline contract; current judge unavailable | Record target branch SHA/config/model; validate that failures keep original spans, cannot suppress protected evidence, and do not alter Tier 1/2 outcomes. Benchmark candidate models on frozen synthetic cases and measure latency/cost. |
| OCR assessment | `OcrEngine` protocol and geometry adapter on current branch; F3 refs contain engine/redaction source | Preserve branch separation. Compare engine/version, languages, scan quality, word-box quality, PII recall, redaction-box coverage, false redaction, fail-closed behavior, latency, memory, and offline installation. Verify no file content leaves the local test environment. |
| Regression management | Pytest suites and `CODEOWNERS` path mappings | Define owner, severity, state, affected component/version, stable synthetic case ID, regression test link, and remediation evidence. Replace placeholder handles through repository ownership process. |
| Observability and cost | OTel span seam, metrics registry, Prometheus/Grafana Compose stack, naming guide | Implement red-team metrics and report schema only after cardinality/privacy review; add dashboards and alert rules; record token/cost fields only for approved local/model experiments and never as high-cardinality labels. Validate no case text, values, mapping, or IDs appear in logs/spans/metrics. |

## Experimental Controls

- Synthetic data only. Do not copy production prompts, logs, vault values, or customer documents into fixtures.
- Local or isolated test environments only. No external provider tests, production vault reads, or unapproved active probing.
- Do not fetch models or call external APIs as part of the baseline. Any later dependency/model retrieval needs an explicit approved setup step and pinned checksums.
- Do not change security policies to make a candidate appear successful. Record the active policy/config in each run (including effective timeout/image-policy values rather than docstring claims).
- Keep generator and evaluator independent. Freeze case IDs, expected spans, thresholds, and scoring before comparing candidates.
- Do not log input text, masked text, real/surrogate values, file contents, prompts, model output, or vault mappings. Reports should contain aggregate metrics and stable synthetic IDs/fixed error codes only.
- Do not capture or persist browser console output for extension-path experiments: the current extension logs original/masked prompt text and demask diagnostics via `console.log` in `extension/src/background/chatgpt.js`, `gemini.js`, and `extension/src/content/demask.js`. This observed risk must be addressed or explicitly isolated before extension-path experiments.
- Record commit, Python/Node/dependency/model versions, host/runtime, random seed, command, wall time, test count, skipped/unavailable state, and output artifact checksum for every run.
- A skipped, unavailable, timed-out, or empty campaign must never serialize as a clean zero-leak report.

## Reproducibility Blockers

- The Tier 1 detection holdout JSONL is intentionally untracked; the tracked generator reproduces the committed SHA-256 in a temp directory (298 cases / 325 gold spans, 40 benign cases), but fresh Tier 1 metrics differ from the checked-in `report.json` (9 vs 13 fully missed spans, 0 vs 1 benign FP; misses shift from `PHONE_NUMBER`/`ABA_ROUTING`/`CREDIT_CARD`/IP false positive to `IP_ADDRESS` only). The checked-in report must not be treated as a reproducible baseline until the version/config drift is explained.
- No red-team case corpus or runnable campaign exists; `run_campaign` raises `RedTeamUnavailable`.
- Extension browser-console logging exposes prompt/mapping content outside backend logging controls; extension-path experiments are not privacy-clean as-is.
- Engine timeout defaults in code and docstring differ; experiment records must capture effective config rather than rely on docstrings.
- The root environment differs from CI's targets (Python 3.12.15 vs CI Python 3.12; Node 22.22.1 vs CI Node 20), service virtualenvs are absent, the cloud PostgreSQL service was not available locally, and this branch lacks `origin/development` commit `6c043c2` (Tier 2 test-isolation defaults in `local-backend/conftest.py`). Real Tier 2 warmup was memory-blocked on the ~7 GiB host, so local Python tests forced Tier 2 off and Hugging Face/Transformers offline.
- The Tier 2 benchmark was not run; no model fetch was attempted. There is no repository-local `local-backend/models` directory, but a cached Hugging Face snapshot for `Hager290/gliner2_FT` (~1.2 GiB `model.safetensors`) exists outside the repository. Current Tier 3/OCR scaffolds are not valid targets for efficacy comparisons.
- The F3 branch-local OCR engine code has not been checked out or run as part of this baseline; no Tier 3-specific branch was available.
- There are no red-team Grafana dashboards or alert rules, and the current metrics registry has no red-team leak counter.

## Recommended RT01 Scope

Keep RT01 deliberately narrow and still framework/model-neutral:

1. Establish a new, versioned synthetic red-team corpus and deterministic template/mutation generator; retain a separate holdout and document the missing/uncommitted prior artifacts rather than silently regenerating under the old name. Generate secret-bearing files only in isolated temp paths with checksum verification.
2. Implement the existing campaign seam as a local-only, fail-honest harness against the actual masking boundary (including `mask_text` safe-output fields and residual scan). Require complete case accounting, safe output scoring, timeout/error classification, and a nonzero CI result for leaks or unavailable execution.
3. Emit a versioned metadata-only JSON report with reproducibility fields and no raw text. Add focused unit tests for false-green prevention, privacy-safe errors, zero-case handling, and deterministic reruns.
4. Run a small baseline over the new synthetic set and compare only explicitly selected, locally available generation/evaluation methods. Record alternatives and tradeoffs; defer selecting any external framework/model or multi-agent architecture until evidence and authorization support it.
5. Do not modify the Tier 3/OCR frozen branches or add dashboards in RT01 unless explicitly included in the approved task. Treat their security/efficacy assessments as separate branch-pinned experiments. Do not include extension-path experiments in RT01 while console logging of prompts/mappings remains unremediated, unless that remediation is explicitly scoped and approved.

This recommendation is a proposed next scope, not implementation authorization. RT00 stops here pending approval.
