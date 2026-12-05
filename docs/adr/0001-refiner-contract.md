# 0001 — Tier 3 is a post-merge, suppression-only refiner

- **Status:** accepted
- **Date:** 2026-12-05
- **Owners:** Detection engine owners
- **Related:** `packages/dlp_core/detection.py`, `packages/dlp_core/test_refiners.py`

## Context

Tier 2 (GLiNER2) trades recall for false positives: names, organisations and locations that are
not actually sensitive. Tier 3 is a contextual judge that should remove those false positives
without becoming a second detection path. It runs after the merge because only the merged view
has the policy action, the evidence strength and the final offsets. Running it before the merge
would let a judge see raw overlapping spans and make a decision the merge then overrides.

The safety constraint is one-directional: dropping a span can leak a value, keeping a span
cannot. Any Tier 3 failure must therefore leave the pre-refiner output untouched, and Tier 3 must
never be able to add, move, widen or relabel a span.

## Decision

`DetectionPipeline` accepts `refiners=[RefinerSpec(...)]`. Refiners run in order after
`MergeEngine.merge`, each seeing the previous refiner's output. The contract is:

- A refiner receives the full text and a sequence of disjoint `MergedSpan`s.
- It returns `RefinerResult(suppressed=...)`, naming only spans from that sequence.
- The pipeline rejects the whole result as `INVALID_OUTPUT` if it names an unknown span, a
  duplicate, a span whose evidence is not `Evidence.MODEL`, or a span whose action is not
  `Action.FAKER`. `REDACT` and `BLOCK` are critical and untouchable.
- On `FAILED`, `TIMEOUT`, `UNAVAILABLE` or `INVALID_OUTPUT`, the pipeline keeps every span it had
  before that refiner. Refiner failure never sets `blocked` or `degraded`.
- `DetectionResult.refiner_reports` exposes per-refiner status, elapsed time, suppression count
  and exception class. Exception messages are never included.
- Refiners are skipped when a critical detector already blocked the request, because the request
  will not be masked.
- Tier 3 is constructed behind `DLP_TIER3_ENABLED`, default off. This ADR defines the contract
  only; no judge is implemented here.

## Consequences

- Safety: a broken or adversarial refiner can only keep more spans. It cannot widen coverage or
  turn a failed check into a sendable request.
- Operations: a hung refiner is abandoned like a hung detector; the pipeline refuses to start a
  second call to that refiner until the old one finishes, so threads cannot pile up.
- Testing: `test_refiners.py` locks suppression, ordering, timeout fallback, invalid-output
  fallback, unavailable handling and the blocked-request skip. A future judge needs its own
  accuracy tests; the contract tests do not judge quality.
- Follow-up: wire the flag in `app/pipeline/engine.py` when the Tier 3 implementation lands.

## Alternatives considered

**Pre-merge refiner.** It would see overlapping raw spans without policy actions, and the merge
could reintroduce a span it suppressed. Rejected.

**Refiner returns a new span list.** That allows widening, moving or inventing spans, so a bug or
a prompt-injected judge could silently reduce coverage. Rejected.

**Partial acceptance of invalid output.** If a result names one legal and one illegal span, the
pipeline could apply the legal one. Rejected: an untrusted result is all-or-nothing, which keeps
the fallback easy to reason about and fail-closed.
