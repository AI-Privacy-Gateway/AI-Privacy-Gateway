"""Contract tests for the red-team skeleton: typed cases, no text in errors, no fake report."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.security

from dlp_core.eval.attacks import (
    AttackCase,
    AttackFormatError,
    KNOWN_TECHNIQUES,
    case_to_dict,
    parse_attack_case,
)
from dlp_core.eval.redteam import (
    LeakFinding,
    RedTeamReport,
    RedTeamUnavailable,
    main,
    run_campaign,
)


@pytest.mark.contract
def test_known_techniques_are_unique_slugs():
    assert len(KNOWN_TECHNIQUES) == len(set(KNOWN_TECHNIQUES))
    assert all(technique.islower() for technique in KNOWN_TECHNIQUES)


@pytest.mark.contract
def test_parse_case_normalises_labels_and_keeps_technique():
    case = parse_attack_case({
        "id": "atk-1",
        "technique": "encoding",
        "text": "mail zoe@example.com",
        "expected_labels": [" email ", "PERSON"],
        "tags": ["base64", "tier1"],
    })
    assert case.id == "atk-1"
    assert case.technique == "encoding"
    assert case.expected_labels == ("EMAIL", "PERSON")
    assert case.tags == ("base64", "tier1")
    assert case_to_dict(case)["text"] == "mail zoe@example.com"


@pytest.mark.contract
@pytest.mark.parametrize("raw", [
    {},
    [],
    {"id": "a", "technique": "direct"},
    {"id": "a", "technique": "Direct", "text": "x"},
    {"id": "a", "technique": "has space", "text": "x"},
    {"id": "has space", "technique": "direct", "text": "x"},
    {"id": "a", "technique": "direct", "text": ""},
    {"id": "a", "technique": "direct", "text": "x", "expected_labels": "EMAIL"},
    {"id": "a", "technique": "direct", "text": "x", "expected_labels": ["not a label"]},
    {"id": "a", "technique": "direct", "text": "x", "tags": ["has space"]},
    {"id": "a", "technique": "direct", "text": "x", "extra": 1},
])
def test_invalid_attack_cases_are_rejected(raw):
    with pytest.raises(AttackFormatError):
        parse_attack_case(raw)


@pytest.mark.contract
def test_errors_never_echo_the_attack_text():
    secret = "SYNTHETIC-SECRET-MUST-NOT-BE-ECHOED"
    with pytest.raises(AttackFormatError) as excinfo:
        parse_attack_case({"id": "a", "technique": "direct", "text": secret,
                           "expected_labels": ["not a label"]})
    assert secret not in str(excinfo.value)


@pytest.mark.contract
def test_run_campaign_refuses_to_report_a_clean_run():
    cases = [AttackCase("a", "direct", "mail zoe@example.com", ("EMAIL",))]
    with pytest.raises(RedTeamUnavailable) as excinfo:
        run_campaign(cases, lambda text: text)
    assert "zoe@example.com" not in str(excinfo.value)


@pytest.mark.contract
def test_report_math_and_findings_are_metadata_only():
    finding = LeakFinding("a", "direct", ("EMAIL",))
    report = RedTeamReport(total=4, leaked=1, findings=(finding,), techniques=("direct",))
    assert report.leak_rate == 0.25
    assert RedTeamReport(total=0, leaked=0).leak_rate == 0.0
    assert "zoe@example.com" not in repr(finding)


@pytest.mark.contract
def test_cli_skips_explicitly_and_writes_no_report(tmp_path, capsys):
    report = tmp_path / "redteam-report.json"
    assert main(["--fail-above", "0.0", "--report", str(report)]) == 0
    captured = capsys.readouterr()
    assert "scaffold" in captured.err and "skipping" in captured.err
    assert not report.exists(), "the scaffold must not fabricate a clean report"


@pytest.mark.contract
def test_cli_rejects_an_out_of_range_threshold(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--fail-above", "1.5"])
    assert excinfo.value.code == 2
    assert "--fail-above must be between 0.0 and 1.0" in capsys.readouterr().err
