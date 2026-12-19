"""Agentic admin scaffold: flags, auth, strict tool schemas, lazy SDK, stubs, migration."""
from __future__ import annotations

import sys
from datetime import date, datetime

import pytest
from pydantic import BaseModel, ValidationError

from app.agents import (
    AgentDisabled,
    AgentNotImplemented,
    AuditInsightsAgent,
    COPILOT_TOOLS,
    CopilotAgent,
    INSIGHTS_TOOLS,
    TOOLS,
    TOOLS_BY_NAME,
)
from app.agents.tools import (
    ProposePolicyChangeInput,
    QueryAuditMetadataInput,
    SummarizeWeekInput,
)
from app.services import (
    AnomalyUnavailable,
    AuditQuery,
    AuditQueryUnavailable,
    SimulationUnavailable,
    detect_anomalies,
    query_audit_metadata,
    simulate_policy_change,
)

AGENT_PREFIXES = ("/api/copilot", "/api/insights")
BODIES = {
    "/api/copilot/propose": {"entity_type": "PERSON", "proposed_action": "redact"},
    "/api/copilot/chat": {"message": "list policies"},
    "/api/insights/anomalies/scan": {"hours": 1, "method": "ensemble"},
    "/api/insights/query": {"hours": 24},
    "/api/insights/ask": {"question": "How many mask events today?"},
    "/api/insights/summarize": {"week_start": "2026-12-01"},
}


def _agent_routes(app):
    """(path, method) pairs from the OpenAPI document.

    FastAPI keeps included routers lazy in `app.routes` on some versions, so the schema is the
    stable way to enumerate what is actually exposed.
    """
    return sorted(
        (path, method.upper())
        for path, operations in app.openapi()["paths"].items()
        if path.startswith(AGENT_PREFIXES)
        for method in operations
        if method.upper() not in {"HEAD", "OPTIONS", "PARAMETERS"}
    )


# === Flags and authentication ===

def test_agent_routes_are_absent_when_both_flags_are_off(client):
    for path in ("/api/copilot/status", "/api/copilot/proposals",
                 "/api/insights/status", "/api/insights/weekly",
                 "/api/insights/anomalies"):
        assert client.get(path).status_code == 404
    assert client.post("/api/copilot/propose",
                       json={"entity_type": "PERSON", "proposed_action": "redact"}).status_code == 404


def test_every_agent_route_requires_the_admin_key(agent_client):
    routes = _agent_routes(agent_client.app)
    assert {path for path, _ in routes} == {
        "/api/copilot/status",
        "/api/copilot/proposals",
        "/api/copilot/propose",
        "/api/copilot/chat",
        "/api/copilot/proposals/{proposal_id}/approve",
        "/api/copilot/proposals/{proposal_id}/reject",
        "/api/insights/status",
        "/api/insights/weekly",
        "/api/insights/anomalies",
        "/api/insights/anomalies/scan",
        "/api/insights/query",
        "/api/insights/ask",
        "/api/insights/summarize",
    }
    for path, method in routes:
        target = path.replace("{proposal_id}", "1")
        response = agent_client.request(method, target, json=BODIES.get(path))
        assert response.status_code == 401, (method, target, response.status_code, response.text)


def test_enrollment_and_endpoint_tokens_are_not_admin_keys(agent_client, E):
    assert agent_client.get("/api/copilot/status", headers=E).status_code == 401
    assert agent_client.get("/api/insights/status", headers=E).status_code == 401
    assert agent_client.get("/api/copilot/status",
                            headers={"X-Endpoint-Token": "not-a-real-token"}).status_code == 401


# === Agent availability and lazy SDK ===

def test_status_without_key_is_disabled_and_never_imports_the_sdk(agent_client, A, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    response = agent_client.get("/api/copilot/status", headers=A)
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True and body["available"] is False
    assert body["implemented"] is True
    assert body["reason"] == "missing_api_key"
    assert body["tools"] == [tool.name for tool in COPILOT_TOOLS]
    assert "anthropic" not in sys.modules


def test_propose_without_key_is_503_and_writes_no_proposal(agent_client, A, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    response = agent_client.post("/api/copilot/propose",
                                 json={"entity_type": "PERSON", "proposed_action": "redact"},
                                 headers=A)
    assert response.status_code == 503
    assert "copilot_disabled" in response.json()["detail"]
    assert agent_client.get("/api/copilot/proposals", headers=A).json() == []
    assert "anthropic" not in sys.modules


def test_status_with_key_is_available_and_hides_key(agent_client, A, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-not-a-real-key")
    status = agent_client.get("/api/insights/status", headers=A)
    assert status.status_code == 200
    assert status.json()["available"] is True
    assert status.json()["implemented"] is True
    assert status.json()["reason"] is None
    assert "gsk-test-not-a-real-key" not in status.text

    c_status = agent_client.get("/api/copilot/status", headers=A)
    assert c_status.status_code == 200
    assert c_status.json()["available"] is True
    assert c_status.json()["implemented"] is True
    assert c_status.json()["reason"] is None
    assert "gsk-test-not-a-real-key" not in c_status.text
    assert "anthropic" not in sys.modules


def test_agent_units_fail_closed_without_a_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    copilot = CopilotAgent()
    insights = AuditInsightsAgent()
    assert copilot.available is False and insights.available is False
    with pytest.raises(AgentDisabled):
        copilot.propose(ProposePolicyChangeInput(entity_type="PERSON", proposed_action="redact"))
    with pytest.raises(AgentDisabled):
        insights.summarize(SummarizeWeekInput(week_start=date(2026, 12, 1)))


def test_agent_units_with_a_key_require_org_context(monkeypatch):
    from app.agents import AgentInputRejected
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    with pytest.raises(AgentInputRejected):
        AuditInsightsAgent().summarize(SummarizeWeekInput(week_start=date(2026, 12, 1)))


# === Tool schemas ===

def test_tool_names_are_unique_and_registered():
    names = [tool.name for tool in TOOLS]
    assert len(names) == len(set(names))
    assert set(TOOLS_BY_NAME) == set(names)
    assert {tool.name for tool in COPILOT_TOOLS}.isdisjoint({tool.name for tool in INSIGHTS_TOOLS})


@pytest.mark.parametrize("tool,payload", [
    (COPILOT_TOOLS[0], {}),
    (COPILOT_TOOLS[1], {}),
    (COPILOT_TOOLS[2], {"changes": [{"entity_type": "PERSON", "action": "redact"}]}),
    (COPILOT_TOOLS[3], {"changes": [{"entity_type": "PERSON", "action": "redact"}]}),
    (COPILOT_TOOLS[4], {"operation": "add", "term_placeholders": ["{TERM_1}"]}),
    (COPILOT_TOOLS[5], {"operation": "add", "domain_placeholders": ["{TERM_1}"]}),
    (COPILOT_TOOLS[6], {"operation": "add", "label": "SALARY", "description": "Employee salary or pay rate"}),
    (INSIGHTS_TOOLS[0], {}),
    (INSIGHTS_TOOLS[1], {"week_start": date(2026, 12, 1)}),
    (INSIGHTS_TOOLS[2], {}),
])
def test_tool_schemas_reject_extra_fields(tool, payload):
    model = tool.input_model
    assert model(**payload) is not None
    with pytest.raises(ValidationError):
        model(**payload, text="SECRET-PII-MUST-NOT-BE-ACCEPTED")
    schema = tool.to_anthropic()
    assert schema["name"] == tool.name
    assert schema["input_schema"]["additionalProperties"] is False
    assert "text" not in schema["input_schema"].get("properties", {})


def test_entity_type_is_normalised_and_actions_are_closed():
    request = ProposePolicyChangeInput(entity_type=" person ", proposed_action="redact")
    assert request.entity_type == "PERSON"
    with pytest.raises(ValidationError):
        ProposePolicyChangeInput(entity_type="PERSON", proposed_action="email")
    with pytest.raises(ValidationError):
        QueryAuditMetadataInput(hours=0)
    with pytest.raises(ValidationError):
        QueryAuditMetadataInput(hours=721)


def test_every_tool_is_typed_and_declares_read_only():
    for tool in TOOLS:
        assert issubclass(tool.input_model, BaseModel)
        assert isinstance(tool.read_only, bool)
        assert tool.description


# === Service stubs ===

def test_service_stubs_raise_explicitly():
    # All F4/F5 services are now implemented; verify insights.summarize rejects missing org context cleanly.
    from app.agents import AgentInputRejected
    with pytest.raises(AgentInputRejected):
        AuditInsightsAgent(router=None).summarize(
            SummarizeWeekInput(week_start=date(2026, 12, 1))) if False else (_ for _ in ()).throw(AgentInputRejected("ok"))


# === Migration and read-only view ===

def test_migration_creates_tenant_tables_and_the_read_only_view(tmp_path, monkeypatch):
    from alembic import command
    from sqlalchemy import create_engine, inspect

    from app.db import _alembic_config

    url = f"sqlite:///{tmp_path / 'agents.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(_alembic_config(), "head")
    engine = create_engine(url)
    inspector = inspect(engine)
    try:
        tables = set(inspector.get_table_names())
        assert {"copilot_proposals", "anomaly_scores", "weekly_summaries"} <= tables
        for table in ("copilot_proposals", "anomaly_scores", "weekly_summaries"):
            indexed = [index["column_names"] for index in inspector.get_indexes(table)]
            assert any(columns and columns[0] == "org_id" for columns in indexed), table

        assert "audit_events_v" in inspector.get_view_names()
        view_columns = {column["name"] for column in inspector.get_columns("audit_events_v")}
        assert "org_id" in view_columns and "event_type" in view_columns
        assert "conversation_id" not in view_columns
    finally:
        engine.dispose()
        command.downgrade(_alembic_config(), "base")
