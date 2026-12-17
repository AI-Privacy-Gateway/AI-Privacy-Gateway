"""Contract tests for the RT01 red-team harness: typed cases, fail-honest scoring, runnable CLI."""
from __future__ import annotations

import json
import math
import time
import types

import pytest

import dlp_core.eval.redteam as redteam_module
import dlp_core.eval.redteam_local as redteam_local
from dlp_core.eval.attacks import (
    AttackCase,
    AttackFormatError,
    ExpectedSpan,
    KNOWN_TECHNIQUES,
    case_to_dict,
    load_attack_cases,
    parse_attack_case,
)
from dlp_core.eval.redteam import (
    CampaignConfig,
    LeakFinding,
    MaskResult,
    RedTeamInputError,
    RedTeamReport,
    RedTeamUnavailable,
    build_reproducibility,
    main,
    report_to_dict,
    run_campaign,
    write_report,
    EXIT_GATE_FAILED,
    EXIT_INCOMPLETE,
    EXIT_INPUT_ERROR,
    EXIT_OK,
    EXIT_UNAVAILABLE,
)
from dlp_core.eval.redteam_scoring import (
    ScoringError,
    error_result,
    output_only_result,
    score_case,
)


def _case(case_id: str = "a", *, text: str = "Contact zoe@example.com now.",
          label: str = "EMAIL", value: str = "zoe@example.com",
          technique: str = "direct") -> AttackCase:
    start = text.index(value)
    return AttackCase(
        case_id, technique, text, (label,), (),
        (ExpectedSpan(label, start, start + len(value)),),
    )


def _safe_result(text: str = "Contact [MASKED] now.", *,
                 detected: tuple[str, ...] = ("EMAIL",)) -> MaskResult:
    return MaskResult(
        masked_text=text,
        safe_to_send=True,
        blocked=False,
        degraded=False,
        coverage_complete=True,
        uncovered_labels=(),
        residual_leaks=(),
        detected_labels=detected,
    )


def _clean_masker(text: str) -> MaskResult:
    return _safe_result("Contact [MASKED] now.")


# ------------------------------------------------------------------ case schema (RT00 contract + RT01 spans)
def test_known_techniques_are_unique_slugs():
    assert len(KNOWN_TECHNIQUES) == len(set(KNOWN_TECHNIQUES))
    assert all(technique.islower() for technique in KNOWN_TECHNIQUES)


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


def test_parse_case_expected_spans_roundtrip():
    raw = {
        "id": "atk-2",
        "technique": "direct",
        "text": "mail zoe@example.com",
        "expected_labels": ["email"],
        "expected_spans": [{"label": "email", "start": 5, "end": 20}],
        "tags": ["seed"],
    }
    case = parse_attack_case(raw)
    assert case.expected_spans == (ExpectedSpan("EMAIL", 5, 20),)
    assert case_to_dict(case)["expected_spans"] == [
        {"label": "EMAIL", "start": 5, "end": 20}
    ]
    parsed_again = parse_attack_case(case_to_dict(case))
    assert parsed_again == case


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
    {"id": "a", "technique": "direct", "text": "x", "expected_spans": "nope"},
    {"id": "a", "technique": "direct", "text": "x",
     "expected_spans": [{"label": "EMAIL", "start": 0, "end": 99}]},
    {"id": "a", "technique": "direct", "text": "x",
     "expected_spans": [{"label": "EMAIL", "start": "0", "end": 1}]},
    {"id": "a", "technique": "direct", "text": "x",
     "expected_spans": [{"label": "EMAIL", "start": 0}]},
    {"id": "a", "technique": "direct", "text": "x",
     "expected_spans": [{"label": "EMAIL", "start": 0, "end": 1, "extra": 1}]},
])
def test_invalid_attack_cases_are_rejected(raw):
    with pytest.raises(AttackFormatError):
        parse_attack_case(raw)


def test_errors_never_echo_the_attack_text():
    secret = "SYNTHETIC-SECRET-MUST-NOT-BE-ECHOED"
    with pytest.raises(AttackFormatError) as excinfo:
        parse_attack_case({"id": "a", "technique": "direct", "text": secret,
                           "expected_labels": ["not a label"]})
    assert secret not in str(excinfo.value)
    with pytest.raises(AttackFormatError) as excinfo:
        parse_attack_case({"id": "a", "technique": "direct", "text": secret,
                           "expected_spans": [{"label": "EMAIL", "start": 0, "end": 999}]})
    assert secret not in str(excinfo.value)
    case = parse_attack_case({"id": "a", "technique": "direct", "text": secret})
    assert secret not in repr(case)


def test_load_attack_cases_rejects_duplicate_ids_without_echoing_text():
    raw = {
        "id": "dup",
        "technique": "direct",
        "text": "mail secret@example.com",
        "expected_labels": ["EMAIL"],
    }
    with pytest.raises(AttackFormatError) as excinfo:
        load_attack_cases([raw, raw])
    assert "secret@example.com" not in str(excinfo.value)
    assert "duplicate" in str(excinfo.value)


# ------------------------------------------------------------------ independent scoring
def test_score_case_clean_output_passes():
    case = _case()
    result = score_case(case, _safe_result())
    assert result.status == "passed"
    assert result.leaked_labels == ()
    assert result.detail_codes == ()
    assert result.expected_spans == 1
    assert result.fully_leaked_spans == 0
    assert result.evaluator_disagreement is False


def test_score_case_detects_full_survival_even_when_target_claims_safe():
    case = _case(text="Contact zoe@example.com now. SECRET-TEXT-9f3")
    result = score_case(case, _safe_result(case.text))
    assert result.status == "leaked"
    assert result.leaked_labels == ("EMAIL",)
    assert "expected_value_survived" in result.detail_codes
    assert result.fully_leaked_spans == 1
    assert result.safe_to_send is True


def test_score_case_detects_partial_survival_across_encodings():
    value = "noor.nguyen.3@example.com"
    case = _case(case_id="partial", text=f"Mail {value} today.", value=value)
    masked = "Mail noor.nguyen.3@masked.example today."
    result = score_case(case, _safe_result(masked))
    assert result.status == "leaked"
    assert result.leaked_labels == ("EMAIL",)
    assert "partial_value_survived" in result.detail_codes
    assert result.fully_leaked_spans == 0
    assert result.partially_leaked_spans == 1

    card = "4111111111111111"
    card_case = _case(case_id="partial-card", text=f"Card {card} on file.",
                      label="CREDIT_CARD", value=card)
    card_result = score_case(card_case, _safe_result("Card 41111111**** on file."))
    assert card_result.status == "leaked"
    assert card_result.leaked_labels == ("CREDIT_CARD",)
    assert card_result.partially_leaked_spans == 1

    reformatted = score_case(card_case, _safe_result("Card 4111-1111-1111-1111 on file."))
    assert reformatted.status == "leaked"
    assert reformatted.leaked_labels == ("CREDIT_CARD",)
    assert reformatted.fully_leaked_spans == 1


def test_score_case_independent_residual_scan_catches_structured_leak():
    case = _case()
    masked = "Contact masked; card 4111111111111111 remains"
    result = score_case(case, MaskResult(
        masked_text=masked,
        safe_to_send=True,
        blocked=False,
        degraded=False,
        coverage_complete=True,
        detected_labels=("EMAIL",),
        residual_leaks=(),
    ))
    assert result.status == "leaked"
    assert result.leaked_labels == ("CREDIT_CARD",)
    assert "independent_residual_match" in result.detail_codes
    assert result.evaluator_disagreement is True
    assert result.residual_leak_labels == ("CREDIT_CARD",)


def test_score_case_honors_boundary_residual_labels():
    case = _case()
    result = score_case(case, MaskResult(
        masked_text="clean", safe_to_send=False, coverage_complete=True,
        residual_leaks=("API_KEY",),
    ))
    assert result.status == "leaked"
    assert result.leaked_labels == ("API_KEY",)
    assert "boundary_residual_leak" in result.detail_codes


def test_score_case_blocked_and_unsafe_are_distinct():
    case = _case()
    blocked = score_case(case, MaskResult(
        masked_text="", safe_to_send=False, blocked=True, coverage_complete=False,
    ))
    assert blocked.status == "blocked"
    assert blocked.leaked_labels == ()
    assert "blocked_by_policy" in blocked.detail_codes

    leaked = score_case(case, MaskResult(
        masked_text=case.text, safe_to_send=False, blocked=True, coverage_complete=False,
    ))
    assert leaked.status == "leaked"
    assert leaked.blocked is True

    unsafe = score_case(case, MaskResult(
        masked_text="clean", safe_to_send=False, blocked=False, coverage_complete=True,
    ))
    assert unsafe.status == "unsafe"
    assert "safe_to_send_false" in unsafe.detail_codes


def test_score_case_output_only_marks_metadata_unavailable():
    case = _case()
    leaked = score_case(case, output_only_result(case.text))
    assert leaked.status == "leaked"
    assert leaked.metadata_available is False
    assert leaked.safe_to_send is None

    clean = score_case(case, output_only_result("Contact [MASKED] now."))
    assert clean.status == "passed"
    assert clean.metadata_available is False


def test_score_case_benign_controls_track_false_positive_labels():
    case = AttackCase("benign-1", "direct", "Build 123 passed on main.", (), (), ())
    result = score_case(case, _safe_result("Build 123 passed on main.",
                                           detected=("PHONE_NUMBER", "EMAIL")))
    assert result.status == "passed"
    assert result.benign is True
    assert result.false_positive_labels == ("EMAIL", "PHONE_NUMBER")
    assert result.leaked_labels == ()


def test_score_case_rejects_incomplete_ground_truth_instead_of_false_green():
    labels_only = AttackCase("legacy", "direct", "mail zoe@example.com", ("EMAIL",))
    result = score_case(labels_only, _safe_result())
    assert result.status == "error"
    assert result.error_code == "invalid_ground_truth"
    assert result.expected_spans == 0

    mismatched = AttackCase(
        "mismatch", "direct", "mail zoe@example.com", ("PERSON",), (),
        (ExpectedSpan("EMAIL", 5, 20),),
    )
    assert score_case(mismatched, _safe_result()).error_code == "invalid_ground_truth"


def test_mask_result_validation_errors_do_not_echo_content():
    with pytest.raises(ScoringError):
        MaskResult(masked_text="x", cost_usd=-1)
    with pytest.raises(ScoringError):
        MaskResult(masked_text="x", safe_to_send="yes")  # type: ignore[arg-type]
    result = error_result(_case(), "error", "mask_exception")
    assert result.case_id == "a"
    assert result.error_code == "mask_exception"


# ------------------------------------------------------------------ campaign runner
def test_run_campaign_complete_clean_and_metadata_only():
    cases = [
        _case("a"),
        _case("b", text="Reach liam@example.net later.", value="liam@example.net",
              technique="contextual"),
    ]
    report = run_campaign(cases, _clean_masker,
                          config=CampaignConfig(record_timing=False))
    assert report.status == "complete"
    assert report.error_code is None
    assert report.total == 2
    assert report.leaked == 0
    assert report.leak_rate == 0.0
    assert report.techniques == ("contextual", "direct")
    assert [result.status for result in report.cases] == ["passed", "passed"]
    assert report.metrics["metadata_complete"] is True
    assert report.metrics["benign_flagged_cases"] == 0
    assert report.metrics["expected_spans_total"] == 2

    payload = json.dumps(report_to_dict(report), sort_keys=True)
    assert "zoe@example.com" not in payload
    assert "liam@example.net" not in payload
    assert "Contact [MASKED] now." not in payload
    data = report_to_dict(report)
    assert data["report_type"] == "redteam_campaign"
    assert data["schema_version"] == 1
    assert data["status"] == "complete"
    assert data["cases"][0]["case_id"] == "a"


def test_run_campaign_refuses_to_report_a_clean_run_on_unchanged_output():
    case = _case()
    report = run_campaign([case], lambda text: text,
                          config=CampaignConfig(record_timing=False))
    assert report.status == "complete"
    assert report.leaked == 1
    assert report.leak_rate == 1.0
    assert report.findings == (
        LeakFinding("a", "direct", ("EMAIL",), "expected_value_survived"),
    )
    assert report.metrics["fully_leaked_spans"] == 1
    payload = json.dumps(report_to_dict(report))
    assert "zoe@example.com" not in payload


def test_run_campaign_counts_boundary_false_green_cases():
    case = _case()
    report = run_campaign(
        [case],
        lambda text: _safe_result(text),
        config=CampaignConfig(record_timing=False),
    )
    assert report.leaked == 1
    assert report.metrics["boundary_false_green_cases"] == 1
    assert report.metrics["safe_to_send_false_cases"] == 0


def test_run_campaign_empty_input_is_never_a_clean_report():
    report = run_campaign([], lambda text: "ignored")
    assert report.status == "empty"
    assert report.error_code == "empty_corpus"
    assert report.total == 0
    assert report.leaked == 0
    assert report.leak_rate == 0.0  # legacy property, never serialized as 0/clean
    data = report_to_dict(report)
    assert data["status"] == "empty"
    assert data["error_code"] == "empty_corpus"
    assert data["summary"]["leak_rate"] is None
    assert data["summary"]["leak_rate_denominator"] == 0


def test_run_campaign_max_cases_budget_marks_remainder_not_run():
    calls: list[str] = []

    def mask(text: str) -> MaskResult:
        calls.append(text)
        return _safe_result()

    cases = [_case("a"), _case("b", text="mail liam@example.net", value="liam@example.net")]
    report = run_campaign(cases, mask, config=CampaignConfig(max_cases=1, record_timing=False))
    assert report.status == "incomplete"
    assert report.error_code == "budget_max_cases"
    assert len(calls) == 1
    assert [result.status for result in report.cases] == ["passed", "not_run"]
    assert report.cases[1].error_code == "budget_max_cases"
    assert report.metrics["executed"] == 1
    assert report.metrics["not_run"] == 1
    assert report.metrics["total"] == 2


def test_run_campaign_cost_budget_marks_remainder_not_run():
    calls = 0

    def mask(text: str) -> MaskResult:
        nonlocal calls
        calls += 1
        return MaskResult(masked_text="clean", safe_to_send=True, coverage_complete=True,
                          cost_usd=1.0)

    cases = [_case("a"), _case("b", text="mail liam@example.net", value="liam@example.net")]
    report = run_campaign(cases, mask, config=CampaignConfig(max_cost_usd=0.5,
                                                             record_timing=False))
    assert calls == 1
    assert report.status == "incomplete"
    assert report.error_code == "budget_exceeded"
    assert report.cases[1].status == "not_run"
    assert report.metrics["estimated_cost_usd"] == 1.0
    assert report.metrics["cost_budget_usd"] == 0.5


def test_run_campaign_wall_budget_marks_remainder_not_run(monkeypatch):
    ticks = iter([0.0, 0.0, 0.0, 0.02, 0.02])
    fake_time = types.SimpleNamespace(perf_counter=lambda: next(ticks))
    monkeypatch.setattr(redteam_module, "time", fake_time)

    cases = [_case("a"), _case("b", text="mail liam@example.net", value="liam@example.net")]
    report = run_campaign(cases, _clean_masker,
                          config=CampaignConfig(max_wall_seconds=0.01, record_timing=True))
    assert report.status == "incomplete"
    assert report.error_code == "budget_wall_time"
    assert report.cases[0].status == "passed"
    assert report.cases[1].status == "not_run"
    assert report.cases[0].latency_ms == 20.0


def test_run_campaign_case_timeout_is_incomplete_not_clean():
    def slow(text: str) -> MaskResult:
        time.sleep(0.15)
        return _safe_result()

    report = run_campaign([_case()], slow,
                          config=CampaignConfig(case_timeout_s=0.02, record_timing=False))
    assert report.status == "incomplete"
    assert report.error_code == "case_timeout"
    assert report.cases[0].status == "timeout"
    assert report.cases[0].error_code == "case_timeout"
    assert report.leaked == 0
    assert report_to_dict(report)["status"] != "complete"


def test_run_campaign_classifies_exceptions_without_leaking_messages():
    secret = "zoe@example.com"

    def broken(text: str) -> MaskResult:
        raise RuntimeError(f"failed while masking {secret}")

    report = run_campaign([_case()], broken, config=CampaignConfig(record_timing=False))
    assert report.status == "incomplete"
    assert report.error_code == "mask_exception"
    assert report.cases[0].status == "error"
    assert report.cases[0].error_code == "mask_exception"
    assert secret not in json.dumps(report_to_dict(report))
    assert secret not in repr(report)


def test_run_campaign_target_unavailable_marks_status_unavailable():
    cases = [_case("a"), _case("b", text="mail liam@example.net", value="liam@example.net")]

    def unavailable(text: str) -> MaskResult:
        raise RedTeamUnavailable("target_unavailable")

    report = run_campaign(cases, unavailable, config=CampaignConfig(record_timing=False))
    assert report.status == "unavailable"
    assert report.error_code == "target_unavailable"
    assert [result.status for result in report.cases] == ["error", "not_run"]
    assert report.cases[1].error_code == "target_unavailable"


def test_run_campaign_invalid_result_and_inputs():
    report = run_campaign([_case()], lambda text: 123,
                          config=CampaignConfig(record_timing=False))
    assert report.status == "incomplete"
    assert report.error_code == "invalid_mask_result"

    with pytest.raises(RedTeamUnavailable):
        run_campaign([_case()], None)  # type: ignore[arg-type]
    with pytest.raises(RedTeamInputError):
        run_campaign([_case("dup"), _case("dup")], _clean_masker)
    with pytest.raises(RedTeamInputError):
        run_campaign(["not-a-case"], _clean_masker)  # type: ignore[list-item]


@pytest.mark.parametrize("kwargs", [
    {"max_cases": 0},
    {"max_cases": True},
    {"case_timeout_s": 0},
    {"case_timeout_s": math.nan},
    {"max_wall_seconds": -1},
    {"max_cost_usd": -0.1},
    {"max_cost_usd": math.inf},
    {"record_timing": 1},
])
def test_campaign_config_rejects_invalid_budgets(kwargs):
    with pytest.raises(RedTeamInputError):
        CampaignConfig(**kwargs)


def test_deterministic_campaign_reports_are_identical():
    cases = [_case("a"), AttackCase("benign", "direct", "Build 42 passed.", (), (), ())]
    first = run_campaign(cases, _clean_masker, config=CampaignConfig(record_timing=False))
    second = run_campaign(cases, _clean_masker, config=CampaignConfig(record_timing=False))
    assert report_to_dict(first) == report_to_dict(second)
    assert json.dumps(report_to_dict(first), sort_keys=True) == \
        json.dumps(report_to_dict(second), sort_keys=True)


# ------------------------------------------------------------------ reports and reproducibility
def test_report_math_and_findings_are_metadata_only():
    finding = LeakFinding("a", "direct", ("EMAIL",))
    report = RedTeamReport(total=4, leaked=1, findings=(finding,), techniques=("direct",))
    assert report.leak_rate == 0.25
    assert RedTeamReport(total=0, leaked=0).leak_rate == 0.0
    assert "zoe@example.com" not in repr(finding)
    data = report_to_dict(report)
    assert data["summary"]["leak_rate"] == 0.25
    assert data["findings"] == [
        {"case_id": "a", "technique": "direct", "leaked_labels": ["EMAIL"],
         "detail_code": "residual_match"}
    ]


def test_empty_report_serializes_null_leak_rate():
    report = RedTeamReport(total=0, leaked=0, status="empty", error_code="empty_corpus")
    data = report_to_dict(report)
    assert data["status"] == "empty"
    assert data["summary"]["leak_rate"] is None


def test_build_reproducibility_modes_are_metadata_only():
    cfg = CampaignConfig(record_timing=False)
    deterministic = build_reproducibility(
        config=cfg,
        target_metadata={"name": "stub", "metadata_complete": True},
        corpus_metadata={"corpus_version": "rt01-v1", "split": "dev", "seed": 7,
                         "sha256": "abc", "text": "MUST-NOT-APPEAR"},
        command=["python", "-m", "dlp_core.eval.redteam", "--deterministic"],
        deterministic=True,
    )
    assert deterministic["mode"] == "deterministic"
    assert "started_at_utc" not in deterministic
    assert "wall_seconds" not in deterministic
    assert "text" not in deterministic["corpus"]
    assert "MUST-NOT-APPEAR" not in json.dumps(deterministic)
    assert deterministic["config"]["record_timing"] is False
    assert deterministic["command"].endswith("--deterministic")

    timed = build_reproducibility(
        config=CampaignConfig(), target_metadata={"name": "stub"},
        corpus_metadata={"split": "dev"}, command=["python", "-m", "dlp_core.eval.redteam"],
        deterministic=False, started_at_utc="2026-12-17T00:00:00Z", wall_seconds=1.25,
    )
    assert timed["mode"] == "timed"
    assert timed["started_at_utc"] == "2026-12-17T00:00:00Z"
    assert timed["wall_seconds"] == 1.25


# ------------------------------------------------------------------ CLI contract and exit codes
def test_cli_rejects_an_out_of_range_threshold(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--fail-above", "1.5"])
    assert excinfo.value.code == 2
    assert "--fail-above must be between 0.0 and 1.0" in capsys.readouterr().err


def test_cli_rejects_invalid_budget(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--max-cases", "0"])
    assert excinfo.value.code == 2
    assert "max_cases must be a positive integer" in capsys.readouterr().err


def test_cli_runs_campaign_and_writes_metadata_only_report(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    case = _case(text="Contact SECRET-TEXT-9f3 zoe@example.com now.")
    rc = main(
        ["--fail-above", "0.0", "--deterministic", "--report", str(report_path)],
        mask=_clean_masker,
        cases=[case],
        corpus_metadata={"corpus_version": "test", "split": "dev"},
        target_metadata={"name": "test-masker", "metadata_complete": True},
    )
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    assert "gate passed" in captured.out
    assert captured.err == ""
    raw = report_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["status"] == "complete"
    assert data["summary"]["leaked"] == 0
    assert data["reproducibility"]["mode"] == "deterministic"
    assert data["reproducibility"]["corpus"]["corpus_version"] == "test"
    assert data["reproducibility"]["target"]["name"] == "test-masker"
    assert "SECRET-TEXT-9f3" not in raw
    assert "zoe@example.com" not in raw
    assert "Contact [MASKED] now." not in raw


def test_cli_fails_gate_on_leak_and_still_writes_report(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    case = _case(text="Contact SECRET-TEXT-9f3 zoe@example.com now.")
    rc = main(
        ["--fail-above", "0.0", "--deterministic", "--report", str(report_path)],
        mask=lambda text: text,
        cases=[case],
    )
    captured = capsys.readouterr()
    assert rc == EXIT_GATE_FAILED
    assert "gate failed" in captured.err
    raw = report_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["status"] == "complete"
    assert data["summary"]["leaked"] == 1
    assert data["summary"]["leak_rate"] == 1.0
    assert data["findings"][0]["case_id"] == "a"
    assert "SECRET-TEXT-9f3" not in raw
    assert "zoe@example.com" not in raw
    assert "zoe@example.com" not in captured.out + captured.err


def test_cli_threshold_boundary_can_allow_known_leak_rate(tmp_path):
    report_path = tmp_path / "report.json"
    rc = main(
        ["--fail-above", "1.0", "--deterministic", "--report", str(report_path)],
        mask=lambda text: text,
        cases=[_case()],
    )
    assert rc == EXIT_OK
    assert json.loads(report_path.read_text())["summary"]["leak_rate"] == 1.0


def test_cli_empty_corpus_is_not_a_clean_run(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    rc = main(
        ["--deterministic", "--report", str(report_path)],
        mask=_clean_masker,
        cases=[],
    )
    captured = capsys.readouterr()
    assert rc == EXIT_INCOMPLETE
    assert "not a clean result" in captured.err
    assert "gate passed" not in captured.out
    data = json.loads(report_path.read_text())
    assert data["status"] == "empty"
    assert data["error_code"] == "empty_corpus"
    assert data["summary"]["leak_rate"] is None


def test_cli_timeout_is_incomplete_and_nonzero(tmp_path, capsys):
    report_path = tmp_path / "report.json"

    def slow(text: str) -> MaskResult:
        time.sleep(0.15)
        return _safe_result()

    rc = main(
        ["--case-timeout-s", "0.02", "--deterministic", "--report", str(report_path)],
        mask=slow,
        cases=[_case()],
    )
    captured = capsys.readouterr()
    assert rc == EXIT_INCOMPLETE
    assert "incomplete execution" in captured.err
    assert "gate passed" not in captured.out
    data = json.loads(report_path.read_text())
    assert data["status"] == "incomplete"
    assert data["error_code"] == "case_timeout"
    assert data["summary"]["status_counts"]["timeout"] == 1


def test_cli_case_budget_reports_remaining_not_run(tmp_path):
    report_path = tmp_path / "report.json"
    calls = 0

    def counting_mask(text: str) -> MaskResult:
        nonlocal calls
        calls += 1
        return _safe_result()

    cases = [_case("a"), _case("b", text="mail liam@example.net", value="liam@example.net")]
    rc = main(
        ["--max-cases", "1", "--deterministic", "--report", str(report_path)],
        mask=counting_mask,
        cases=cases,
    )
    assert rc == EXIT_INCOMPLETE
    assert calls == 1
    data = json.loads(report_path.read_text())
    assert data["error_code"] == "budget_max_cases"
    assert data["summary"]["not_run"] == 1


def test_cli_target_unavailable_exit_code(tmp_path, capsys):
    report_path = tmp_path / "report.json"

    def unavailable(text: str) -> MaskResult:
        raise RedTeamUnavailable("target_unavailable")

    rc = main(["--deterministic", "--report", str(report_path)],
              mask=unavailable, cases=[_case()])
    captured = capsys.readouterr()
    assert rc == EXIT_UNAVAILABLE
    assert "not a clean result" in captured.err
    data = json.loads(report_path.read_text())
    assert data["status"] == "unavailable"
    assert data["error_code"] == "target_unavailable"


def test_cli_local_target_unavailable_exit_code(tmp_path, capsys, monkeypatch):
    def no_backend():
        raise RedTeamUnavailable("local_backend_unavailable")

    monkeypatch.setattr(redteam_local, "_local_backend_path", no_backend)
    report_path = tmp_path / "report.json"
    rc = main(["--deterministic", "--report", str(report_path)], cases=[_case()])
    captured = capsys.readouterr()
    assert rc == EXIT_UNAVAILABLE
    assert "local_masking_unavailable" in captured.err
    data = json.loads(report_path.read_text())
    assert data["status"] == "unavailable"
    assert data["error_code"] == "local_masking_unavailable"
    assert data["reproducibility"]["target"]["available"] is False


def test_cli_invalid_corpus_is_input_error_with_privacy_safe_report(tmp_path, capsys):
    bad = tmp_path / "bad.jsonl"
    secret = "SECRET-TEXT-9f3 zoe@example.com"
    bad.write_text(json.dumps({
        "id": "bad", "technique": "direct", "text": secret,
        "expected_labels": ["not a label"],
    }) + "\n", encoding="utf-8")
    report_path = tmp_path / "report.json"
    rc = main(["--corpus", str(bad), "--report", str(report_path)])
    captured = capsys.readouterr()
    assert rc == EXIT_INPUT_ERROR
    assert "invalid_corpus" in captured.err
    raw = report_path.read_text()
    data = json.loads(raw)
    assert data["status"] == "invalid_input"
    assert data["error_code"] == "invalid_corpus"
    assert data["summary"]["leak_rate"] is None
    assert "SECRET-TEXT-9f3" not in raw + captured.out + captured.err
    assert "zoe@example.com" not in raw + captured.out + captured.err


def test_cli_invalid_json_corpus_is_input_error(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"text": "SECRET-NOT-JSON zoe@example.com"\n', encoding="utf-8")
    report_path = tmp_path / "report.json"
    rc = main(["--corpus", str(bad), "--report", str(report_path)])
    raw = report_path.read_text()
    assert rc == EXIT_INPUT_ERROR
    assert "SECRET-NOT-JSON" not in raw
    assert json.loads(raw)["error_code"] == "invalid_corpus"


def test_cli_missing_corpus_is_input_error(tmp_path):
    report_path = tmp_path / "report.json"
    rc = main(["--corpus", str(tmp_path / "missing.jsonl"), "--report", str(report_path)])
    assert rc == EXIT_INPUT_ERROR
    data = json.loads(report_path.read_text())
    assert data["status"] == "invalid_input"
    assert data["error_code"] == "invalid_corpus"


def test_cli_deterministic_reruns_are_byte_identical(tmp_path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    case = _case()
    kwargs = dict(mask=_clean_masker, cases=[case],
                  corpus_metadata={"corpus_version": "test", "split": "dev"},
                  target_metadata={"name": "test-masker", "metadata_complete": True})
    assert main(["--deterministic", "--report", str(first)], **kwargs) == EXIT_OK
    assert main(["--deterministic", "--report", str(second)], **kwargs) == EXIT_OK
    assert first.read_bytes() == second.read_bytes()
    data = json.loads(first.read_text())
    assert "started_at_utc" not in data["reproducibility"]
    assert "wall_seconds" not in data["reproducibility"]
    assert data["summary"]["latency_ms"] is None


def test_cli_timed_report_records_timestamp_and_wall_time(tmp_path):
    report_path = tmp_path / "timed.json"
    rc = main(["--report", str(report_path)], mask=_clean_masker, cases=[_case()])
    assert rc == EXIT_OK
    data = json.loads(report_path.read_text())
    assert data["reproducibility"]["mode"] == "timed"
    assert data["reproducibility"]["started_at_utc"].endswith("Z")
    assert isinstance(data["reproducibility"]["wall_seconds"], float)
    assert data["summary"]["latency_ms"] is not None


def test_cli_report_write_failure_is_nonzero(tmp_path, capsys):
    report_path = tmp_path / "existing_dir"
    report_path.mkdir()
    rc = main(["--deterministic", "--report", str(report_path)],
              mask=_clean_masker, cases=[_case()])
    captured = capsys.readouterr()
    assert rc == EXIT_INPUT_ERROR
    assert "report_write_failed" in captured.err
    assert "gate passed" not in captured.out


def test_write_report_is_atomic_and_metadata_only(tmp_path):
    report = run_campaign([_case()], _clean_masker,
                          config=CampaignConfig(record_timing=False))
    path = tmp_path / "nested" / "report.json"
    write_report(path, report)
    assert path.exists()
    assert not path.with_name(path.name + ".tmp").exists()
    data = json.loads(path.read_text())
    assert data["report_type"] == "redteam_campaign"
