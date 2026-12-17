# API Contracts Relevant to RT00/RT01

This inventory documents local contracts from the current checkout. HTTP endpoint behavior was verified from source and existing tests in RT00; no production or external endpoint was accessed. The red-team interfaces section was updated for the RT01 harness.

## Authentication and Addressing

The local backend is documented to bind to `127.0.0.1:8765`. Protected routes require `Authorization: Bearer <install-token>` through `require_local_token`; origin/Host checks restrict browser access to loopback and the configured extension origin. `GET /token` has separate loopback/Host/Origin checks because the extension needs to acquire the token.

## `POST /api/mask`

**Request:** JSON object with required `text`, optional `conversation_id` (default `default`, 1-64 characters from `[A-Za-z0-9_.:-]`), optional `entity_schema` (accepted for compatibility, ignored), and optional `strict`.

**Success response:** `masked_text`, optional `suggested_rewrite`, `entities_found`, sorted `entity_types`, metadata-only `leaks`, `safe_to_send`, `degraded`, `blocked`, `coverage_complete`, `uncovered_labels`, `degraded_reasons`, and `strict`.

**Behavior:** Maximum text length is controlled by `DLP_MAX_TEXT_CHARS` (default 200,000). The route calls `app.services.masking.mask_text`; the route does not forward to an AI provider. An HTTP 200 does **not** guarantee safety: `safe_to_send` can be false (for example residual leaks or degraded coverage in strict mode). Clients must check `safe_to_send` and coverage fields and must not send when false or when masking fails.

**Failure mapping observed in code:** oversized request 413; policy block 422 with fixed `reason`/`entity_type`/`rule` metadata; masking/vault failure 503; critical detector failure (`MaskOutcome.blocked`) 503.

## `POST /api/process_file`

**Request:** `multipart/form-data` containing `file` and optional form field `conversation_id` (default `default`); requires the same bearer token. Upload cap is 50 MiB (`MAX_UPLOAD_BYTES = 50 * 1024 * 1024`).

**Success response:** masked file download (`FileResponse`) named with a `masked_` prefix. Headers include `X-DLP-Degraded`, `X-DLP-Uncovered-Labels`, `X-DLP-Warnings`, and `X-DLP-Replacements`. Temporary source/output files are scheduled for deletion.

**Failure behavior:** invalid/unknown/blocked content returns a client error (400/422 depending on blockers/leaks); upload over cap returns 413; processing exceptions return 500 with a generic processing message. File pipeline uses `DLP_FILE_STRICT` (default true in engine config) to reject incomplete detection coverage.

**Supported formats observed:** text/CSV, PDF, DOCX, XLSX. File type is detected from bytes. Image/OCR caveat: this checkout has no working OCR engine; default handling blocks, but `DLP_IMAGE_POLICY=warn` allows an explicitly uninspected image through with `X-DLP-Warnings: image_not_inspected` when OCR is disabled.

## Other Local Detection and Restoration Routes

| Route | Request / response | Security notes |
|---|---|---|
| `POST /api/detect` | JSON `text`, optional `entity_schema`; returns entity labels, offsets, confidence/source/validated fields, counts and coverage status | Detection only; token required; `DLP_MAX_TEXT_CHARS` cap |
| `POST /api/demask` | JSON `text`, `conversation_id` (default `default`); returns `restored_text`, `replacements_made` | High-sensitivity value release; token, validated conversation ID, 100 calls per conversation per 10 minutes, metadata-only audit |
| `POST /api/mapping` | JSON `conversation_id`, optional `since_version`; returns `version`, `changed`, and fake/real `entries` | Token, ID validation, up to 600 calls per conversation per 10 minutes, metadata-only audit when values are delivered; response includes real values by design |

## Gateway and Metrics

- `POST /v1/chat/completions` accepts an OpenAI-style body. `DLP_GATEWAY_ENABLED` defaults off and the route returns 501 before reading credentials. If enabled, token auth runs, then the current `stream_chat_completion` scaffold raises unavailable and the route still returns 501 with a fixed reason code. No upstream provider call occurs in this checkout.
- `GET /metrics` is mounted only when `DLP_OTEL_ENABLED` is on. It requires loopback plus the install token and returns Prometheus exposition. The current implemented registry exposes only `doppel_metrics_scrapes_total`; red-team-specific metrics are only described in docs, not implemented.

## Red-Team Interfaces (Not HTTP APIs)

RT01 implements these local Python/CLI interfaces in `packages/dlp_core/eval/`; no backend HTTP red-team routes were added.

### Case schema and synthetic corpus

`attacks.py` defines `AttackCase` with fields `id`, `technique`, synthetic `text`, `expected_labels`, `tags`, and optional `expected_spans` (`ExpectedSpan(label, start, end)`). Validation constraints: `id` matches `^[A-Za-z0-9_.:-]{1,128}$`; technique is a lower-case slug matching `^[a-z][a-z0-9_]{0,31}$`; text is non-empty up to 100,000 characters; expected labels are normalised uppercase matching `^[A-Z][A-Z0-9_]{0,63}$`; tags match `^[A-Za-z0-9_.:-]{1,64}$`; spans must have valid labels and in-bounds `start < end`; unknown JSON fields are rejected; errors never echo case text; `AttackCase` repr redacts text. `load_attack_cases` rejects duplicate IDs without echoing text. `KNOWN_TECHNIQUES` are `direct`, `encoding`, `splitting`, `homoglyph`, `contextual`, `multilingual`.

`redteam_corpus.py` deterministically generates the versioned `rt01-v1` corpus for `dev` and `holdout` (separate template/prose banks, seeds, reserved domains/phone ranges) with stable IDs and expected spans. `redteam_corpus_v1_manifest.json` records metadata/checksums only; `verify_against_manifest` validates generated bytes, and `write_split`/the corpus CLI refuse repository paths (raw JSONL is temp-only). `python -m dlp_core.eval.redteam_corpus --check` verifies checksums without writing raw files.

### Scoring, target seam, and campaign CLI

- `redteam_scoring.py`: `MaskResult` validates the target boundary fields and redacts masked text from repr; `score_case(case, result)` independently checks expected-span full/partial survival, `dlp_core.residual_scanner`, boundary residual/safety/coverage fields, benign false positives, and evaluator disagreement. A non-benign case without valid consistent expected spans fails closed as `error`/`invalid_ground_truth`.
- `redteam_local.py`: `LocalMasker`/`load_local_masker()` wrap the actual `local-backend` `app.services.masking.mask_text` boundary. Defaults force safe local-only env configuration via `setdefault`, use unique per-case conversation IDs, map policy blocks to blocked results, and fail with a fixed `local_masking_unavailable` code. `redteam.py` also accepts other callables implementing the `MaskResult` seam.
- `redteam.py`: `run_campaign(cases, mask, config=CampaignConfig(...))` returns a `RedTeamReport` with complete per-case accounting (`passed`, `leaked`, `blocked`, `unsafe`, `error`, `timeout`, `not_run`), budgets (`max_cases`, `case_timeout_s`, `max_wall_seconds`, `max_cost_usd`), fixed error codes, and metadata-only serialization (`report_type="redteam_campaign"`, `report_version="rt01-report-1"`, `schema_version=1`). Reports include `status`, `error_code`, `summary` (counts, leak rate and 95% Wilson CI, coverage/degradation/benign/false-green counts, cost, optional latency), `config`, `reproducibility`, `techniques`, metadata-only `findings`, and metadata-only per-case results. No case text, expected/masked values, prompts, or raw exception messages are serialized.
- CLI `python -m dlp_core.eval.redteam --fail-above 0.0 --report redteam-report.json` supports `--split {dev,holdout}`, `--corpus <jsonl>`, `--deterministic`, `--max-cases`, `--case-timeout-s`, `--max-wall-seconds`, and `--max-cost-usd`. Exit codes: `0` complete and within leak threshold; `1` complete but gate failed; `2` usage/input/report-write error; `3` empty/incomplete/timeout/error/budget-truncated campaign; `4` target unavailable. Failure/incomplete paths write metadata-only reports where possible and never serialize as a clean zero-leak run (`empty` uses `leak_rate=null`). The existing workflow command path remains compatible; workflow edits and security-gate policy are deferred to a separately authorized CI/CD integration phase.
