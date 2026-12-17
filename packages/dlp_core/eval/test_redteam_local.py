"""RT01 local masking-boundary adapter: safe metadata, unique conversations, integration."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from dlp_core.eval.attacks import AttackCase, ExpectedSpan
from dlp_core.eval.redteam import CampaignConfig, report_to_dict, run_campaign
from dlp_core.eval.redteam_corpus import generate_split, serialize_cases
from dlp_core.eval.redteam_local import (
    LocalMasker,
    mask_result_from_outcome,
)
from dlp_core.eval.redteam_scoring import MaskResult


class RequestBlockedError(Exception):
    def __init__(self, entity_type: str):
        super().__init__(f"blocked {entity_type}")
        self.entity_type = entity_type


def _outcome(**overrides):
    base = dict(
        masked_text="Contact [MASKED] now.",
        safe_to_send=True,
        blocked=False,
        degraded=False,
        coverage_complete=True,
        uncovered_labels=(),
        leaks=(),
        spans=(SimpleNamespace(label="EMAIL"),),
        suggested_rewrite=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_mask_result_from_outcome_is_metadata_only():
    outcome = _outcome(
        leaks=({"type": "CREDIT_CARD", "reason": "survived"}, {"type": "API_KEY"}),
        spans=(SimpleNamespace(label="EMAIL"), SimpleNamespace(label="EMAIL"),
               SimpleNamespace(label="CREDIT_CARD")),
        uncovered_labels=("PHONE_NUMBER",),
    )
    result = mask_result_from_outcome(outcome)
    assert isinstance(result, MaskResult)
    assert result.masked_text == "Contact [MASKED] now."
    assert result.safe_to_send is True
    assert result.blocked is False
    assert result.degraded is False
    assert result.coverage_complete is True
    assert result.residual_leaks == ("API_KEY", "CREDIT_CARD")
    assert result.detected_labels == ("CREDIT_CARD", "EMAIL")
    assert result.uncovered_labels == ("PHONE_NUMBER",)
    assert result.metadata_available is True
    assert "Contact [MASKED]" not in repr(result)


def test_mask_result_from_outcome_rejects_malformed_outcomes():
    with pytest.raises(TypeError):
        mask_result_from_outcome(SimpleNamespace())
    with pytest.raises(TypeError):
        mask_result_from_outcome(_outcome(safe_to_send="yes"))
    with pytest.raises(TypeError):
        mask_result_from_outcome(_outcome(coverage_complete=None))


def test_local_masker_uses_unique_conversation_ids_and_reports_metadata():
    seen: list[str] = []

    def fake_mask(text: str, conversation_id: str):
        seen.append(conversation_id)
        return _outcome()

    masker = LocalMasker(fake_mask, {"tier2_enabled": False, "env": {"X": "1"}})
    first = masker("synthetic one")
    second = masker("synthetic two")
    assert len(seen) == 2
    assert len(set(seen)) == 2
    assert seen[0].startswith("rt01-") and seen[1].startswith("rt01-")
    assert first.metadata_available and second.metadata_available
    meta = masker.metadata
    assert meta["name"] == "local-mask-text"
    assert meta["implementation"] == "app.services.masking.mask_text"
    assert meta["metadata_complete"] is True
    assert meta["mode"] == "local-in-process-callable"
    assert meta["effective_config"]["tier2_enabled"] is False
    assert "synthetic one" not in json.dumps(meta)


def test_local_masker_maps_policy_block_and_propagates_other_errors_safely():
    def blocked(text: str, conversation_id: str):
        raise RequestBlockedError("US_SSN")

    result = LocalMasker(blocked, {})("SSN 123-45-6789")
    assert result.blocked is True
    assert result.safe_to_send is False
    assert result.detected_labels == ("US_SSN",)
    assert result.masked_text == ""

    secret = "SYNTHETIC-SECRET-IN-EXCEPTION zoe@example.com"

    def broken(text: str, conversation_id: str):
        raise RuntimeError(secret)

    case_text = "Contact SYNTHETIC-SECRET-IN-EXCEPTION zoe@example.com now."
    start = case_text.index("zoe@example.com")
    case = AttackCase(
        "a", "direct", case_text, ("EMAIL",), (),
        (ExpectedSpan("EMAIL", start, start + len("zoe@example.com")),),
    )
    report = run_campaign([case], LocalMasker(broken, {}),
                          config=CampaignConfig(record_timing=False))
    assert report.status == "incomplete"
    assert report.cases[0].error_code == "mask_exception"
    payload = json.dumps(report_to_dict(report))
    assert secret not in payload
    assert "zoe@example.com" not in payload


def test_cli_default_local_masker_integration(tmp_path):
    """Exercise the real local `mask_text` boundary through the public CLI in a subprocess."""
    source_cases = generate_split("dev")
    selected = []
    for label in ("EMAIL", "CREDIT_CARD", "IBAN", "PHONE_NUMBER", "API_KEY", "US_SSN"):
        selected.append(next(case for case in source_cases
                             if label in case.expected_labels))
    selected.append(next(case for case in source_cases
                         if not case.expected_labels and not case.expected_spans))
    corpus_path = tmp_path / "selected.jsonl"
    corpus_path.write_bytes(serialize_cases(selected))
    report_path = tmp_path / "report.json"

    repo_root = Path(__file__).resolve().parents[3]
    env = os.environ.copy()
    env.update({
        "DLP_TIER2_ENABLED": "false",
        "DLP_WARM_TIER2": "false",
        "DLP_TIER3_ENABLED": "false",
        "DLP_REWRITE_ENABLED": "false",
        "DLP_VAULT_PERSIST": "false",
        "DLP_FILE_STRICT": "false",
        "CLOUD_SYNC_ENABLED": "false",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    })
    proc = subprocess.run(
        [sys.executable, "-m", "dlp_core.eval.redteam",
         "--corpus", str(corpus_path), "--deterministic",
         "--fail-above", "0.0", "--report", str(report_path)],
        cwd=str(repo_root), env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    raw = report_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["status"] == "complete"
    assert data["summary"]["total"] == len(selected)
    assert data["summary"]["leaked"] == 0
    assert data["summary"]["metadata_complete"] is True
    target = data["reproducibility"]["target"]
    assert target["name"] == "local-mask-text"
    assert target["mode"] == "local-in-process-callable"
    assert target["implementation"] == "app.services.masking.mask_text"
    assert target["metadata_complete"] is True
    effective = target["effective_config"]
    assert effective["rewrite_enabled"] is False
    assert effective["tier3_enabled"] is False
    assert effective["warm_tier2"] is False
    assert effective["env"]["DLP_TIER2_ENABLED"] == "false"
    assert effective["env"]["DLP_VAULT_PERSIST"] == "false"
    assert effective["env"]["HF_HUB_OFFLINE"] == "1"
    assert effective["detectors"]
    for case in selected:
        assert case.text not in raw
        for span in case.expected_spans:
            assert case.text[span.start:span.end] not in raw
    assert proc.stdout.strip().startswith("redteam: gate passed")
