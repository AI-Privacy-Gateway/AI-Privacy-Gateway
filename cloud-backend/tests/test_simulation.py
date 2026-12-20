"""Policy simulation tests: golden diffs, multi-label changes, guards, path safety, no text leak."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services import (
    SimulationInvalid,
    SimulationUnavailable,
    simulate_policy_change,
    simulate_policy_changes,
)
from dlp_core.eval.case_format import EvalCase, ExpectedSpan, dump_jsonl


def _write_set(tmp_path: Path, name: str = "mini") -> str:
    cases = [
        EvalCase("c1", "Call Farah Ahmed", (ExpectedSpan("PERSON", 5, 16),), ("person",)),
        EvalCase("c2", "Mail bob@example.com", (ExpectedSpan("EMAIL", 5, 20),), ("email",)),
        EvalCase("c3", "Farah and card 4242",
                 (ExpectedSpan("PERSON", 0, 5), ExpectedSpan("CREDIT_CARD", 15, 19)), ("mixed",)),
        EvalCase("c4", "Plain hello", (), ("benign",)),
    ]
    dump_jsonl(cases, tmp_path / f"{name}.jsonl")
    return str(tmp_path)


def test_default_eval_set_loads_and_simulates_url_redact():
    res = simulate_policy_change("URL", "redact")
    assert res.cases == 40
    assert res.changed == 1              # url-1 changes from keep -> redact
    assert res.newly_redacted == 1
    assert res.labels[0].before == "keep" and res.labels[0].after == "redact"
    assert res.labels[0].cases == 1


def test_golden_diff_counts_and_strictest_merge_rule(tmp_path):
    edir = _write_set(tmp_path)
    # PERSON is faker by default. Setting PERSON->redact changes c1 (person only),
    # NOT c3 (person + credit_card: credit_card is already redact, strictest wins).
    res = simulate_policy_change("PERSON", "redact", "mini", eval_dir=edir)
    assert (res.cases, res.changed, res.newly_redacted) == (4, 1, 1)
    assert res.labels[0].spans == 2 and res.labels[0].cases == 2

    # Blocking PERSON blocks both c1 and c3 (2 cases).
    blk = simulate_policy_change("PERSON", "block", "mini", eval_dir=edir)
    assert (blk.changed, blk.blocked, blk.newly_blocked) == (2, 2, 2)


def test_multi_label_simulation_against_custom_org_policy(tmp_path):
    edir = _write_set(tmp_path)
    res = simulate_policy_changes(
        {"PERSON": "keep", "EMAIL": "redact"},
        current={"PERSON": "faker", "EMAIL": "faker"},
        case_set="mini",
        eval_dir=edir,
    )
    assert (res.changed, res.newly_kept, res.newly_redacted) == (2, 1, 1)
    assert "exposes:PERSON" in res.warnings     # PERSON is HIGH risk


def test_no_op_and_missing_label_warnings(tmp_path):
    edir = _write_set(tmp_path)
    res = simulate_policy_changes({"EMAIL": "faker", "IBAN": "block"}, case_set="mini", eval_dir=edir)
    assert "no_op:EMAIL" in res.warnings
    assert "no_cases_for_label:IBAN" in res.warnings


def test_ip_label_warns_value_dependent(tmp_path):
    edir = _write_set(tmp_path)
    res = simulate_policy_change("IP_ADDRESS", "keep", "mini", eval_dir=edir)
    assert "value_dependent_label:IP_ADDRESS" in res.warnings


@pytest.mark.parametrize("label", ["CREDIT_CARD", "API_KEY", "US_SSN", "PASSWORD", "SSN"])
def test_critical_secret_cannot_be_simulated_as_keep(tmp_path, label):
    edir = _write_set(tmp_path)
    with pytest.raises(SimulationInvalid) as e:
        simulate_policy_change(label, "keep", "mini", eval_dir=edir)
    assert "critical_secret_keep" in str(e.value)


def test_invalid_inputs_and_path_traversal_rejected(tmp_path):
    edir = _write_set(tmp_path)
    with pytest.raises(SimulationInvalid):
        simulate_policy_change("PERSON", "allow", "mini", eval_dir=edir)
    with pytest.raises(SimulationInvalid):
        simulate_policy_change("bad label!", "redact", "mini", eval_dir=edir)
    with pytest.raises(SimulationInvalid):
        simulate_policy_change("PERSON", "redact", "../../etc/passwd", eval_dir=edir)
    with pytest.raises(SimulationInvalid):
        simulate_policy_changes({}, eval_dir=edir)
    with pytest.raises(SimulationUnavailable):
        simulate_policy_change("PERSON", "redact", "does_not_exist", eval_dir=edir)


def test_result_contains_no_case_text(tmp_path):
    edir = _write_set(tmp_path)
    res = simulate_policy_change("PERSON", "redact", "mini", eval_dir=edir)
    blob = json.dumps(res.to_dict())
    assert "Farah Ahmed" not in blob and "bob@example.com" not in blob
