# RT00 Repository Audit and Baseline Assessment

**Assessment date:** 2026-12-17
**Scope:** Current checkout (`feat/f7-redteam-agent`) plus read-only inspection of locally available F3/F8 refs. No branch was checked out or modified.
**Evidence labels:** **Reproduced** means run in this environment; **repository artifact** means present but not rerun; **unavailable** means the required data or service was absent. Statements about future work are recommendations, not observations.

## Executive Summary

The repository contains a substantial local privacy gateway, shared DLP core, multimodal document path, evaluation metrics, and test coverage. The assigned red-team feature is still a scaffold: cases and report types are defined, but the campaign runner deliberately raises `RedTeamUnavailable`; the CLI explicitly skips and writes no report. The RT00 checks verify that fail-honest behavior rather than claiming a clean security result.

No assigned red-team deliverable is complete and verified. Detection, masking, document processing, vault isolation, application tests, and CI checks are reusable. Tier 3, OCR execution, the OpenAI-compatible gateway, red-team execution, vulnerability tracking, and red-team dashboards/alerts are incomplete or unavailable.

The Tier 1 evaluation holdout is **not committed** but is **deterministically reproducible**: `dlp_core.eval.make_holdout` generated 298 cases / 325 gold spans whose SHA-256 matches the committed `holdout_v1.sha256`. A fresh Tier 1 run from that regenerated corpus produced metrics that differ from the checked-in `report.json` (leak recall 0.9827 vs 0.9744; 9 vs 13 fully missed spans; 0 vs 1 benign FP). The checked-in report has no run metadata/config and must be treated as stale/unverified, not as a current baseline.

The checked-in suites all passed in the available root environment (976 automated tests passed, 14 skipped, 0 failed across local/shared, cloud, and extension), and dashboard/website typecheck and builds passed. Local Python tests required explicit Tier 2 disabling and offline model flags because this branch lacks the Tier 2 test-isolation defaults from `origin/development`; real Tier 2 warmup was memory-blocked on this host, and the PostgreSQL-backed cloud test was skipped locally.

## Repository Baseline

| Item | Observed value |
|---|---|
| Branch | `feat/f7-redteam-agent` |
| Commit | `57dff605d2f070fa95494d0549fbd8a7ebcff9b9` |
| Working tree | No tracked or staged changes before/after checks; only untracked RT00 artifacts `benchmarks/` and `docs/redteam/` were present (earlier untracked RT00 drafts existed and were independently verified/reconciled) |
| Host | Linux x86_64, kernel `7.0.0-48-generic` (Ubuntu 26.04.1 LTS) |
| Python environment used | Repository root `.venv`, Python 3.12.15, pip 26.3 |
| Node environment | Node v22.22.1, npm 9.2.0 |
| CI runtime targets | Python 3.12, Node 20 in [ci.yml](../../../.github/workflows/ci.yml) |
| Per-service Python environments | `local-backend/.venv` and `cloud-backend/.venv` are absent; root `.venv` was used for equivalent pytest checks |

Selected installed Python package versions are recorded in [rt00_baseline.json](../../../benchmarks/redteam/results/baseline/rt00_baseline.json). Requirements files mostly specify lower bounds (`>=`); Node package lock files are the exact dependency lock source. These installed versions are an environment snapshot, not a declaration that all are pinned for production.

## Baseline Verification

The documented all-checks entry point is [run_all_tests.sh](../../../scripts/run_all_tests.sh). It hard-codes per-service `.venv` locations, so it could not be run verbatim. Its component checks were run directly with the available root Python environment and installed Node dependencies. Local tests used the CI `DLP_VAULT_PERSIST=false` and `DLP_FILE_STRICT=false` settings, plus `DLP_TIER2_ENABLED=false`, `DLP_WARM_TIER2=false`, `HF_HUB_OFFLINE=1`, and `TRANSFORMERS_OFFLINE=1` because this branch lacks the Tier 2 test-isolation defaults added to `local-backend/conftest.py` on `origin/development` in commit `6c043c2`. An initial run without those Tier 2/offline settings triggered a real Tier 2 warmup in a `TestClient` lifespan test and was terminated under low host memory (about 7 GiB total, under 2.1 GiB available). That was an environment blocker, not a test assertion failure; the verified results below are from the isolated, offline-constrained rerun.

| Check | Result | Duration / notes |
|---|---|---|
| Local backend plus shared `dlp_core` pytest suite | **729 passed, 13 skipped, 0 failed** | Pytest 31.19 s (34.13 s wrapper); run with `local-backend/pytest.ini`, which collects both test trees. All 13 skips are tests in `packages/dlp_core/test_bakeoff.py` skipped because frozen bake-off data (`tier2_v1.jsonl`, `holdout_v1.jsonl`, `dev_v1.jsonl`, `candidates.example.json`) are absent. |
| Cloud backend pytest suite | **152 passed, 1 skipped, 0 failed** | Pytest 18.92 s; 4 Alembic deprecation warnings; skipped `tests/test_postgres.py::test_postgres_end_to_end` because `TEST_POSTGRES_URL` was not set. No local PostgreSQL service was supplied, so PostgreSQL CI service coverage is not established here. |
| Extension `npm test` | **95 passed, 0 failed, 0 skipped** | Latest run: Node test runner reported 8.53 s (11.11 s wrapper); duration varies with host load |
| Extension `npm run lint` | Passed | `node --check` over listed extension scripts |
| Dashboard typecheck and build | Passed | `tsc --noEmit`; Vite build 11.15 s with an existing large-chunk warning: 625.79 kB uncompressed JS chunk (177.30 kB gzip) |
| Website typecheck, lint, and build | Passed | `tsc --noEmit`, ESLint, and Next.js 16.3.8 (Turbopack) production build; compile step 2.5 s |
| Combined automated tests | **976 passed, 14 skipped, 0 failed** | Sum of the three test suites above; dashboard and website checks are separate build gates |

The checked-in CI also runs cloud tests against PostgreSQL 16, uses Node 20, and has a heavier `testing-gate.yml` workflow. Those exact CI services and runtime versions were not reproduced locally. No Docker services were started. See [ci.yml](../../../.github/workflows/ci.yml) and [testing-gate.yml](../../../.github/workflows/testing-gate.yml).

Source inspection also found documentation drift: the module docstring in `local-backend/app/pipeline/engine.py` states Tier 1/Tier 2 timeout defaults of 2.0/3.0 s, while the runtime constants actually default to 15.0/300.0 s (still environment-overridable). Experiments must read effective configuration rather than trust that docstring.

## Performance and Evaluation

### Reproduced: deterministic routing benchmark

`cd local-backend && ../.venv/bin/python benchmark_routing.py` ran using its fixed synthetic corpus (seed 42 in `generate_workload`). This measures deterministic policy routing only, not detection, masking, API latency, model inference, file processing, or provider round trips.

| Entity workload | Operations | Total time | Mean latency | P95 latency | Throughput |
|---:|---:|---:|---:|---:|---:|
| 10 | 1,000 | 5.30 ms | 5.30 us/op | 7.14 us/op | 188,754 ops/s |
| 100 | 5,000 | 20.53 ms | 4.11 us/op | 7.80 us/op | 243,551 ops/s |
| 1,000 | 10,000 | 41.51 ms | 4.15 us/op | 8.16 us/op | 240,882 ops/s |
| 10,000 | 30,000 | 133.31 ms | 4.44 us/op | 8.37 us/op | 225,047 ops/s |

These are one local run; microsecond-level latency varies between runs and should not be treated as a comparative benchmark across machines or sessions.

### Reproduced with caveat: Tier 1 evaluation from regenerated holdout

`packages/dlp_core/eval/holdout_v1.jsonl` is intentionally not committed (the synthetic file contains secret-like values and the repository tracks only its generator and checksum). Running the documented default path directly against the absent file fails with `FileNotFoundError`. However, the tracked generator reproduces the frozen corpus byte-for-byte:

- Command: `.venv/bin/python -m dlp_core.eval.make_holdout /tmp/opencode/rt00_holdout`
- Output: 298 cases, 325 gold spans, 40 benign cases
- SHA-256: `ef5229983d743c231a0d1592e06556bf9ea85c45fd5fb59e622ffa4a8314f98a`, matching `packages/dlp_core/eval/holdout_v1.sha256`

Running from the repository root with `.venv/bin/python -m dlp_core.eval.run --set /tmp/opencode/rt00_holdout/holdout_v1.jsonl --tier 1 --dump /tmp/opencode/rt00_holdout/reports` exited 0 and produced:

- Character leak recall: **0.9827** (CI95 [0.979, 0.986], 286 spans, 9 fully missed, 0 partial)
- Strict/overlap/type-agnostic span PRF: **P=1.000, R=0.9685, F1=0.984** (tp/fp/fn = 277/0/9)
- Benign false positives: **0/40 cases flagged** (0 FP spans); out-of-scope gold spans skipped: 39
- Detection latency: p50=0.376 ms, p95=0.733 ms, max=1.879 ms (8.539 ms/KB; single local run, not a deterministic value)
- All misses were `IP_ADDRESS`: 9 of 13 gold IP spans fully missed (strict R=0.308, char recall=0.3118). Every other label had strict recall 1.0. Per-tag recall was 0.9089 for `log` (4/24 missed) and 0.9488 for `prose` (5/34 missed); all other tags were 1.0.

Raw generated data, misses, and per-case outputs were written only under `/tmp/opencode`; no raw evaluation artifacts were added to the repository.

### Repository artifact that does NOT match the fresh run

[report.json](../../../packages/dlp_core/eval/report.json) (last changed in commit `bc77824`, 2026-12-05) records different Tier 1 holdout results: character leak recall 0.9744 (CI95 [0.970, 0.978], 286 spans, 13 fully missed), strict PRF 0.9964/0.9545/0.9750 (tp/fp/fn = 273/1/13), benign 1/40 cases with an FP span, and latency p50=0.249 ms, p95=0.454 ms, max=1.033 ms (5.206 ms/KB). Its misses were concentrated in `PHONE_NUMBER` (recall 0.801, 6 missed), `ABA_ROUTING` (0.800, 3 missed), and `CREDIT_CARD` (0.8907, 4 missed), with `IP_ADDRESS` at recall 1.0 and the single false positive; `log` and `prose` tags were both 1.0. The fresh run shifts misses to `IP_ADDRESS` (9/13 spans, recall 0.3118) and to the `log`/`prose` tags, with zero false positives. The report has no embedded run metadata or config. Because the regenerated corpus matches the committed checksum yet current code produces different counts/distribution, the checked-in report is stale relative to current code/config or was generated under different settings; the cause was not identified in RT00. These values are historical repository data, not a fresh RT00 result.

No model-fetch step or external provider/cloud call was run; model-capable Python test runs forced Hugging Face/Transformers offline. The Tier 2 CPU benchmark was not run. There is no repository-local `local-backend/models` directory, although an existing Hugging Face cache snapshot for `Hager290/gliner2_FT` with a ~1.2 GiB `model.safetensors` exists outside the repository; real Tier 2 warmup was memory-blocked on this host. No Tier 3, OCR, red-team leak-rate, API-throughput, file-processing, or cost benchmark is available as a reproduced result.

## Architecture and Capabilities

The verified request path is summarized in [current_architecture.md](../architecture/current_architecture.md); interfaces and contracts are in [api_contracts.md](../architecture/api_contracts.md). Key observations:

- The Manifest V3 extension intercepts selected ChatGPT/Gemini request paths and sends request text or files to the local backend before forwarding masked content. This protects only the supported extension paths; it is not a universal network gateway.
- The local FastAPI backend calls the shared `dlp_core` detection/masking pipeline. Tier 1 is deterministic; Tier 2 uses GLiNER2 when its runtime/model is ready. Critical Tier 1 failure blocks; non-critical Tier 2 failure reports degraded coverage.
- `/api/mask` uses detection, merge, offset masking, residual scan, and metadata audit. `/api/process_file` extracts, masks, reconstructs, and verifies supported text/PDF/DOCX/XLSX files.
- A successful HTTP response from `/api/mask` is not by itself permission to send: callers must inspect `safe_to_send` and coverage fields.
- The vault is conversation-keyed; persisted values are sealed and reverse lookup uses an HMAC index. `/api/demask` and `/api/mapping` intentionally return real values to an authenticated local extension and have per-conversation rate limits and audit metadata.
- Tier 3 is a feature-flagged post-merge refiner scaffold with a suppression-only contract. Its judge is unavailable and cannot suppress spans.
- OCR protocol/geometry adapter and image handler exist on this checkout, but the default engine is a stub. With OCR enabled, image handling fails closed. With OCR disabled, the default image policy blocks; `DLP_IMAGE_POLICY=warn` explicitly passes an uninspected image through with `image_not_inspected` and is a security-policy relaxation.
- `/v1/chat/completions` is a separate F6 scaffold and returns 501; its implementation does not contact an upstream provider.
- The local OTel/Prometheus code is opt-in. Grafana dashboard and datasource provisioning directories contain only `.gitkeep`; there are no checked-in dashboards or alert rules.

### Privacy-relevant logging risk observed in the extension

Source inspection found browser-console logging in the extension outside the backend logging tests:

- `extension/src/background/chatgpt.js` and `extension/src/background/gemini.js` log both the original prompt text and the masked text sent to the provider (plus entity types) via `console.log`.
- `extension/src/content/demask.js` logs diagnostic samples of page/fake text and receives fake/real mapping entries for page-side demasking.

This is a local/browser-console exposure risk for original prompts and mappings. RT00 did not modify extension behavior; red-team experiments must not capture or persist browser console output, and this should be reviewed separately before relying on extension-path evidence.

## Red-Team Scaffolding

`packages/dlp_core/eval/attacks.py` defines a typed synthetic `AttackCase`, validation, tags, and six starting technique slugs (`direct`, `encoding`, `splitting`, `homoglyph`, `contextual`, `multilingual`). `packages/dlp_core/eval/redteam.py` defines metadata-only `LeakFinding`/`RedTeamReport` shapes and a `run_campaign` interface, but `run_campaign` raises `RedTeamUnavailable`. The CLI prints an explicit scaffold skip, exits zero, and creates no report. `test_redteam.py` verifies this fail-honest behavior. There is no committed attack corpus, generator, LLM integration, executable scoring loop, regression registry, or owner-specific vulnerability tracker. No tracked red-team HTTP/engine/tracker source was found in `local-backend/app/` or `cloud-backend/app/`; only ignored stale `__pycache__` artifacts for absent modules were observed.

The `testing-gate.yml` workflow sees `eval/redteam.py` in this checkout and invokes its CLI; because the scaffold exits zero, that step is currently a visible skip rather than an enforcing leak-rate gate. It writes no report artifact.

## CI, Security Gates, and Monitoring

`ci.yml` runs service tests, extension test/lint, dashboard typecheck/build, website typecheck/lint/build, and a required-check aggregator. `testing-gate.yml` conditionally runs pinned-model/eval tests and the red-team CLI on PRs into `testing`/`main` (and manual dispatch). No active workflow step was found for SAST, dependency vulnerability scanning, secret scanning, container scanning, or a red-team campaign that fails on leaks. Repository tests cover auth, isolation, file handling, vault hardening, and privacy-oriented logging, but tests are not a substitute for those additional gates.

Observability conventions and privacy constraints are specified in [observability.md](../../observability.md). The collector, Prometheus, and Grafana Compose stack is documented in [infra/README.md](../../../infra/README.md). Metrics and tracing are opt-in, but no current red-team leak metric is implemented in the local metrics registry (`docs/observability.md` only specifies planned F7 metric/span names). No Grafana dashboard or alert rule is provisioned. `CODEOWNERS` maps paths to placeholder handles (`@LEAD_HANDLE`, etc.) and branch-protection configuration was not verified.

## Branch-Local Evidence

This audit stayed on the current branch. Read-only inspection found local refs:

- `origin/development` at `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8` contains commit `6c043c2`, which adds `DLP_TIER2_ENABLED=false`/`DLP_WARM_TIER2=false` defaults to `local-backend/conftest.py`; that commit is not present on `feat/f7-redteam-agent`.
- `feat/f3-ocr-engine-selection` at `e09de0afd2aeb57bf557bbd32a0c9afb7e41075c` and `ci/f3-ocr-integration` at `02052087d969893d6adfe17190c12a234274512c`; both contain OCR engine/redaction source absent from the current checkout. The F3 feature ref includes Tesseract and RapidOCR adapters. Their code/tests were not checked out or executed as part of this current-branch baseline.
- `feat/f8-observability-layer` at `485a9f2b9401aefab732fc09252450463da809cf`; its Grafana provisioning directories are also empty.
- `ci/cd-optimization` at `1166d0d49bc6c4b6b9cc65e8b59afe79e3f67f35` contains additional CI workflows and security gates (for example `integration.yml` and `.gitleaks.toml`) that are not present on the inspected branch; these were not executed.
- No separately named Tier 3/F1 feature branch ref was found locally. Tier 3 is present as a scaffold on the current branch.
- Names of local historical fix branches (`fix/ci-gitleaks-testing`, `fix/ci-trivy-compatibility`) do not establish active scan gates in `ci.yml`/`testing-gate.yml`.

These are local Git object observations only; no branch was switched, rebased, merged, or pushed.

## Safety and Blockers

All executed evaluation/performance inputs were repository-provided synthetic test data and deterministically generated synthetic holdout data. No production service, vault, provider, external security target, external model endpoint, or cloud account was accessed. No model-fetch step was run (model-capable Python tests forced offline), no security policy was changed, and no application code or CI workflow was modified. Only RT00 documentation and baseline measurement artifacts were written (untracked).

Primary blockers for a stronger baseline are: per-service virtualenvs absent; no local PostgreSQL service for the cloud PostgreSQL test; Tier 2 execution unverified (no repository-local model directory; a cached Hugging Face snapshot exists, and real warmup was blocked by host memory); branch lacks the Tier 2 test-isolation defaults from `origin/development`; Tier 3/OCR execution unavailable on this checkout (F3 refs unexecuted); no executable red-team corpus/runner; stale/unexplained mismatch with the checked-in Tier 1 report; extension browser-console logging of prompts/mappings; and no implemented red-team dashboards, alert rules, or enforcing CI gate. See [RT00_Gap_Analysis.md](RT00_Gap_Analysis.md) and [RT00_Experimental_Readiness.md](RT00_Experimental_Readiness.md).
