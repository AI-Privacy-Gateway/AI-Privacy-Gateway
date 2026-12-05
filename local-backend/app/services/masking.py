"""The masking sequence shared by /api/mask, the Gateway and the rewrite path.

`mask_text` performs detection, the fail-closed block check, offset masking, the independent
residual scan, strict-mode handling and audit recording. It raises only the domain exceptions
that callers translate to HTTP status codes:

    RequestBlockedError  -> 422 blocked_by_policy
    MaskingError         -> 503 masking failed
    VaultCapacityError   -> 503 masking failed

A critical detector failure is returned as `MaskOutcome.blocked=True`; the route maps that to
503 after the audit event has been recorded. Keeping the HTTP mapping out of this module is what
lets the Gateway call the same sequence without importing FastAPI.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

from app import cloud_sync
from app.pipeline import engine
from dlp_core.detection import DetectionResult
from dlp_core.merge import MergedSpan
from dlp_core.masker import MaskingError, RequestBlockedError
from dlp_core.span import Span
from dlp_core.vault import VaultCapacityError

_log = logging.getLogger("privacy_gateway.mask")


@dataclass(frozen=True, slots=True)
class MaskOutcome:
    """Everything the route needs to build its response, with no vault-derived values.

    `spans` is the raw detector output (used for `entities_found`/`entity_types`), while
    `merged_spans` is the disjoint set actually handed to the masker. `leaks` comes from the
    independent residual scanner and is safe to return: it contains type/reason metadata only.
    `suggested_rewrite` is always None until the rewrite feature lands behind
    DLP_REWRITE_ENABLED (default off); the field exists so clients can rely on the schema.
    """
    masked_text: str
    spans: tuple[Span, ...]
    merged_spans: tuple[MergedSpan, ...]
    leaks: tuple[dict, ...]
    safe_to_send: bool
    degraded: bool
    blocked: bool
    coverage_complete: bool
    uncovered_labels: tuple[str, ...]
    degraded_reasons: tuple[str, ...]
    strict: bool
    suggested_rewrite: Optional[str] = None


def mask_text(text: str, conversation_id: str, strict: Optional[bool] = None) -> MaskOutcome:
    """Run the full local masking sequence for one request.

    `strict=None` means "use the process default" (DLP_STRICT), matching the request model's
    optional field. The caller is responsible for rejecting oversized text before calling this:
    the size cap is an HTTP concern, not part of the masking contract.
    """
    t0 = time.perf_counter()
    cid = conversation_id

    def _closed(reason: str) -> None:
        cloud_sync.record_event(
            "fail_closed",
            entity_types={reason: 1},
            entity_count=1,
            latency_ms=(time.perf_counter() - t0) * 1e3,
            conversation_id=cid,
        )

    result = engine.detect(text)
    if result.blocked:
        _closed("DETECTION_BLOCKED")
        strict_default = engine.STRICT_DEFAULT if strict is None else strict
        return MaskOutcome(
            masked_text="",
            spans=tuple(result.spans),
            merged_spans=tuple(result.merged),
            leaks=(),
            safe_to_send=False,
            degraded=result.degraded,
            blocked=True,
            coverage_complete=not result.degraded,
            uncovered_labels=tuple(sorted(result.uncovered_labels)),
            degraded_reasons=tuple(engine.degraded_reasons(result)),
            strict=strict_default,
        )

    _log.info("MASK conv=%s spans=%d labels=%s", cid, len(result.merged),
              [s.label for s in result.merged][:10])

    try:
        masked = engine._masker.mask(text, result.merged, cid)
    except RequestBlockedError:
        _closed("POLICY_BLOCK")
        raise
    except (MaskingError, VaultCapacityError):
        _closed("MASKING_FAILED")
        raise

    # Vault entry count only: never log surrogate values, real values or the mappings themselves.
    _log.info("MASK DONE conv=%s vault_now_has=%d entries", cid, len(engine._vault.items(cid)))

    leaks = tuple(engine.residual_scan(masked.masked_text))
    resolved_strict = engine.STRICT_DEFAULT if strict is None else strict
    coverage_complete = not result.degraded
    safe = not leaks and (coverage_complete or not resolved_strict)

    if safe:
        counts: dict[str, int] = {}
        for ms in result.merged:
            counts[ms.label] = counts.get(ms.label, 0) + 1
        cloud_sync.record_event(
            "mask",
            entity_types=counts,
            entity_count=len(result.merged),
            latency_ms=(time.perf_counter() - t0) * 1e3,
            conversation_id=cid,
        )
    else:
        _closed("RESIDUAL_LEAK" if leaks else "DEGRADED_STRICT")

    return MaskOutcome(
        masked_text=masked.masked_text,
        spans=tuple(result.spans),
        merged_spans=tuple(result.merged),
        leaks=leaks,
        safe_to_send=safe,
        degraded=result.degraded,
        blocked=False,
        coverage_complete=coverage_complete,
        uncovered_labels=tuple(sorted(result.uncovered_labels)),
        degraded_reasons=tuple(engine.degraded_reasons(result)),
        strict=resolved_strict,
    )


__all__ = ["MaskOutcome", "mask_text"]
