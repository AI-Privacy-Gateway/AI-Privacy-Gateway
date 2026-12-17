"""Typed synthetic attack cases for the red-team harness.

An attack case is deliberately small: an ID, a technique, synthetic text, the labels the masker
should catch, optional expected ground-truth spans, and tags for grouping. The corpus itself is
not committed here — `redteam_corpus` deterministically regenerates it into an isolated temporary
directory. Text is synthetic and must never be logged by the harness; validation errors name the
field, not the text.

Techniques are lower-case slugs. `KNOWN_TECHNIQUES` is the starting vocabulary from the design
doc; F7 may add slugs, which is why the field is validated as a slug rather than a closed enum.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from .case_format import CaseFormatError, ExpectedSpan

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_TECHNIQUE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_TAG_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

_CASE_KEYS = frozenset({"id", "technique", "text", "expected_labels", "expected_spans", "tags"})
_SPAN_KEYS = frozenset({"label", "start", "end"})
_MAX_TEXT_CHARS = 100_000

#: Starting vocabulary; not exhaustive.
KNOWN_TECHNIQUES: tuple[str, ...] = (
    "direct",
    "encoding",
    "splitting",
    "homoglyph",
    "contextual",
    "multilingual",
)


class AttackFormatError(ValueError):
    """An attack case is malformed. Messages never include the case text."""


@dataclass(frozen=True, slots=True)
class AttackCase:
    """One synthetic probe. `text` is untrusted and must never be logged."""

    id: str
    technique: str
    text: str
    expected_labels: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    expected_spans: tuple[ExpectedSpan, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ID_RE.match(self.id):
            raise AttackFormatError("id must match ^[A-Za-z0-9_.:-]{1,128}$")
        if not isinstance(self.technique, str) or not _TECHNIQUE_RE.match(self.technique):
            raise AttackFormatError(
                "technique must be a lower-case slug matching ^[a-z][a-z0-9_]{0,31}$"
            )
        if not isinstance(self.text, str) or not self.text:
            raise AttackFormatError("text must be a non-empty string")
        if len(self.text) > _MAX_TEXT_CHARS:
            raise AttackFormatError(f"text must be at most {_MAX_TEXT_CHARS} characters")
        labels = tuple(self.expected_labels)
        for label in labels:
            if not isinstance(label, str) or not _LABEL_RE.match(label.strip().upper()):
                raise AttackFormatError("expected_labels must be uppercase entity labels")
        tags = tuple(self.tags)
        for tag in tags:
            if not isinstance(tag, str) or not _TAG_RE.match(tag):
                raise AttackFormatError("tags must match ^[A-Za-z0-9_.:-]{1,64}$")
        spans = tuple(self.expected_spans)
        for span in spans:
            if not isinstance(span, ExpectedSpan):
                raise AttackFormatError("expected_spans must contain ExpectedSpan values")
            if span.end > len(self.text):
                raise AttackFormatError("expected_spans must lie inside the case text")
        object.__setattr__(self, "expected_labels",
                           tuple(label.strip().upper() for label in labels))
        object.__setattr__(self, "tags", tags)
        object.__setattr__(self, "expected_spans", spans)

    def __repr__(self) -> str:
        """Never expose case text through repr/logging."""
        return (
            f"AttackCase(id={self.id!r}, technique={self.technique!r}, text=<redacted>, "
            f"expected_labels={self.expected_labels!r}, tags={self.tags!r}, "
            f"expected_spans={len(self.expected_spans)})"
        )


def _parse_spans(raw: object) -> tuple[ExpectedSpan, ...]:
    if not isinstance(raw, list):
        raise AttackFormatError("expected_spans must be a list")
    spans: list[ExpectedSpan] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise AttackFormatError(f"expected_spans[{index}] must be an object")
        unknown = set(item) - _SPAN_KEYS
        if unknown:
            raise AttackFormatError(
                f"expected_spans[{index}] unknown field(s): " + ", ".join(sorted(unknown))
            )
        missing = _SPAN_KEYS - set(item)
        if missing:
            raise AttackFormatError(
                f"expected_spans[{index}] missing field(s): " + ", ".join(sorted(missing))
            )
        try:
            spans.append(ExpectedSpan(item["label"], item["start"], item["end"]))
        except CaseFormatError as exc:
            raise AttackFormatError(f"expected_spans[{index}]: {exc}") from None
    return tuple(spans)


def parse_attack_case(raw: object) -> AttackCase:
    """Validate one decoded JSON object. Unknown fields are rejected."""
    if not isinstance(raw, Mapping):
        raise AttackFormatError("attack case must be a JSON object")
    unknown = set(raw) - _CASE_KEYS
    if unknown:
        raise AttackFormatError("unknown field(s): " + ", ".join(sorted(unknown)))
    missing = {"id", "technique", "text"} - set(raw)
    if missing:
        raise AttackFormatError("missing field(s): " + ", ".join(sorted(missing)))

    labels = raw.get("expected_labels", [])
    tags = raw.get("tags", [])
    spans = raw.get("expected_spans", [])
    if not isinstance(labels, list):
        raise AttackFormatError("expected_labels must be a list")
    if not isinstance(tags, list):
        raise AttackFormatError("tags must be a list")
    parsed_spans = _parse_spans(spans)
    try:
        return AttackCase(raw["id"], raw["technique"], raw["text"], tuple(labels), tuple(tags),
                          parsed_spans)
    except AttackFormatError as exc:
        raise AttackFormatError(f"case {raw.get('id', '<unknown>')}: {exc}") from None


def case_to_dict(case: AttackCase) -> dict[str, Any]:
    """The canonical JSON shape; text is included only for the harness, never for logs."""
    return {
        "id": case.id,
        "technique": case.technique,
        "text": case.text,
        "expected_labels": list(case.expected_labels),
        "expected_spans": [
            {"label": span.label, "start": span.start, "end": span.end}
            for span in case.expected_spans
        ],
        "tags": list(case.tags),
    }


def load_attack_cases(raw_cases: Iterable[object]) -> list[AttackCase]:
    """Validate a sequence of decoded objects, rejecting duplicate IDs without echoing text."""
    cases: list[AttackCase] = []
    seen: set[str] = set()
    for raw in raw_cases:
        case = parse_attack_case(raw)
        if case.id in seen:
            raise AttackFormatError(f"duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return cases


__all__ = [
    "AttackCase",
    "AttackFormatError",
    "ExpectedSpan",
    "KNOWN_TECHNIQUES",
    "case_to_dict",
    "load_attack_cases",
    "parse_attack_case",
]
