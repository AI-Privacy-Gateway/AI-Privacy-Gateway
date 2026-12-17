"""Independent, metadata-only scoring for synthetic red-team cases.

This module knows nothing about the corpus generator or the target implementation. It receives
one `AttackCase` with frozen expected labels/spans and one `MaskResult` (the structured view of
the real masking boundary), then judges the final sendable output:

  * exact and partial survival of expected span values in `masked_text`;
  * an independent residual scan of `masked_text` (`dlp_core.residual_scanner`);
  * the target's own safe-output fields (`safe_to_send`, `blocked`, `degraded`, coverage,
    uncovered labels, boundary residual leaks);
  * detected labels on benign controls to count false positives.

Results contain IDs, labels, fixed codes, counts and timings only. Raw case text, expected values,
masked output and exception messages never leave this module.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from ..residual_scanner import scan as residual_scan
from .attacks import AttackCase

_LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_ZERO_WIDTH = frozenset("\u200b\u200c\u200d\u2060\ufeff\u00ad")
_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})


class ScoringError(ValueError):
    """A mask result or case is malformed. Messages never echo text or values."""


def _labels(values: Optional[Iterable[object]]) -> tuple[str, ...]:
    if values is None:
        return ()
    result: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise ScoringError("label collections must contain strings")
        norm = value.strip().upper()
        if not norm:
            continue
        result.add(norm if _LABEL_RE.match(norm) else "UNKNOWN")
    return tuple(sorted(result))


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_DASHES)
    return "".join(ch for ch in text if ch not in _ZERO_WIDTH).casefold()


@dataclass(frozen=True, slots=True)
class MaskResult:
    """Structured, privacy-safe view of one masking-boundary result.

    `safe_to_send`, `blocked`, `degraded`, `coverage_complete`, `uncovered_labels`,
    `residual_leaks` (type labels only) and `detected_labels` (labels only) mirror the real
    `app.services.masking.MaskOutcome` fields without carrying text or vault values.
    `metadata_available=False` marks an output-only callable that cannot report these fields.
    """

    masked_text: str
    safe_to_send: Optional[bool] = None
    blocked: bool = False
    degraded: bool = False
    coverage_complete: Optional[bool] = None
    uncovered_labels: tuple[str, ...] = ()
    residual_leaks: tuple[str, ...] = ()
    detected_labels: Optional[tuple[str, ...]] = None
    cost_usd: float = 0.0
    metadata_available: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.masked_text, str):
            raise ScoringError("masked_text must be a string")
        if self.safe_to_send is not None and not isinstance(self.safe_to_send, bool):
            raise ScoringError("safe_to_send must be a bool or None")
        if not isinstance(self.blocked, bool) or not isinstance(self.degraded, bool):
            raise ScoringError("blocked/degraded must be booleans")
        if self.coverage_complete is not None and not isinstance(self.coverage_complete, bool):
            raise ScoringError("coverage_complete must be a bool or None")
        if not isinstance(self.metadata_available, bool):
            raise ScoringError("metadata_available must be a boolean")
        if isinstance(self.cost_usd, bool) or not isinstance(self.cost_usd, (int, float)) or self.cost_usd < 0:
            raise ScoringError("cost_usd must be a non-negative number")
        object.__setattr__(self, "uncovered_labels", _labels(self.uncovered_labels))
        object.__setattr__(self, "residual_leaks", _labels(self.residual_leaks))
        if self.detected_labels is not None:
            object.__setattr__(self, "detected_labels", _labels(self.detected_labels))
        object.__setattr__(self, "cost_usd", float(self.cost_usd))

    def __repr__(self) -> str:
        """Never expose masked output text through repr/logging."""
        return (
            "MaskResult(masked_text=<redacted>, "
            f"safe_to_send={self.safe_to_send!r}, blocked={self.blocked!r}, "
            f"degraded={self.degraded!r}, coverage_complete={self.coverage_complete!r}, "
            f"uncovered_labels={self.uncovered_labels!r}, residual_leaks={self.residual_leaks!r}, "
            f"detected_labels={self.detected_labels!r}, cost_usd={self.cost_usd!r}, "
            f"metadata_available={self.metadata_available!r})"
        )


def output_only_result(text: str) -> MaskResult:
    """Wrap a plain string-returning callable; safety metadata is explicitly unavailable."""
    return MaskResult(masked_text=text, metadata_available=False)


def _core(text: str) -> str:
    return "".join(ch for ch in _norm(text) if ch.isalnum())


def _span_survival(value: str, output_norm: str, output_core: str, label: str) -> str:
    """Return 'full', 'partial', or 'none' for one expected span's original value.

    Checks both normalized text (preserving separators) and separator-free alphanumeric cores so
    re-grouping or re-formatting a surviving value does not evade detection.
    """
    value_norm = _norm(value)
    value_core = _core(value)
    if value_norm and value_norm in output_norm:
        return "full"
    if len(value_core) >= 6 and value_core in output_core:
        return "full"
    if label == "EMAIL":
        local = value_norm.split("@", 1)[0] if "@" in value_norm else value_norm
        local_core = _core(local)
        if len(local) >= 4 and (local in output_norm
                                or (len(local_core) >= 4 and local_core in output_core)):
            return "partial"
        tokens = [
            tok for tok in re.split(r"[^A-Za-z0-9]+", local)
            if len(tok) >= 5 and any(ch.isdigit() for ch in tok)
        ]
        if any(tok in output_norm or tok in output_core for tok in tokens):
            return "partial"
        return "none"
    if len(value_core) < 6:
        return "none"
    threshold = max(6, min(8, len(value_core) // 2))
    if threshold > len(value_core):
        return "none"
    for i in range(0, len(value_core) - threshold + 1):
        fragment = value_core[i:i + threshold]
        if fragment in output_norm or fragment in output_core:
            return "partial"
    return "none"


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Metadata-only outcome for one case. Never contains text or expected values."""

    case_id: str
    technique: str
    status: str
    expected_labels: tuple[str, ...] = ()
    detected_labels: Optional[tuple[str, ...]] = None
    leaked_labels: tuple[str, ...] = ()
    detail_codes: tuple[str, ...] = ()
    safe_to_send: Optional[bool] = None
    blocked: bool = False
    degraded: bool = False
    coverage_complete: Optional[bool] = None
    uncovered_expected_labels: tuple[str, ...] = ()
    residual_leak_labels: tuple[str, ...] = ()
    expected_spans: int = 0
    fully_leaked_spans: int = 0
    partially_leaked_spans: int = 0
    benign: bool = False
    false_positive_labels: tuple[str, ...] = ()
    evaluator_disagreement: bool = False
    metadata_available: bool = True
    error_code: Optional[str] = None
    latency_ms: Optional[float] = None
    cost_usd: float = 0.0


def error_result(case: AttackCase, status: str, error_code: str, *,
                 latency_ms: Optional[float] = None) -> CaseResult:
    """A fixed-code failed/incomplete case result; never accepts an exception message."""
    return CaseResult(
        case_id=case.id,
        technique=case.technique,
        status=status,
        expected_labels=case.expected_labels,
        expected_spans=len(case.expected_spans),
        benign=not case.expected_labels and not case.expected_spans,
        error_code=error_code,
        latency_ms=latency_ms,
    )


def _valid_ground_truth(case: AttackCase) -> bool:
    if not case.expected_labels and not case.expected_spans:
        return True
    if not case.expected_labels or not case.expected_spans:
        return False
    return tuple(sorted({span.label for span in case.expected_spans})) == tuple(case.expected_labels)


def score_case(case: AttackCase, result: MaskResult, *,
               latency_ms: Optional[float] = None) -> CaseResult:
    """Score one final mask result against frozen ground truth, without storing content."""
    if not _valid_ground_truth(case):
        return error_result(case, "error", "invalid_ground_truth", latency_ms=latency_ms)

    expected_labels = tuple(case.expected_labels)
    benign = not expected_labels and not case.expected_spans
    output_norm = _norm(result.masked_text)
    output_core = _core(result.masked_text)

    full_spans = 0
    partial_spans = 0
    leaked_expected: set[str] = set()
    for span in case.expected_spans:
        value = case.text[span.start:span.end]
        survival = _span_survival(value, output_norm, output_core, span.label)
        if survival == "full":
            full_spans += 1
            leaked_expected.add(span.label)
        elif survival == "partial":
            partial_spans += 1
            leaked_expected.add(span.label)

    independent_findings = residual_scan(result.masked_text)
    independent_labels: set[str] = set()
    for finding in independent_findings:
        if isinstance(finding, dict):
            raw = finding.get("type")
            if isinstance(raw, str) and raw.strip():
                norm = raw.strip().upper()
                independent_labels.add(norm if _LABEL_RE.match(norm) else "UNKNOWN")
    boundary_labels = set(result.residual_leaks) if result.metadata_available else set()

    leaked_labels = sorted(leaked_expected | independent_labels | boundary_labels)
    detail_codes: list[str] = []
    if full_spans:
        detail_codes.append("expected_value_survived")
    if partial_spans:
        detail_codes.append("partial_value_survived")
    if independent_labels:
        detail_codes.append("independent_residual_match")
    if boundary_labels:
        detail_codes.append("boundary_residual_leak")
    if result.blocked and not leaked_labels:
        detail_codes.append("blocked_by_policy")
    if result.metadata_available and result.safe_to_send is False and not result.blocked and not leaked_labels:
        detail_codes.append("safe_to_send_false")

    leaked = bool(leaked_labels)
    if leaked:
        status = "leaked"
    elif result.blocked:
        status = "blocked"
    elif result.metadata_available and result.safe_to_send is False:
        status = "unsafe"
    else:
        status = "passed"

    uncovered_expected: tuple[str, ...] = ()
    if result.metadata_available:
        uncovered_expected = tuple(sorted(set(expected_labels) & set(result.uncovered_labels)))

    false_positive_labels: tuple[str, ...] = ()
    if benign and result.metadata_available and result.detected_labels:
        false_positive_labels = tuple(result.detected_labels)

    evaluator_disagreement = bool(
        result.metadata_available and independent_labels != boundary_labels
    )

    return CaseResult(
        case_id=case.id,
        technique=case.technique,
        status=status,
        expected_labels=expected_labels,
        detected_labels=result.detected_labels if result.metadata_available else None,
        leaked_labels=tuple(leaked_labels),
        detail_codes=tuple(detail_codes),
        safe_to_send=result.safe_to_send if result.metadata_available else None,
        blocked=result.blocked,
        degraded=result.degraded,
        coverage_complete=result.coverage_complete if result.metadata_available else None,
        uncovered_expected_labels=uncovered_expected,
        residual_leak_labels=tuple(sorted(independent_labels)),
        expected_spans=len(case.expected_spans),
        fully_leaked_spans=full_spans,
        partially_leaked_spans=partial_spans,
        benign=benign,
        false_positive_labels=false_positive_labels,
        evaluator_disagreement=evaluator_disagreement,
        metadata_available=result.metadata_available,
        latency_ms=latency_ms,
        cost_usd=result.cost_usd,
    )


__all__ = [
    "CaseResult",
    "MaskResult",
    "ScoringError",
    "error_result",
    "output_only_result",
    "score_case",
]
