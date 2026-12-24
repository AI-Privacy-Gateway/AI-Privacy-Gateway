"""Contract tests for the synthetic eval-case format shared by Engineers A and C."""
from __future__ import annotations

import json

import pytest

from dlp_core.eval.case_format import (
    CaseFormatError,
    EvalCase,
    ExpectedSpan,
    case_to_dict,
    dump_jsonl,
    load_jsonl,
    parse_case,
)

TEXT = "mail jane@example.com from Paris"
SPAN = {"label": "email", "start": 5, "end": 21}


@pytest.mark.contract
def test_parse_case_normalises_label_and_keeps_offsets():
    case = parse_case({"id": "case-1", "text": TEXT, "expected_spans": [SPAN],
                       "tags": ["tier1", "email"]})
    assert case.id == "case-1"
    assert case.expected_spans == (ExpectedSpan("EMAIL", 5, 21),)
    assert case.tags == ("tier1", "email")


@pytest.mark.contract
def test_blank_lines_are_ignored_and_round_trip(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text(
        "\n" + json.dumps({"id": "a", "text": TEXT, "expected_spans": [SPAN]}) + "\n\n"
        + json.dumps({"id": "b", "text": "no pii", "tags": ["benign"]}) + "\n",
        encoding="utf-8",
    )
    cases = load_jsonl(path)
    assert [case.id for case in cases] == ["a", "b"]

    out = tmp_path / "out.jsonl"
    dump_jsonl(cases, out)
    assert load_jsonl(out) == cases
    assert case_to_dict(cases[0])["expected_spans"] == [
        {"label": "EMAIL", "start": 5, "end": 21}
    ]


@pytest.mark.contract
def test_duplicate_ids_are_rejected(tmp_path):
    path = tmp_path / "dup.jsonl"
    path.write_text(
        json.dumps({"id": "same", "text": "a"}) + "\n"
        + json.dumps({"id": "same", "text": "b"}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(CaseFormatError, match="duplicate case id"):
        load_jsonl(path)


@pytest.mark.contract
def test_invalid_json_names_the_line_but_never_the_text(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text('{"id": "a", "text": "SECRET-PII"', encoding="utf-8")
    with pytest.raises(CaseFormatError) as excinfo:
        load_jsonl(path)
    assert "line 1" in str(excinfo.value)
    assert "SECRET-PII" not in str(excinfo.value)


@pytest.mark.contract
def test_span_past_the_text_is_rejected_without_echoing_text():
    with pytest.raises(CaseFormatError) as excinfo:
        parse_case({"id": "a", "text": "SECRET-PII",
                    "expected_spans": [{"label": "EMAIL", "start": 0, "end": 99}]})
    assert "past the text length" in str(excinfo.value)
    assert "SECRET-PII" not in str(excinfo.value)


@pytest.mark.contract
@pytest.mark.parametrize("span", [
    {"label": "EMAIL", "start": -1, "end": 2},
    {"label": "EMAIL", "start": 2, "end": 2},
    {"label": "EMAIL", "start": 3, "end": 2},
    {"label": "EMAIL", "start": True, "end": 2},
    {"label": "EMAIL", "start": 0, "end": 2.5},
    {"label": "", "start": 0, "end": 2},
    {"label": "not a label", "start": 0, "end": 2},
    {"label": "EMAIL", "start": 0},
    {"label": "EMAIL", "start": 0, "end": 2, "extra": 1},
])
def test_invalid_spans_are_rejected(span):
    with pytest.raises(CaseFormatError):
        parse_case({"id": "a", "text": "abcdef", "expected_spans": [span]})


@pytest.mark.contract
@pytest.mark.parametrize("raw", [
    [],
    {"id": "a"},
    {"text": "abc"},
    {"id": "a", "text": "abc", "extra": 1},
    {"id": "has space", "text": "abc"},
    {"id": "a", "text": "abc", "tags": "not-a-list"},
    {"id": "a", "text": "abc", "tags": ["has space"]},
    {"id": "a", "text": "abc", "expected_spans": {}},
])
def test_invalid_cases_are_rejected(raw):
    with pytest.raises(CaseFormatError):
        parse_case(raw)


@pytest.mark.contract
def test_empty_case_is_valid():
    case = EvalCase("empty", "")
    assert case.expected_spans == () and case.tags == ()
