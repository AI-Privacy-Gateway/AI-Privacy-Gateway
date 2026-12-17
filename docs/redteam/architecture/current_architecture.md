# Current Architecture

**Evidence scope:** `feat/f7-redteam-agent` at `57dff605d2f070fa95494d0549fbd8a7ebcff9b9`. Branch-local F3/F8 refs were inspected read-only; the current branch was not changed.

## System Boundaries

```text
Browser / supported AI sites
  Manifest V3 extension (CDP request interception)
       | local HTTP; extension token and origin checks
       v
Local FastAPI backend (loopback)
  API routers -> app.services.masking / multimodal pipeline
       | shared interfaces
       v
packages/dlp_core
  Tier 1 + Tier 2 -> merge/policy -> offset masking -> vault -> residual scan

Masked request from extension -> supported external provider endpoint

Optional control plane: local backend <-> cloud-backend
  device/policy/audit metadata; not prompt or file contents by design

Separate /v1/chat/completions gateway: present but disabled/unimplemented (501)
Optional telemetry: local backend -> OTLP collector -> Prometheus -> Grafana
```

The diagram distinguishes the working extension interception path from the separate F6 gateway scaffold. The extension supports selected ChatGPT and Gemini routes; it is not a transparent proxy for arbitrary apps or providers.

## Local Request Path

### Text

1. The extension service worker pauses recognized provider requests and extracts the supported prompt fields.
2. The worker sends text to authenticated `POST /api/mask` on loopback.
3. `app.services.masking.mask_text` calls the shared detection pipeline, handles critical failure, masks by offsets, runs a residual scan, applies strict-coverage rules, and records metadata-only audit events.
4. The response includes masked text and safety/coverage state (`safe_to_send`, `degraded`, `coverage_complete`, `uncovered_labels`). The extension forwards only when its path considers the result safe; failures block forwarding.
5. The provider receives masked text. The provider's reply may contain surrogates. The extension content script can restore real values in rendered messages using conversation mappings from `/api/mapping` (controlled by the popup's `demaskEnabled` toggle); restored values then exist in the page DOM.

`/api/mask` itself does not call an external provider. External forwarding is performed by the browser site/extension after the local response.

### Files

`POST /api/process_file` accepts a multipart upload, bounded to 50 MiB. The multimodal pipeline identifies type from bytes, extracts format-specific text segments, masks by offsets, reconstructs, scrubs OOXML metadata where applicable, and verifies the output with residual scans. Supported verified handlers are text/CSV, PDF, DOCX, and XLSX. Unsupported or failed processing is blocked, except for the explicit uninspected-image `warn` policy described below.

The image handler and OCR protocol are present, but the engine on this checkout is `StubOcrEngine`. OCR-disabled images block under the default policy. When OCR is enabled, the stub raises unavailable and the pipeline fails closed. `DLP_IMAGE_POLICY=warn` while OCR is disabled copies an image through with `image_not_inspected`; this should be treated as an explicit policy exception, not as OCR coverage.

## Detection and Masking

- **Tier 1:** deterministic regex/recognizer and checksum-based detections; critical in the local pipeline. Current Tier 1 registry exposes 53 recognizers across 26 labels.
- **Tier 2:** semantic GLiNER2 detector; non-critical and reported as degraded when unavailable or timed out. Installed runtime packages exist, but no local model weights directory (`local-backend/models`) is present.
- **Timeout configuration drift:** the `local-backend/app/pipeline/engine.py` module docstring documents 2.0 s/3.0 s defaults for Tier 1/Tier 2, but the runtime constants default to 15.0 s/300.0 s (plus per-kilobyte budgets and max caps, all env-overridable). Experiments must record effective values rather than trust the docstring.
- **Tier 3:** optional post-merge contextual refiner, not an independent detector. It can only suppress model-only `FAKER` spans; evidence-backed or redacted spans cannot be removed by its contract. Current `Tier3Judge.available` is false and `refine` raises unavailable.
- **Merge and policy:** overlapping spans are merged and mapped to actions. Unknown labels default to REDACT in the documented policy contract.
- **Mask and residual check:** offset-based replacement avoids value-based `str.replace`; residual hard-evidence scanning is an independent final check.

The shared interface is `DetectionPipeline` with `DetectorSpec` and `RefinerSpec`. Critical detector failure blocks; non-critical detector failure degrades; refiner failure preserves pre-refiner spans.

## Vault and Session Isolation

The vault keys entries by validated `conversation_id`. Real values are encrypted at rest; a keyed HMAC supports real-to-fake lookup without storing plaintext indexes. Persistent mode is the local backend default and uses a key from environment/OS storage or a protected local key file. The extension maps provider conversations to local vault IDs. `/api/demask` and `/api/mapping` are sensitive capabilities: both require the local token, validate the ID, rate-limit by conversation, and emit metadata-only audit records. Mapping responses necessarily contain real values for the requesting extension; they are not safe to log or transmit elsewhere.

Cloud data paths are intended for policy, device health, aggregate audit metadata, and configuration. This audit did not start or access cloud services. Optional cloud synchronization is disabled/no-op without `CLOUD_URL`/`CLOUD_ENROLL_KEY` configuration.

## External-Provider and Model Boundaries

- The extension forwards the masked request to supported provider endpoints. The gateway backend has no upstream implementation in this checkout and returns 501.
- Tier 2 model configuration supports a model ID or local directory. `scripts/fetch_model.py` is the model-fetch path; it was not run. No repository-local `local-backend/models` directory exists.
- OTLP export is opt-in (`DLP_OTEL_ENABLED` off by default). If configured, telemetry leaves the process for the configured collector; attributes must remain low-cardinality metadata.

## Observed Privacy-Relevant Logging in Extension

Source inspection found browser-console logging that sits outside the backend's no-PII logging tests:

- `extension/src/background/chatgpt.js` and `extension/src/background/gemini.js` log the original prompt text and the masked text sent to the provider (and entity types) via `console.log`.
- `extension/src/content/demask.js` logs diagnostic snippets and mapping-related fake values while performing display-time demasking.

This is a local/browser-console exposure surface for original prompts and mappings. RT00 did not modify extension code; red-team runs must not capture or persist browser console output, and the logging should be reviewed separately before extension-path evidence is trusted.

## Evaluation and Red-Team Boundary

`packages/dlp_core/eval/` contains detection metrics, a deterministic Tier 1 holdout generator/runner, and the RT01 red-team harness. `holdout_v1.jsonl` (Tier 1 holdout) is intentionally untracked; `dlp_core.eval.make_holdout` reproduces the frozen corpus matching `holdout_v1.sha256` (298 cases, 325 gold spans), while the checked-in `report.json` does not match a fresh run under current code/config.

The RT01 red-team harness is a local-only, fail-honest evaluation path:

- `redteam_corpus.py` deterministically generates versioned `dev`/`holdout` synthetic banks (157 cases, 175 expected spans, 10 benign controls each) with disjoint values and a metadata-only checksum manifest; raw JSONL is never committed and writes are restricted to temporary paths.
- `redteam_scoring.py` independently scores final masked output (expected-span survival, `dlp_core.residual_scanner`, boundary safety/coverage/leak fields, benign false positives, evaluator disagreement) and fails closed on incomplete ground truth.
- `redteam_local.py` wraps the actual local `app.services.masking.mask_text` boundary in-process with safe local-only env defaults and unique per-case conversation IDs; `redteam.py` runs campaigns over any compatible callable, enforces execution/cost budgets, accounts for every case, and emits versioned metadata-only JSON reports with reproducibility fields and exit codes 0-4.
- The local RT01 baseline was Tier 1 only (Tier 2 disabled/offline), reporting all 157 cases per split passed with 0 leaks while explicitly recording degraded/coverage-incomplete status; negative controls confirm false-green passthrough outputs are detected (147/157 leaked cases, 175 surviving spans) and output-only callables are marked incomplete.

`python -m dlp_core.eval.redteam --fail-above 0.0 --report redteam-report.json` is the stable CLI entry point. Existing workflow files were not modified; CI/CD workflow enforcement and security gates are intentionally deferred to a separately authorized integration phase. There is still no red-team dashboard/alert rule, owner-linked vulnerability tracker, or backend HTTP red-team route in this checkout.

## Monitoring

The local Python metrics registry exposes Prometheus text format only when OTel is enabled and requires loopback plus install-token authentication. Only scrape accounting is currently implemented in the registry. The optional Compose stack is Collector, Prometheus, and Grafana; provisioning directories contain only `.gitkeep` — there are no dashboards or alert rules in this checkout. `docs/observability.md` defines naming/cardinality/privacy conventions, including proposed F7 metric/span names (`doppel_redteam_leaks_total`, `eval.redteam.run`) that are not yet implemented.

## Principal Source Owners

- Extension interception: `extension/src/background/` and `extension/src/content/`
- API and lifecycle: `local-backend/app/main.py`, `local-backend/app/api/`
- Shared masking: `local-backend/app/services/masking.py`
- Detector wiring: `local-backend/app/pipeline/engine.py`, `packages/dlp_core/detection.py`
- Core detectors/maskers/vault: `packages/dlp_core/`
- File processing: `local-backend/app/multimodal/`
- Evaluation and red-team harness: `packages/dlp_core/eval/`, `benchmarks/redteam/`, `docs/redteam/`
- Cloud control plane: `cloud-backend/app/`
- Telemetry/infra: `local-backend/app/observability/`, `infra/`, `docs/observability.md`
