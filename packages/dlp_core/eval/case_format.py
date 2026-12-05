"""Typed schema for synthetic evaluation cases (JSON Lines).

Engineer A's evaluation sets and Engineer C's policy simulation consume the same format, so it
lives in the shared core instead of either track. One case is one JSON object per line:

    {"id": "case-001", "text": "mail jane@example.com",
     "expected_spans": [{"label": "EMAIL", "start": 5, "end": 21}],
     "tags": ["email", "tier1"]}

Validation is strict: unknown fields are rejected (a typo must not silently produce a case with
no ground truth), offsets must be inside the text, and IDs are unique per file. Error messages
name the line and the field, never the case text, because eval sets can contain synthetic PII.

This module only defines and validates the format. It does not score detections; the eval
harness does that.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

_CASE_KEYS = frozenset({"id", "text", "expected_spans", "tags"})
_SPAN_KEYS = frozenset({"label", "start", "end"})
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_TAG_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


class CaseFormatError(ValueError):
    """An eval case is malformed. Messages never include case text."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True, slots=True)
class ExpectedSpan:
    """One ground-truth span. Offsets are character offsets into the case text, end-exclusive."""

    label: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if not isinstance(self.label, str):
            raise CaseFormatError("expected_spans[].label must be a string")
        label = self.label.strip().upper()
        if not _LABEL_RE.match(label):
            raise CaseFormatError(
                "expected_spans[].label must match ^[A-Z][A-Z0-9_]{0,63}$ after uppercasing"
            )
        if not _is_int(self.start) or not _is_int(self.end):
            raise CaseFormatError("expected_spans[].start and .end must be integers")
        if self.start < 0 or self.end <= self.start:
            raise CaseFormatError("expected_spans[] must satisfy 0 <= start < end")
        object.__setattr__(self, "label", label)


@dataclass(frozen=True, slots=True)
class EvalCase:
    """One synthetic case. `text` is synthetic; it must never be logged by consumers."""

    id: str
    text: str
    expected_spans: tuple[ExpectedSpan, ...] = ()
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ID_RE.match(self.id):
            raise CaseFormatError("id must match ^[A-Za-z0-9_.:-]{1,128}$")
        if not isinstance(self.text, str):
            raise CaseFormatError("text must be a string")
        spans = tuple(self.expected_spans)
        tags = tuple(self.tags)
        if any(not isinstance(span, ExpectedSpan) for span in spans):
            raise CaseFormatError("expected_spans must contain ExpectedSpan values")
        for span in spans:
            if span.end > len(self.text):
                raise CaseFormatError(
                    f"case {self.id}: expected span end {span.end} is past the text length "
                    f"{len(self.text)}"
                )
        for tag in tags:
            if not isinstance(tag, str) or not _TAG_RE.match(tag):
                raise CaseFormatError(
                    f"case {self.id}: tags must match ^[A-Za-z0-9_.:-]{{1,64}}$"
                )
        object.__setattr__(self, "expected_spans", spans)
        object.__setattr__(self, "tags", tags)


def parse_case(raw: object, *, line: int | None = None) -> EvalCase:
    """Validate one decoded JSON object. `line` is only used to make the error actionable."""
    where = f"line {line}: " if line is not None else ""
    if not isinstance(raw, Mapping):
        raise CaseFormatError(where + "case must be a JSON object")
    unknown = set(raw) - _CASE_KEYS
    if unknown:
        raise CaseFormatError(where + "unknown field(s): " + ", ".join(sorted(unknown)))
    if "id" not in raw:
        raise CaseFormatError(where + "missing field: id")
    if "text" not in raw:
        raise CaseFormatError(where + "missing field: text")

    raw_spans = raw.get("expected_spans", [])
    if not isinstance(raw_spans, list):
        raise CaseFormatError(where + "expected_spans must be a list")
    spans: list[ExpectedSpan] = []
    for index, item in enumerate(raw_spans):
        if not isinstance(item, Mapping):
            raise CaseFormatError(where + f"expected_spans[{index}] must be an object")
        unknown_span = set(item) - _SPAN_KEYS
        if unknown_span:
            raise CaseFormatError(
                where + f"expected_spans[{index}] unknown field(s): "
                + ", ".join(sorted(unknown_span))
            )
        missing = _SPAN_KEYS - set(item)
        if missing:
            raise CaseFormatError(
                where + f"expected_spans[{index}] missing field(s): " + ", ".join(sorted(missing))
            )
        try:
            spans.append(ExpectedSpan(item["label"], item["start"], item["end"]))
        except CaseFormatError as exc:
            raise CaseFormatError(where + f"expected_spans[{index}]: {exc}") from None

    raw_tags = raw.get("tags", [])
    if not isinstance(raw_tags, list):
        raise CaseFormatError(where + "tags must be a list")

    try:
        return EvalCase(raw["id"], raw["text"], tuple(spans), tuple(raw_tags))
    except CaseFormatError as exc:
        raise CaseFormatError(where + str(exc)) from None


def load_jsonl(path: str | Path) -> list[EvalCase]:
    """Load and validate a JSON Lines file. Blank lines are ignored; IDs must be unique."""
    cases: list[EvalCase] = []
    seen: set[str] = set()
    with open(path, "r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CaseFormatError(
                    f"line {line_number}: invalid JSON ({exc.msg})"
                ) from None
            case = parse_case(raw, line=line_number)
            if case.id in seen:
                raise CaseFormatError(
                    f"line {line_number}: duplicate case id {case.id!r}"
                )
            seen.add(case.id)
            cases.append(case)
    return cases


def case_to_dict(case: EvalCase) -> dict[str, Any]:
    """The canonical JSON shape (used by dump_jsonl and by generators)."""
    return {
        "id": case.id,
        "text": case.text,
        "expected_spans": [
            {"label": span.label, "start": span.start, "end": span.end}
            for span in case.expected_spans
        ],
        "tags": list(case.tags),
    }


def dump_jsonl(cases: Iterable[EvalCase], path: str | Path) -> None:
    """Write cases in the canonical shape. One object per line, UTF-8, no trailing spaces."""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(json.dumps(case_to_dict(case), ensure_ascii=False) + "\n")


__all__ = [
    "CaseFormatError",
    "EvalCase",
    "ExpectedSpan",
    "case_to_dict",
    "dump_jsonl",
    "load_jsonl",
    "parse_case",
]
