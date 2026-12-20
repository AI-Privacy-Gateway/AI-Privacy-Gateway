"""Policy Copilot (F4) end-to-end tests: tool loop, guards, approval, deny terms, isolation."""
from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest

from app.db import CopilotProposal, get_session, init_db
from app.llm import LLMRouter, ProviderConfig


def _mock_router(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LLMRouter([ProviderConfig("groq", "https://groq.test/v1", "k-test", "m-test")], client=client)


def _ok(content=None, tool_calls=None):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return httpx.Response(200, json={"choices": [{"message": msg}]})


def test_chat_tool_loop_simulates_proposes_and_requires_approval(agent_client, A, monkeypatch):
    step = {"n": 0}

    def handler(req):
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[
                {"id": "t1", "type": "function",
                 "function": {"name": "simulate_policy",
                              "arguments": json.dumps({"changes": [{"entity_type": "URL", "action": "redact"}]})}},
            ])
        if step["n"] == 2:
            return _ok(tool_calls=[
                {"id": "t2", "type": "function",
                 "function": {"name": "propose_policy",
                              "arguments": json.dumps({"changes": [{"entity_type": "URL", "action": "redact"}]})}},
            ])
        return _ok("Proposed setting URL to redact (1 case affected). Approve to apply.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))

    r = agent_client.post("/api/copilot/chat", json={"message": "Redact all URLs"}, headers=A)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["provider"] == "groq"
    assert data["proposal"]["status"] == "proposed"
    assert data["proposal"]["changes"] == [{"entity_type": "URL", "current_action": "keep", "proposed_action": "redact"}]
    assert data["proposal"]["simulation"]["newly_redacted"] == 1

    # Policy has NOT been applied yet (approval cannot be skipped).
    assert agent_client.get("/api/policies/URL", headers=A).json()["action"] == "keep"

    # Admin approves -> policy updates, history recorded, double-approve rejected.
    pid = data["proposal"]["id"]
    app = agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A)
    assert app.status_code == 200
    assert app.json()["status"] == "applied"
    assert agent_client.get("/api/policies/URL", headers=A).json()["action"] == "redact"

    hist = agent_client.get("/api/policies/history", headers=A).json()
    assert any(h["entity_type"] == "URL" and h["new_action"] == "redact" for h in hist)

    assert agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A).status_code == 409


def test_deny_terms_use_placeholders_and_never_reach_llm(agent_client, A, monkeypatch):
    seen_payloads = []
    step = {"n": 0}

    def handler(req):
        seen_payloads.append(req.content.decode())
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "propose_deny_terms",
                             "arguments": json.dumps({"operation": "add", "term_placeholders": ["{TERM_1}"]})},
            }])
        return _ok("Prepared deny-term proposal.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))

    r = agent_client.post("/api/copilot/chat",
                          json={"message": 'Redact the word "Project Nebula"'},
                          headers=A)
    assert r.status_code == 200, r.text
    assert all("Project Nebula" not in p for p in seen_payloads)
    assert any("{TERM_1}" in p for p in seen_payloads)

    pid = r.json()["proposal"]["id"]
    assert agent_client.get("/api/tenant-config", headers=A).json()["deny_terms"] == []

    app = agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A)
    assert app.status_code == 200
    assert agent_client.get("/api/tenant-config", headers=A).json()["deny_terms"] == ["Project Nebula"]


def test_internal_domains_use_placeholders_and_apply_on_approve(agent_client, A, monkeypatch):
    seen_payloads = []
    step = {"n": 0}

    def handler(req):
        seen_payloads.append(req.content.decode())
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "propose_internal_domains",
                             "arguments": json.dumps({"operation": "add", "domain_placeholders": ["{TERM_1}"]})},
            }])
        return _ok("Prepared internal-domain proposal.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))

    r = agent_client.post("/api/copilot/chat",
                          json={"message": 'Add internal domain "www.xx.com"'},
                          headers=A)
    assert r.status_code == 200, r.text
    assert all("www.xx.com" not in p for p in seen_payloads)
    assert any("{TERM_1}" in p for p in seen_payloads)
    assert r.json()["proposal"]["internal_domains"] == {
        "kind": "internal_domains",
        "operation": "add",
        "domains": ["www.xx.com"],
        "expected_version": 0,
    }

    pid = r.json()["proposal"]["id"]
    assert agent_client.get("/api/tenant-config", headers=A).json()["tenant_domains"] == []

    app = agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A)
    assert app.status_code == 200
    assert agent_client.get("/api/tenant-config", headers=A).json()["tenant_domains"] == ["www.xx.com"]


def test_copilot_can_propose_and_create_new_custom_policy_label(agent_client, A, monkeypatch):
    step = {"n": 0}

    def handler(req):
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "propose_policy",
                             "arguments": json.dumps({"changes": [{"entity_type": "SALARY", "action": "redact"}]})},
            }])
        return _ok("Proposed creating SALARY -> redact.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat", json={"message": "Create a policy for SALARY set to redact"}, headers=A)
    assert r.status_code == 200, r.text
    pid = r.json()["proposal"]["id"]
    assert agent_client.get("/api/policies/SALARY", headers=A).status_code == 404

    assert agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A).status_code == 200
    assert agent_client.get("/api/policies/SALARY", headers=A).json()["action"] == "redact"


def test_semantic_label_proposal_updates_custom_labels_and_policy_on_approve(agent_client, A, monkeypatch):
    step = {"n": 0}

    def handler(req):
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "propose_semantic_label",
                             "arguments": json.dumps({
                                 "operation": "add",
                                 "label": "SALARY",
                                 "description": "{TERM_1}",
                                 "action": "redact",
                             })},
            }])
        return _ok("Proposed semantic AI label SALARY -> redact.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat",
                          json={"message": 'Add semantic label SALARY: "Employee salary, pay rate, or compensation" set to redact'},
                          headers=A)
    assert r.status_code == 200, r.text
    pid = r.json()["proposal"]["id"]
    assert r.json()["proposal"]["semantic_label"]["label"] == "SALARY"
    assert agent_client.get("/api/tenant-config", headers=A).json()["custom_labels"] == {}

    app = agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A)
    assert app.status_code == 200
    assert agent_client.get("/api/tenant-config", headers=A).json()["custom_labels"] == {
        "SALARY": "Employee salary, pay rate, or compensation"
    }
    assert agent_client.get("/api/policies/SALARY", headers=A).json()["action"] == "redact"

    # Removing 'salary' label aliases 'salary' to CUSTOM_LABEL_1 so the custom label name never reaches the LLM.
    step["n"] = 0
    seen_remove_payloads = []

    def remove_handler(req):
        seen_remove_payloads.append(req.content.decode())
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t2", "type": "function",
                "function": {"name": "propose_semantic_label",
                             "arguments": json.dumps({"operation": "remove", "label": "CUSTOM_LABEL_1"})},
            }])
        return _ok("Proposed removing semantic label CUSTOM_LABEL_1.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(remove_handler))
    r2 = agent_client.post("/api/copilot/chat", json={"message": "remove 'salary' label"}, headers=A)
    assert r2.status_code == 200, r2.text
    assert all("SALARY" not in p.upper() for p in seen_remove_payloads)
    assert any("CUSTOM_LABEL_1" in p for p in seen_remove_payloads)
    pid2 = r2.json()["proposal"]["id"]
    assert agent_client.post(f"/api/copilot/proposals/{pid2}/approve", headers=A).status_code == 200
    assert agent_client.get("/api/tenant-config", headers=A).json()["custom_labels"] == {}
    assert agent_client.get("/api/policies/SALARY", headers=A).status_code == 404


def test_custom_policy_labels_are_aliased_and_never_transmitted_to_llm(agent_client, A, monkeypatch):
    # Create an org-specific confidential custom policy label
    assert agent_client.post("/api/policies",
                             json={"entity_type": "ACME_MERGER_CODE", "action": "redact"},
                             headers=A).status_code == 201

    seen_payloads = []
    step = {"n": 0}

    def handler(req):
        seen_payloads.append(req.content.decode())
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{"id": "t1", "type": "function",
                                    "function": {"name": "get_active_policy", "arguments": "{}"}}])
        if step["n"] == 2:
            return _ok(tool_calls=[{
                "id": "t2", "type": "function",
                "function": {"name": "propose_policy",
                             "arguments": json.dumps({"changes": [{"entity_type": "CUSTOM_LABEL_1", "action": "block"}]})},
            }])
        return _ok("Proposed updating CUSTOM_LABEL_1 to block.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat",
                          json={"message": "Change ACME_MERGER_CODE to block"},
                          headers=A)
    assert r.status_code == 200, r.text
    assert all("ACME_MERGER_CODE" not in p for p in seen_payloads)
    assert any("CUSTOM_LABEL_1" in p for p in seen_payloads)

    pid = r.json()["proposal"]["id"]
    assert agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A).status_code == 200
    assert agent_client.get("/api/policies/ACME_MERGER_CODE", headers=A).json()["action"] == "block"


def test_unquoted_secrets_and_org_deny_terms_are_protected(agent_client, A, monkeypatch):
    assert agent_client.put("/api/tenant-config",
                            json={"deny_terms": ["Project Falcon"], "tenant_domains": ["corp.acme.com"]},
                            headers=A).status_code == 200

    seen_payloads = []

    def handler(req):
        seen_payloads.append(req.content.decode())
        return _ok("OK")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))

    # Unquoted existing org deny term -> refused before LLM
    r1 = agent_client.post("/api/copilot/chat", json={"message": "Block Project Falcon everywhere"}, headers=A)
    assert r1.status_code == 400 and r1.json()["detail"] == "input_contains_confidential_terms"

    # Unquoted business-confidential cue -> refused before LLM
    r2 = agent_client.post("/api/copilot/chat",
                           json={"message": "Mask our unreleased acquisition details"},
                           headers=A)
    assert r2.status_code == 400 and r2.json()["detail"] == "input_contains_confidential_terms"
    assert seen_payloads == []

    # Unquoted URL with secret path -> completely tokenized to {TERM_1}, never sent raw to LLM
    r3 = agent_client.post("/api/copilot/chat",
                           json={"message": "Add internal domain https://www.xx.com/secret-path"},
                           headers=A)
    assert r3.status_code == 200
    assert all("www.xx.com" not in p and "secret-path" not in p for p in seen_payloads)
    assert any("{TERM_1}" in p for p in seen_payloads)


def test_centralized_outbound_validator_blocks_subsequent_turn_leak(agent_client, A, monkeypatch):
    seen_turns = {"n": 0}

    def handler(req):
        seen_turns["n"] += 1
        # Turn 1: model echoes a raw SSN in its assistant tool_calls argument; turn 2 must be blocked before HTTP!
        return _ok(tool_calls=[{
            "id": "t1", "type": "function",
            "function": {"name": "list_labels", "arguments": json.dumps({"category": "123-45-6789"})},
        }])

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat", json={"message": "List all labels"}, headers=A)
    assert r.status_code == 400
    assert r.json()["detail"] == "outbound_privacy_violation"
    assert seen_turns["n"] == 1   # Turn 2 never transmitted!


def test_chat_refuses_pii_in_admin_message(agent_client, A, monkeypatch):
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return _ok("should not run")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat",
                          json={"message": "Block SSN 123-45-6789 please"},
                          headers=A)
    assert r.status_code == 400
    assert r.json()["detail"] == "input_contains_pii"
    assert called["n"] == 0


def test_critical_secret_keep_rejected_at_propose_and_approve(agent_client, A, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    r = agent_client.post("/api/copilot/propose",
                          json={"entity_type": "CREDIT_CARD", "proposed_action": "keep"},
                          headers=A)
    assert r.status_code == 400

    # Even if a tampered row existed in DB, approve re-enforces the guard.
    s = get_session(init_db())
    try:
        bad = CopilotProposal(org_id=1, entity_type="CREDIT_CARD", current_action="redact",
                              proposed_action="keep", status="proposed")
        s.add(bad)
        s.commit()
        bad_id = bad.id
    finally:
        s.close()

    res = agent_client.post(f"/api/copilot/proposals/{bad_id}/approve", headers=A)
    assert res.status_code == 400
    assert agent_client.get("/api/policies/CREDIT_CARD", headers=A).json()["action"] == "redact"


def test_reject_stale_and_expired_proposals(agent_client, A, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    p1 = agent_client.post("/api/copilot/propose",
                           json={"entity_type": "URL", "proposed_action": "redact"}, headers=A).json()
    rej = agent_client.post(f"/api/copilot/proposals/{p1['id']}/reject", headers=A)
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    assert agent_client.post(f"/api/copilot/proposals/{p1['id']}/approve", headers=A).status_code == 409

    # Stale check: propose URL->redact while keep, manually change URL->faker, then approve -> 409
    p2 = agent_client.post("/api/copilot/propose",
                           json={"entity_type": "URL", "proposed_action": "redact"}, headers=A).json()
    url_row = agent_client.get("/api/policies/URL", headers=A).json()
    assert agent_client.put(f"/api/policies/{url_row['id']}", json={"action": "faker"}, headers=A).status_code == 200
    assert agent_client.post(f"/api/copilot/proposals/{p2['id']}/approve", headers=A).status_code == 409

    # Expired check
    p3 = agent_client.post("/api/copilot/propose",
                           json={"entity_type": "URL", "proposed_action": "redact"}, headers=A).json()
    s = get_session(init_db())
    try:
        row = s.get(CopilotProposal, p3["id"])
        row.created_at = row.created_at - timedelta(hours=48)
        s.commit()
    finally:
        s.close()
    assert agent_client.post(f"/api/copilot/proposals/{p3['id']}/approve", headers=A).status_code == 409


def test_copilot_proposals_are_tenant_isolated(agent_client, A, B, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    p = agent_client.post("/api/copilot/propose",
                          json={"entity_type": "URL", "proposed_action": "redact"}, headers=A).json()
    pid = p["id"]
    assert agent_client.get("/api/copilot/proposals", headers=B).json() == []
    assert agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=B).status_code == 404
    assert agent_client.post(f"/api/copilot/proposals/{pid}/reject", headers=B).status_code == 404


def test_tenant_config_staleness_returns_409_on_approve(agent_client, A, monkeypatch):
    step = {"n": 0}

    def handler(req):
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "propose_internal_domains",
                             "arguments": json.dumps({"operation": "add", "domain_placeholders": ["{TERM_1}"]})},
            }])
        return _ok("Proposed.")

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat", json={"message": 'Add internal domain "corp.example.com"'}, headers=A)
    assert r.status_code == 200
    pid = r.json()["proposal"]["id"]

    # Another admin modifies tenant_config before approval -> version bumps
    assert agent_client.put("/api/tenant-config", json={"tenant_domains": ["other.example.com"]}, headers=A).status_code == 200

    res = agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A)
    assert res.status_code == 409
    assert agent_client.get("/api/tenant-config", headers=A).json()["tenant_domains"] == ["other.example.com"]


def test_atomic_approval_rolls_back_on_audit_failure(agent_client, A, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    p = agent_client.post("/api/copilot/propose",
                          json={"entity_type": "URL", "proposed_action": "redact"}, headers=A).json()
    pid = p["id"]
    before_action = agent_client.get("/api/policies/URL", headers=A).json()["action"]

    def boom(*args, **kwargs):
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr("app.services.policy_apply.log_admin_action", boom)
    try:
        res = agent_client.post(f"/api/copilot/proposals/{pid}/approve", headers=A)
        assert res.status_code == 500
    except RuntimeError:
        pass

    assert agent_client.get("/api/policies/URL", headers=A).json()["action"] == before_action
    proposals = agent_client.get("/api/copilot/proposals", headers=A).json()
    assert next(x for x in proposals if x["id"] == pid)["status"] == "proposed"


def test_partial_completion_preserves_created_proposal(agent_client, A, monkeypatch):
    import httpx
    step = {"n": 0}

    def handler(req):
        step["n"] += 1
        if step["n"] == 1:
            return _ok(tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "propose_deny_terms",
                             "arguments": json.dumps({"operation": "add", "term_placeholders": ["{TERM_1}"]})},
            }])
        return httpx.Response(503, json={"error": "down"})

    monkeypatch.setattr("app.api.copilot.get_llm_router", lambda: _mock_router(handler))
    r = agent_client.post("/api/copilot/chat", json={"message": 'Mask "Project Atlas"'}, headers=A)
    assert r.status_code == 200
    body = r.json()
    assert body["partial"] is True
    assert body["proposal"] is not None
    assert len(body["proposals"]) == 1


def test_simulation_reports_entity_level_exposure_even_when_case_outcome_unchanged():
    from app.services.simulation import simulate_policy_changes
    sim = simulate_policy_changes({"PHONE_NUMBER": "keep"})
    d = sim.to_dict()
    assert d["entity_changed"] >= 1
    assert d["entity_newly_kept"] >= 1
    assert "entity_newly_exposed" in d
