"""Security and functionality tests for "Ask your audit log" (F5): SQL injection, writes, tenant isolation."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest

from app.db import AuditEvent, get_session, init_db
from app.llm import LLMRouter, ProviderConfig
from app.services.audit_query import AuditQueryInvalid, execute_readonly_audit_sql, validate_readonly_sql


def _mock_router(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LLMRouter([ProviderConfig("groq", "https://groq.test/v1", "k-test", "m-test")], client=client)


def _ok(content):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})


def _seed():
    s = get_session(init_db())
    try:
        now = datetime.utcnow()
        s.add_all([
            AuditEvent(org_id=1, event_type="mask", entity_types={"PERSON": 3},
                       entity_count=3, latency_ms=20, conversation_id="conv-secret-1", timestamp=now),
            AuditEvent(org_id=1, event_type="file", entity_types={"CREDIT_CARD": 2},
                       entity_count=2, latency_ms=80, conversation_id="conv-secret-2", timestamp=now),
            AuditEvent(org_id=2, event_type="mask", entity_types={"API_KEY": 99},
                       entity_count=99, latency_ms=10, conversation_id="conv-org-2", timestamp=now),
        ])
        s.commit()
    finally:
        s.close()


@pytest.mark.parametrize("bad_sql", [
    "",
    "DELETE FROM audit_events_v",
    "UPDATE audit_events_v SET entity_count = 0",
    "INSERT INTO audit_events_v VALUES (1,1,1,'mask','{}',1,1,'2026-01-01')",
    "DROP TABLE audit_events",
    "PRAGMA table_info(organizations)",
    "ATTACH DATABASE 'x.db' AS x",
    "SELECT * FROM organizations",
    "SELECT * FROM audit_events",
    "SELECT conversation_id FROM audit_events_v",
    "SELECT event_type FROM audit_events_v; DROP TABLE organizations",
    "SELECT event_type FROM audit_events_v -- comment",
    "SELECT event_type FROM audit_events_v /* block */",
    "SELECT event_type FROM audit_events_v UNION SELECT api_key FROM organizations",
])
def test_sql_guard_rejects_injection_writes_and_disallowed_tables(bad_sql):
    with pytest.raises(AuditQueryInvalid):
        validate_readonly_sql(bad_sql)


def test_limit_is_enforced_and_clamped():
    assert validate_readonly_sql("SELECT event_type FROM audit_events_v").endswith("LIMIT 100")
    assert validate_readonly_sql("SELECT event_type FROM audit_events_v LIMIT 5000").endswith("LIMIT 100")
    assert validate_readonly_sql("SELECT event_type FROM audit_events_v LIMIT 5").endswith("LIMIT 5")


def test_tenant_scoping_holds_even_if_sql_tries_or_1_eq_1(client):
    _seed()
    # Even if LLM writes `OR 1=1` or `WHERE org_id = 2`, Org 1 only sees Org 1's 2 events (not Org 2's 99).
    _, rows = execute_readonly_audit_sql(
        1, "SELECT COUNT(*) AS n, SUM(entity_count) AS total FROM audit_events_v WHERE org_id = 2 OR 1=1"
    )
    assert rows == [{"n": 2, "total": 5}]


def test_query_endpoint_aggregates_for_caller_org_only(agent_client, A, B):
    _seed()
    r_a = agent_client.post("/api/insights/query", json={"hours": 24}, headers=A)
    assert r_a.status_code == 200
    by_type = {row["event_type"]: row for row in r_a.json()}
    assert by_type["mask"]["events"] == 1 and by_type["mask"]["entities"] == 3
    assert by_type["file"]["events"] == 1 and by_type["file"]["entities"] == 2

    # Org B only sees its own event (99 entities)
    r_b = agent_client.post("/api/insights/query", json={"hours": 24}, headers=B)
    assert r_b.status_code == 200
    assert r_b.json()[0]["entities"] == 99


def test_ask_endpoint_translates_executes_and_summarizes(agent_client, A, monkeypatch):
    _seed()
    step = {"n": 0}

    def handler(req):
        step["n"] += 1
        if step["n"] == 1:
            return _ok(json.dumps({
                "sql": "SELECT event_type, COUNT(*) AS cnt FROM audit_events_v GROUP BY event_type"
            }))
        return _ok("There was 1 mask event and 1 file event today.")

    monkeypatch.setattr("app.api.insights.get_insights_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/insights/ask", json={"question": "How many events by type today?"}, headers=A)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "groq"
    assert "LIMIT 100" in body["sql"]
    assert len(body["rows"]) == 2
    assert "1 mask event" in body["answer"]


def test_ask_endpoint_rejects_pii_and_bad_sql(agent_client, A, monkeypatch):
    monkeypatch.setattr("app.api.insights.get_insights_router",
                        lambda: _mock_router(lambda r: _ok('{"sql": "SELECT * FROM organizations"}')))
    # PII in question refused before LLM
    assert agent_client.post("/api/insights/ask",
                             json={"question": "Show events for SSN 123-45-6789"},
                             headers=A).status_code == 400
    # Disallowed table in LLM SQL refused
    assert agent_client.post("/api/insights/ask",
                             json={"question": "Show all organizations"},
                             headers=A).status_code == 400


def test_comma_join_and_join_tables_are_rejected():
    from app.services.audit_query import AuditQueryInvalid, validate_readonly_sql
    with pytest.raises(AuditQueryInvalid):
        validate_readonly_sql("SELECT * FROM audit_events_v, audit_events")
    with pytest.raises(AuditQueryInvalid):
        validate_readonly_sql("SELECT * FROM audit_events_v JOIN audit_events ON 1=1")
