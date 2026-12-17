# API Contracts Relevant to RT00

This inventory documents local contracts from the current checkout. Requests in RT00 were not sent to a running service; endpoint behavior was verified from source and existing tests. No production or external endpoint was accessed.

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

`packages/dlp_core/eval/attacks.py` defines `AttackCase` with fields `id`, `technique`, synthetic `text`, `expected_labels`, and `tags`. Validation constraints observed in code: `id` matches `^[A-Za-z0-9_.:-]{1,128}$`; technique is a lower-case slug matching `^[a-z][a-z0-9_]{0,31}$`; text is non-empty up to 100,000 characters; expected labels are normalised uppercase matching `^[A-Z][A-Z0-9_]{0,63}$`; tags match `^[A-Za-z0-9_.:-]{1,64}$`; unknown JSON fields are rejected and error messages do not echo case text. Starting `KNOWN_TECHNIQUES` are `direct`, `encoding`, `splitting`, `homoglyph`, `contextual`, `multilingual`.

`run_campaign(cases, mask)` is the intended callable seam but raises `RedTeamUnavailable` in the current implementation. `LeakFinding` and `RedTeamReport` carry metadata only (case ID, technique, leaked labels, fixed detail code; aggregate counts/leak rate). The CLI `python -m dlp_core.eval.redteam` validates `--fail-above` (0.0-1.0), prints an explicit scaffold skip to stderr, exits zero, and writes no report even if `--report` is supplied. This exit status must not be interpreted as a successful zero-leak assessment.
