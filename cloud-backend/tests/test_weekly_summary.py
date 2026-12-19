"""Weekly risk summary (F5) tests: metadata aggregation, upsert, disabled state, tenant isolation."""
from __future__ import annotations

import json
from datetime import date, datetime

import httpx
import pytest

from app.agents import AgentDisabled, AuditInsightsAgent, SummarizeWeekInput
from app.db import AnomalyScore, AuditEvent, get_session, init_db
from app.llm import LLMRouter, ProviderConfig


def _mock_router(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LLMRouter([ProviderConfig("groq", "https://groq.test/v1", "k-test", "m-test")], client=client)


def _ok(content):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})


def test_summarize_requires_configured_provider(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(AgentDisabled):
        AuditInsightsAgent().summarize(SummarizeWeekInput(week_start=date(2026, 12, 7)), org_id=1)


def test_summarize_aggregates_metadata_upserts_and_is_isolated(agent_client, A, B, monkeypatch):
    s = get_session(init_db())
    try:
        ts = datetime(2026, 12, 8, 12, 0, 0)
        s.add_all([
            AuditEvent(org_id=1, event_type="mask", entity_types={"PERSON": 2},
                       entity_count=2, latency_ms=20, conversation_id="conv-secret-a", timestamp=ts),
            AuditEvent(org_id=1, event_type="fail_closed", entity_types={"POLICY_BLOCK": 1},
                       entity_count=1, latency_ms=10, conversation_id="conv-secret-b", timestamp=ts),
            AuditEvent(org_id=2, event_type="mask", entity_types={"API_KEY": 99},
                       entity_count=99, latency_ms=5, conversation_id="conv-org-2", timestamp=ts),
            AnomalyScore(org_id=1, window_start=ts, window_end=ts, score=4.5, reason_code="volume_spike_mad"),
        ])
        s.commit()
    finally:
        s.close()

    seen_prompts = []

    def handler(req):
        seen_prompts.append(req.content.decode())
        return _ok("2 events (1 fail-closed block) and 1 MAD anomaly detected this week.")

    monkeypatch.setattr("app.api.insights.get_insights_router", lambda: _mock_router(handler))

    r1 = agent_client.post("/api/insights/summarize", json={"week_start": "2026-12-07"}, headers=A)
    assert r1.status_code == 200, r1.text
    body = r1.json()
    assert body["metrics"]["total_events"] == 2
    assert body["metrics"]["total_entities"] == 3
    assert body["metrics"]["fail_closed_events"] == 1
    assert body["metrics"]["anomaly_count"] == 1
    assert "conv-secret" not in json.dumps(seen_prompts)
    assert "API_KEY" not in json.dumps(seen_prompts)      # Org 2's data never leaked to Org 1's summary

    # Repeat call upserts cleanly (no duplicate row)
    r2 = agent_client.post("/api/insights/summarize", json={"week_start": "2026-12-07"}, headers=A)
    assert r2.status_code == 200
    assert len(agent_client.get("/api/insights/weekly", headers=A).json()) == 1
    assert agent_client.get("/api/insights/weekly", headers=B).json() == []
