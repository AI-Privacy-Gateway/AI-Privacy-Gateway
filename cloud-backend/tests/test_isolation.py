"""One organization must never see or change another's data."""


from app.defaults import CANONICAL_DEFAULT_POLICIES


def _policy_id(client, headers, etype):
    return next(p["id"] for p in client.get("/api/policies", headers=headers).json() if p["entity_type"] == etype)


def test_orgs_see_only_their_own_policies(client, A, B):
    assert len(client.get("/api/policies", headers=A).json()) == len(CANONICAL_DEFAULT_POLICIES)
    assert client.get("/api/policies", headers=B).json() == []
    assert client.get("/api/policies/PERSON", headers=B).status_code == 404
    assert client.get("/api/policies/export", headers=B).json() == {}


def test_org_id_query_param_cannot_switch_tenants(client, A, B):
    assert client.get("/api/policies?org_id=1", headers=B).json() == []
    assert len(client.get("/api/policies?org_id=2", headers=A).json()) == len(CANONICAL_DEFAULT_POLICIES)


def test_cannot_update_or_delete_another_orgs_policy(client, A, B):
    pid = _policy_id(client, A, "PERSON")
    assert client.put(f"/api/policies/{pid}", json={"action": "keep"}, headers=B).status_code == 404
    assert client.delete(f"/api/policies/{pid}", headers=B).status_code == 404
    assert client.get("/api/policies/PERSON", headers=A).json()["action"] == "faker"


def test_body_org_id_is_ignored_on_create(client, A, B):
    r = client.post("/api/policies", json={"org_id": 1, "entity_type": "NEWTYPE", "action": "redact"}, headers=B)
    assert r.status_code == 201 and r.json()["org_id"] != 1
    assert "NEWTYPE" not in client.get("/api/policies/export", headers=A).json()
    assert client.get("/api/policies/export", headers=B).json() == {"NEWTYPE": "redact"}


def test_same_entity_type_can_exist_in_two_orgs(client, A, B):
    assert client.post("/api/policies", json={"entity_type": "PERSON", "action": "redact"}, headers=B).status_code == 201


def test_audit_events_are_isolated(client, A, B):
    ev = client.post("/api/audit", json={"event_type": "mask", "entity_count": 2,
                                         "entity_types": {"PERSON": 2}}, headers=A).json()
    assert [e["id"] for e in client.get("/api/audit", headers=A).json()] == [ev["id"]]
    assert client.get("/api/audit", headers=B).json() == []
    assert client.get("/api/audit/stats", headers=B).json()["total_events"] == 0
    assert client.get("/api/audit/stats", headers=A).json()["total_entities_masked"] == 2
    assert client.delete(f"/api/audit/{ev['id']}", headers=B).status_code == 404
    assert client.delete(f"/api/audit/{ev['id']}", headers=A).status_code == 204


def test_endpoint_id_must_belong_to_the_caller(client, A, B):
    from app.db import Endpoint, get_session, init_db
    s = get_session(init_db()); ep = Endpoint(org_id=1, hostname="h"); s.add(ep); s.commit(); eid = ep.id; s.close()
    assert client.post("/api/audit", json={"event_type": "mask", "endpoint_id": eid}, headers=A).status_code == 201
    assert client.post("/api/audit", json={"event_type": "mask", "endpoint_id": eid}, headers=B).status_code == 422


def test_agent_proposals_and_insights_are_isolated(agent_client, A, B):
    """The F4/F5 routes are admin-only and always scoped by the API key's organization."""
    from datetime import date, datetime

    from app.db import (AnomalyScore, CopilotProposal, WeeklySummary, get_session, init_db)

    session = get_session(init_db())
    try:
        session.add_all([
            CopilotProposal(org_id=1, entity_type="PERSON", proposed_action="redact"),
            CopilotProposal(org_id=2, entity_type="EMAIL", proposed_action="block"),
            WeeklySummary(org_id=1, week_start=date(2026, 11, 30), metrics={"events": 2}),
            WeeklySummary(org_id=2, week_start=date(2026, 11, 30), metrics={"events": 99}),
            AnomalyScore(org_id=1, window_start=datetime(2026, 11, 30),
                         window_end=datetime(2026, 12, 7), score=0.9,
                         reason_code="volume_spike"),
            AnomalyScore(org_id=2, window_start=datetime(2026, 11, 30),
                         window_end=datetime(2026, 12, 7), score=0.1,
                         reason_code="latency_spike"),
        ])
        session.commit()
    finally:
        session.close()

    a_props = agent_client.get("/api/copilot/proposals", headers=A).json()
    b_props = agent_client.get("/api/copilot/proposals?org_id=1", headers=B).json()
    assert [p["entity_type"] for p in a_props] == ["PERSON"]
    assert [p["entity_type"] for p in b_props] == ["EMAIL"]

    a_weekly = agent_client.get("/api/insights/weekly", headers=A).json()
    b_weekly = agent_client.get("/api/insights/weekly?org_id=1", headers=B).json()
    assert [w["metrics"] for w in a_weekly] == [{"events": 2}]
    assert [w["metrics"] for w in b_weekly] == [{"events": 99}]

    a_anomalies = agent_client.get("/api/insights/anomalies", headers=A).json()
    b_anomalies = agent_client.get("/api/insights/anomalies?org_id=1", headers=B).json()
    assert [a["reason_code"] for a in a_anomalies] == ["volume_spike"]
    assert [a["reason_code"] for a in b_anomalies] == ["latency_spike"]

    # B has no policies of its own, so it cannot even ask the copilot about A's entity type.
    assert agent_client.post("/api/copilot/propose",
                             json={"entity_type": "PERSON", "proposed_action": "redact"},
                             headers=B).status_code == 404
    # B cannot approve or reject A's proposal; A's proposal and policy stay unchanged.
    a_pid = a_props[0]["id"]
    assert agent_client.post(f"/api/copilot/proposals/{a_pid}/approve", headers=B).status_code == 404
    assert agent_client.post(f"/api/copilot/proposals/{a_pid}/reject", headers=B).status_code == 404
    assert agent_client.get("/api/policies/PERSON", headers=A).json()["action"] == "faker"
    assert agent_client.get("/api/copilot/proposals", headers=A).json()[0]["status"] == "proposed"
    # The query stub reports unavailable instead of falling back to an unscoped table read.
    assert agent_client.post("/api/insights/query", json={"hours": 24},
                             headers=A).status_code == 503
