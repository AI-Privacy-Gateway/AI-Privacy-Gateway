"""/mask characterisation tests: lock the status codes, response shape and audit events.

These are deliberately written before the masking service is extracted. They assert what the
route does today so the extraction can move logic without changing a single observable field.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import cloud_sync
from app.main import app
from app.pipeline import engine
from app.security import origin_check
from app.security.auth import get_install_token
from dlp_core import DetectionPipeline, DetectorSpec, UnavailableDetector
from dlp_core.masker import MaskingError, RequestBlockedError
from dlp_core.tier1 import Tier1Engine
from dlp_core.vault import VaultCapacityError

origin_check.ALLOWED_HOSTS = origin_check.ALLOWED_HOSTS | {"testclient"}
client = TestClient(app, base_url="http://127.0.0.1:8765")
AUTH = {"Authorization": f"Bearer {get_install_token()}"}

RESPONSE_FIELDS = {
    "masked_text",
    "suggested_rewrite",
    "entities_found",
    "entity_types",
    "leaks",
    "safe_to_send",
    "degraded",
    "blocked",
    "coverage_complete",
    "uncovered_labels",
    "degraded_reasons",
    "strict",
}

pytestmark = [pytest.mark.integration, pytest.mark.regression]


@pytest.fixture
def events(monkeypatch):
    captured: list[dict] = []

    def record(event_type, **kwargs):
        captured.append({"event_type": event_type, **kwargs})

    monkeypatch.setattr(cloud_sync, "record_event", record)
    return captured


def _tier1_pipeline() -> DetectionPipeline:
    return DetectionPipeline([DetectorSpec(Tier1Engine(), critical=True)])


def _use(monkeypatch, pipeline: DetectionPipeline) -> None:
    monkeypatch.setattr(engine, "detect", lambda text: pipeline.run(text))


def test_success_response_and_mask_event(monkeypatch, events):
    _use(monkeypatch, _tier1_pipeline())
    res = client.post("/api/mask", json={"text": "card 4242 4242 4242 4242",
                                         "conversation_id": "char_ok"}, headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert set(body) == RESPONSE_FIELDS
    assert body["masked_text"] == "card [REDACTED:CREDIT_CARD]"
    assert body["suggested_rewrite"] is None
    assert body["entities_found"] == 1
    assert body["entity_types"] == ["CREDIT_CARD"]
    assert body["leaks"] == []
    assert body["safe_to_send"] is True
    assert body["degraded"] is False
    assert body["blocked"] is False
    assert body["coverage_complete"] is True
    assert body["uncovered_labels"] == []
    assert body["degraded_reasons"] == []
    assert body["strict"] is False

    assert len(events) == 1
    event = events[0]
    assert event["event_type"] == "mask"
    assert event["entity_types"] == {"CREDIT_CARD": 1}
    assert event["entity_count"] == 1
    assert event["conversation_id"] == "char_ok"
    assert isinstance(event["latency_ms"], float)


def test_oversized_text_is_413_and_emits_no_event(monkeypatch, events):
    monkeypatch.setattr(engine, "MAX_TEXT_CHARS", 10)
    res = client.post("/api/mask", json={"text": "x" * 11, "conversation_id": "char_big"},
                      headers=AUTH)
    assert res.status_code == 413
    assert res.json()["detail"] == "Text longer than 10 characters"
    assert events == []


def test_policy_block_is_422_and_emits_policy_block(monkeypatch, events):
    _use(monkeypatch, _tier1_pipeline())

    def block(*args, **kwargs):
        raise RequestBlockedError("INTERNAL_PROJECT_NAME", "policy:DENY_TERM")

    monkeypatch.setattr(engine._masker, "mask", block)
    res = client.post("/api/mask", json={"text": "harmless", "conversation_id": "char_block"},
                      headers=AUTH)
    assert res.status_code == 422
    assert res.json()["detail"] == {
        "reason": "blocked_by_policy",
        "entity_type": "INTERNAL_PROJECT_NAME",
        "rule": "policy:DENY_TERM",
    }
    assert [e["event_type"] for e in events] == ["fail_closed"]
    assert events[0]["entity_types"] == {"POLICY_BLOCK": 1}
    assert events[0]["entity_count"] == 1
    assert events[0]["conversation_id"] == "char_block"


def test_detection_blocked_is_503_and_emits_detection_blocked(monkeypatch, events):
    class Boom:
        name, labels = "t1", frozenset({"EMAIL"})

        def scan(self, text):
            raise RuntimeError("boom")

    pipeline = DetectionPipeline([DetectorSpec(Boom(), critical=True)])
    _use(monkeypatch, pipeline)
    res = client.post("/api/mask", json={"text": "x", "conversation_id": "char_det"}, headers=AUTH)
    assert res.status_code == 503
    assert res.json()["detail"] == "Detection blocked: critical detector failed"
    assert [e["event_type"] for e in events] == ["fail_closed"]
    assert events[0]["entity_types"] == {"DETECTION_BLOCKED": 1}
    assert events[0]["conversation_id"] == "char_det"


@pytest.mark.parametrize("exc", [MaskingError("bad offsets"), VaultCapacityError("full")])
def test_masking_failure_is_503_and_emits_masking_failed(monkeypatch, events, exc):
    _use(monkeypatch, _tier1_pipeline())

    def fail(*args, **kwargs):
        raise exc

    monkeypatch.setattr(engine._masker, "mask", fail)
    res = client.post("/api/mask", json={"text": "x", "conversation_id": "char_fail"},
                      headers=AUTH)
    assert res.status_code == 503
    assert res.json()["detail"] == "Masking failed"
    assert [e["event_type"] for e in events] == ["fail_closed"]
    assert events[0]["entity_types"] == {"MASKING_FAILED": 1}
    assert events[0]["conversation_id"] == "char_fail"


def test_residual_leak_is_200_unsafe_and_emits_residual_leak(monkeypatch, events):
    _use(monkeypatch, _tier1_pipeline())
    monkeypatch.setattr(engine, "residual_scan",
                        lambda text: [{"type": "CREDIT_CARD", "reason": "still present"}])
    res = client.post("/api/mask", json={"text": "card 4242 4242 4242 4242",
                                         "conversation_id": "char_leak"}, headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["masked_text"] == "card [REDACTED:CREDIT_CARD]"
    assert body["safe_to_send"] is False
    assert body["leaks"] == [{"type": "CREDIT_CARD", "reason": "still present"}]
    assert body["coverage_complete"] is True
    assert [e["event_type"] for e in events] == ["fail_closed"]
    assert events[0]["entity_types"] == {"RESIDUAL_LEAK": 1}
    assert events[0]["conversation_id"] == "char_leak"


def test_degraded_strict_is_unsafe_and_emits_degraded_strict(monkeypatch, events):
    pipeline = DetectionPipeline([
        DetectorSpec(Tier1Engine(), critical=True),
        DetectorSpec(UnavailableDetector("tier2", ["PERSON", "ORGANIZATION"])),
    ])
    _use(monkeypatch, pipeline)
    res = client.post("/api/mask", json={"text": "hello", "conversation_id": "char_strict",
                                         "strict": True}, headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["safe_to_send"] is False
    assert body["degraded"] is True
    assert body["coverage_complete"] is False
    assert body["uncovered_labels"] == ["ORGANIZATION", "PERSON"]
    assert body["degraded_reasons"] == ["tier2:DetectorUnavailable"]
    assert body["strict"] is True
    assert [e["event_type"] for e in events] == ["fail_closed"]
    assert events[0]["entity_types"] == {"DEGRADED_STRICT": 1}
    assert events[0]["conversation_id"] == "char_strict"
