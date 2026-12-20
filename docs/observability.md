# Observability naming guide

- **Status:** accepted
- **Owners:** Engineer D (observability foundation), all track owners
- **Applies to:** local backend, cloud control plane, agent gateway, dashboard, evals

This guide fixes the metric, span, log and attribute names that every feature uses. It exists so
F1–F8 can add instrumentation in parallel without inventing four vocabularies. The
`DLP_OTEL_ENABLED` flag is off by default; when it is off, no SDK is imported and no telemetry is
exported.

## The privacy rule comes first

Never put any of the following in a metric name, a metric label, a span name, a span attribute,
a log field or an error message:

- prompt text, file content, OCR text, document metadata values;
- real PII or surrogate values;
- vault values, vault keys or fake↔real mappings;
- `conversation_id` in generic application logs, metrics and spans (the dedicated
  `privacy_gateway.audit` routing/demask records may carry it for correlation — they are
  metadata-only audit records, not general logs);
- `endpoint_token`, API keys or install tokens;
- exception messages that may echo any of the above.

Log and record the exception **class** only (`TimeoutError`, `VaultCapacityError`, …). A label
such as `entity_type` is allowed because it is a fixed vocabulary (`PERSON`, `EMAIL`, …), not a
value copied from the request.

## Metric names

- Prefix every metric with `doppel_`.
- Put the unit in the name: `_seconds`, `_bytes`, `_total` (counter), `_ratio`.
- Use base units: seconds, bytes, not milliseconds or kilobytes.
- Use Prometheus conventions: counters end in `_total`; histograms expose `_bucket`, `_sum`,
  `_count`.
- Do not encode a dynamic value in the name (`doppel_latency_1234` is forbidden).

Examples:

| Metric | Type | Meaning |
| --- | --- | --- |
| `doppel_requests_total` | counter | Requests by `route`, `method`, `status` |
| `doppel_request_duration_seconds` | histogram | End-to-end request latency by `route` |
| `doppel_detection_spans_total` | counter | Spans by `tier`, `entity_type`, `action` |
| `doppel_detection_degraded_total` | counter | Degraded detections by `tier`, `reason` |
| `doppel_refiner_suppressed_total` | counter | Spans suppressed by a refiner (`refiner`) |
| `doppel_refiner_duration_seconds` | histogram | Refiner latency by `refiner`, `status` |
| `doppel_ocr_words_total` | counter | OCR words by `status` |
| `doppel_ocr_duration_seconds` | histogram | OCR latency per call by `status` (`ok`, `failed`, `timeout`) |
| `doppel_visual_duration_seconds` | histogram | F3 visual stage latency by `stage` (`faces`, `codes`, `signatures`) |
| `doppel_visual_regions_total` | counter | Faces/signatures/codes by `label`, `source` |
| `doppel_gateway_requests_total` | counter | Gateway calls by `route`, `status` |
| `doppel_audit_events_total` | counter | Audit events by `event_type` |
| `doppel_agent_tool_calls_total` | counter | Agent tool calls by `tool`, `outcome` |
| `doppel_policy_changes_total` | counter | Policy changes by `action` |

## Label cardinality

Labels are a closed vocabulary. Allowed examples: `route` (the registered path template, never
the concrete URL), `method`, `status` (HTTP status code), `tier` (`tier1`, `tier2`, `tier3`),
`entity_type`, `action`, `status` (`ok`, `failed`, `timeout`, `unavailable`, `invalid_output`),
`refiner`, `label`, `source`, `event_type`.

Forbidden as labels or attributes: `conversation_id`, `endpoint_id`, `org_id`, `user_id`,
hostnames, filenames, model prompts, raw model output, any free-form string. If you need to
correlate a request, use the trace ID, not a metric label.

`org_id` may appear on an **audit record** or a **span attribute only** when the cloud has
already authenticated the org and the value is required for tenant scoping; it must never be a
metric label. When in doubt, leave it out.

## Span names

Use `<component>.<operation>` in lower case, with a dot between the component and the operation:

| Span | Component |
| --- | --- |
| `local.detect` | local detection pipeline |
| `local.merge` | merge engine |
| `local.mask` | offset masker |
| `local.refine` | refiner stage |
| `local.tier3.judge` | Tier 3 judge |
| `local.rewrite.suggest` | rewrite generator |
| `local.rewrite.recheck` | re-mask of a suggestion |
| `local.ocr.recognize` | OCR engine |
| `local.visual.detect` | face/signature/code detector |
| `local.file.extract` | file handler extraction |
| `local.file.write` | file handler write-back |
| `local.file.verify` | post-write residual verification |
| `gateway.chat.completions` | OpenAI-compatible gateway |
| `gateway.mcp.proxy` | MCP masking proxy |
| `cloud.policy.apply` | policy apply |
| `cloud.agent.copilot` | policy copilot |
| `cloud.agent.insights` | audit insights |
| `cloud.audit.query` | read-only audit query |

Span attributes follow the same rules as metric labels. Add `dlp.tier`, `dlp.entity_count`,
`dlp.action`, `dlp.status` and `dlp.degraded` when they are low-cardinality. Never add the text
being scanned, a span's value, a filename or a conversation ID.

## Structured logs

The JSON formatter adds `timestamp`, `level`, `logger`, `message` and `trace_id`. Extra fields
must be metadata only. The canonical examples are:

```json
{"timestamp":"2026-12-05T12:00:00Z","level":"INFO","logger":"privacy_gateway.mask",
 "message":"MASK DONE","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736",
 "conversation_id_present":true,"vault_now_has":3}
```

`conversation_id_present` is a boolean, not the ID. `vault_now_has` is a count, never a value.
`trace_id` is the W3C trace context ID, not a user identifier.

## Required instrumentation by track

| Track | Metrics | Spans |
| --- | --- | --- |
| F1 Tier 3 | `doppel_refiner_*` | `local.refine`, `local.tier3.judge` |
| F2 rewrite | `doppel_rewrite_*` | `local.rewrite.suggest`, `local.rewrite.recheck` |
| F3 OCR/visual | `doppel_ocr_*`, `doppel_visual_*` | `local.ocr.recognize`, `local.visual.detect` |
| F4 copilot | `doppel_agent_tool_calls_total`, `doppel_policy_changes_total` | `cloud.agent.copilot` |
| F5 insights | `doppel_audit_events_total`, `doppel_audit_query_*` | `cloud.agent.insights`, `cloud.audit.query` |
| F6 gateway | `doppel_gateway_requests_total` | `gateway.chat.completions`, `gateway.mcp.proxy` |
| F7 red team | `doppel_redteam_leaks_total` (per technique) | `eval.redteam.run` |
| F8 foundation | `doppel_requests_total`, `doppel_request_duration_seconds` | `local.detect`, `local.mask` |

## Cardinality and cost checks

Before adding a metric, ask: how many distinct label combinations can this produce in a year?
If the answer depends on user input, it is not a label. Cap entity labels at the canonical
policy vocabulary plus `UNKNOWN`; cap routes at the registered templates; cap model names at
the pinned manifest names.

Histogram buckets are fixed in code, not per request. Use seconds and the default Prometheus
buckets unless the feature documents a reason to change them.

## Testing

The observability foundation includes a no-PII-in-logs test: representative `/api/mask`,
`/api/detect` and `/api/process_file` requests with synthetic PII are run with logging captured,
and the test asserts that none of the synthetic values appears in any record. Add a case to that
test whenever a new feature logs a new field. When `DLP_OTEL_ENABLED` is false, the test also
asserts that no OpenTelemetry module is imported by the application.
