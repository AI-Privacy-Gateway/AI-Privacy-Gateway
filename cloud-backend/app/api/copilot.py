"""Policy copilot routes (F4) — mounted only when CLOUD_COPILOT_ENABLED is on.

Every route requires the admin API key (`require_org`); enrollment and endpoint tokens are
rejected. The organization comes strictly from the key, so proposals are tenant-isolated.
Proposals can only be applied by an explicit admin call to POST /proposals/{id}/approve.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.agents import AgentInputRejected, AgentUnavailable, CopilotAgent, ProposePolicyChangeInput
from app.auth import require_org
from app.db import CopilotProposal, Organization, Policy, TenantConfig, get_db, log_admin_action
from app.llm import LLMRouter, providers_from_env
from app.services.policy_apply import (
    PolicyConflictError,
    PolicyValidationError,
    PolicyWriteError,
    apply_policy_batch,
    delete_policy_row,
    guard_critical_secret,
)
from app.timeutils import utc_z, utcnow

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

_router_sig: Optional[tuple] = None
_router_inst: Optional[LLMRouter] = None


def get_llm_router() -> LLMRouter:
    """Share cooldown state across requests while rebuilding automatically if env config changes."""
    global _router_sig, _router_inst
    provs = providers_from_env()
    sig = tuple((p.name, p.api_key, p.model) for p in provs)
    if _router_inst is None or sig != _router_sig:
        _router_inst = LLMRouter(provs)
        _router_sig = sig
    return _router_inst


def _proposal_ttl_hours() -> int:
    try:
        return max(1, int(os.environ.get("COPILOT_PROPOSAL_TTL_H", "24")))
    except ValueError:
        return 24


class AgentStatus(BaseModel):
    feature: str
    enabled: bool
    available: bool
    implemented: bool
    reason: Optional[str]
    tools: list[str]
    providers: list[dict[str, Any]] = Field(default_factory=list)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=2000)


class ProposalResponse(BaseModel):
    id: int
    org_id: int
    entity_type: str
    current_action: Optional[str]
    proposed_action: str
    changes: list[dict[str, Any]] = Field(default_factory=list)
    simulation: Optional[dict[str, Any]] = None
    deny_terms: Optional[dict[str, Any]] = None
    internal_domains: Optional[dict[str, Any]] = None
    semantic_label: Optional[dict[str, Any]] = None
    provider: Optional[str] = None
    status: str
    created_at: datetime
    decided_at: Optional[datetime] = None

    @field_serializer("created_at", "decided_at")
    def _utc(self, value: Optional[datetime]) -> Optional[str]:
        return utc_z(value) if value is not None else None


class ChatResponse(BaseModel):
    reply: str
    provider: str
    model: str
    proposal: Optional[ProposalResponse] = None
    proposals: list[ProposalResponse] = Field(default_factory=list)
    partial: bool = False


def _serialize_proposal(p: CopilotProposal) -> ProposalResponse:
    changes = json.loads(p.changes_json) if p.changes_json else [{
        "entity_type": p.entity_type,
        "current_action": p.current_action,
        "proposed_action": p.proposed_action,
    }]
    simulation = json.loads(p.simulation_json) if p.simulation_json else None
    raw_tenant = json.loads(p.deny_terms_json) if p.deny_terms_json else None
    kind = raw_tenant.get("kind") if raw_tenant else None
    deny_terms = raw_tenant if (raw_tenant and kind not in ("internal_domains", "semantic_label")) else None
    internal_domains = raw_tenant if kind == "internal_domains" else None
    semantic_label = raw_tenant if kind == "semantic_label" else None
    return ProposalResponse(
        id=p.id,
        org_id=p.org_id,
        entity_type=p.entity_type,
        current_action=p.current_action,
        proposed_action=p.proposed_action,
        changes=changes,
        simulation=simulation,
        deny_terms=deny_terms,
        internal_domains=internal_domains,
        semantic_label=semantic_label,
        provider=p.provider,
        status=p.status,
        created_at=p.created_at,
        decided_at=p.decided_at,
    )


def _claim_proposal(db, org: Organization, proposal_id: int, target_status: str) -> CopilotProposal:
    """Atomically lock and transition a pending proposal from 'proposed' to `target_status`.

    Uses SELECT ... FOR UPDATE (row-level lock on PostgreSQL) plus a conditional UPDATE
    WHERE status = 'proposed' so concurrent approve/reject calls can never both succeed.
    """
    p = (
        db.query(CopilotProposal)
        .filter(CopilotProposal.id == proposal_id, CopilotProposal.org_id == org.id)
        .with_for_update()
        .first()
    )
    if p is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if p.status != "proposed":
        raise HTTPException(status_code=409, detail=f"Proposal is already {p.status}")

    now = utcnow()
    if now - p.created_at > timedelta(hours=_proposal_ttl_hours()):
        db.query(CopilotProposal).filter(
            CopilotProposal.id == proposal_id,
            CopilotProposal.org_id == org.id,
            CopilotProposal.status == "proposed",
        ).update({"status": "expired", "decided_at": now}, synchronize_session=False)
        db.commit()
        raise HTTPException(status_code=409, detail="Proposal expired")

    updated = (
        db.query(CopilotProposal)
        .filter(
            CopilotProposal.id == proposal_id,
            CopilotProposal.org_id == org.id,
            CopilotProposal.status == "proposed",
        )
        .update({"status": target_status, "decided_at": now}, synchronize_session=False)
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Proposal already processed")
    return p


@router.get("/status", response_model=AgentStatus)
def copilot_status(org: Organization = Depends(require_org)):
    """Report whether the copilot is configured and per-provider health. Never returns API keys."""
    agent = CopilotAgent(router=get_llm_router())
    return AgentStatus(
        feature="copilot",
        enabled=True,
        available=agent.available,
        implemented=True,
        reason=None if agent.available else "missing_api_key",
        tools=[tool.name for tool in agent.tools],
        providers=agent.provider_status(),
    )


@router.get("/proposals", response_model=list[ProposalResponse])
def list_proposals(limit: int = Query(100, ge=1, le=1000),
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """List this organization's proposals, newest first."""
    rows = (db.query(CopilotProposal)
            .filter(CopilotProposal.org_id == org.id)
            .order_by(CopilotProposal.id.desc())
            .limit(limit)
            .all())
    return [_serialize_proposal(r) for r in rows]


@router.post("/propose", response_model=ProposalResponse, status_code=201)
def propose_change(body: ProposePolicyChangeInput,
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """Create a simulated policy proposal directly for an entity type."""
    policy = (db.query(Policy)
              .filter(Policy.org_id == org.id, Policy.entity_type == body.entity_type)
              .first())
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")

    agent = CopilotAgent(router=get_llm_router())
    try:
        proposal = agent.propose(body, db=db, org=org)
    except AgentInputRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except AgentUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"copilot unavailable: {exc.args[0]}") from None
    return _serialize_proposal(proposal)


@router.post("/chat", response_model=ChatResponse)
def copilot_chat(body: ChatRequest, org: Organization = Depends(require_org), db=Depends(get_db)):
    """Run the Copilot tool-use loop on metadata only; returns reply and optional proposal."""
    agent = CopilotAgent(router=get_llm_router())
    try:
        result = agent.chat(body.message, db=db, org=org)
    except AgentInputRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except AgentUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"copilot unavailable: {exc.args[0]}") from None
    log_admin_action(db, org, "copilot.chat", f"provider={result.provider} proposal={result.proposal.id if result.proposal else 'none'}")
    db.commit()
    return ChatResponse(
        reply=result.reply,
        provider=result.provider,
        model=result.model,
        proposal=_serialize_proposal(result.proposal) if result.proposal else None,
        proposals=[_serialize_proposal(p) for p in result.proposals],
        partial=result.partial,
    )


@router.post("/proposals/{proposal_id}/approve", response_model=ProposalResponse)
def approve_proposal(proposal_id: int, org: Organization = Depends(require_org), db=Depends(get_db)):
    """Explicit admin approval: transaction-safe claim, validates, checks staleness/TTL, and applies."""
    proposal = _claim_proposal(db, org, proposal_id, "applied")

    if proposal.deny_terms_json:
        spec = json.loads(proposal.deny_terms_json)
        op = spec.get("operation")
        kind = spec.get("kind", "deny_terms")
        tc_q = db.query(TenantConfig).filter(TenantConfig.org_id == org.id)
        if db.bind is not None and db.bind.dialect.name != "sqlite":
            tc_q = tc_q.with_for_update()
        row = tc_q.first()
        live_version = row.version if row is not None else 0
        expected_version = spec.get("expected_version")
        if expected_version is not None and live_version != expected_version:
            db.rollback()
            raise HTTPException(status_code=409, detail="Tenant configuration changed since proposal")
        if row is None:
            row = TenantConfig(org_id=org.id, version=1)
            db.add(row)
        else:
            row.version += 1
        if kind == "semantic_label":
            lbl = spec["label"]
            desc = spec["description"]
            act = spec.get("action")
            labels_map: dict[str, str] = json.loads(row.custom_labels or "{}")
            was_custom = lbl in labels_map
            if op == "add":
                labels_map[lbl] = desc
            elif op == "remove":
                labels_map.pop(lbl, None)
            row.custom_labels = json.dumps(labels_map)
            if op == "add" and act:
                try:
                    guard_critical_secret(lbl, act)
                    apply_policy_batch(db, org, [(lbl, act)], audit_action="copilot.approve_semantic_label", commit=False)
                except PolicyWriteError as exc:
                    db.rollback()
                    raise HTTPException(status_code=400, detail=str(exc)) from None
            elif op == "remove" and was_custom:
                pol = db.query(Policy).filter(Policy.org_id == org.id, Policy.entity_type == lbl).first()
                if pol is not None and not pol.is_default:
                    delete_policy_row(db, org, pol.id, commit=False)
            log_admin_action(db, org, "copilot.approve_semantic_label", f"proposal:{proposal.id} {lbl} op={op}")
        elif kind == "internal_domains":
            items = spec.get("domains") or []
            current_items: list[str] = json.loads(row.tenant_domains or "[]")
            lower_set = {d.lower() for d in current_items}
            if op == "add":
                for d in items:
                    if d.lower() not in lower_set:
                        current_items.append(d)
                        lower_set.add(d.lower())
            elif op == "remove":
                rm = {d.lower() for d in items}
                current_items = [d for d in current_items if d.lower() not in rm]
            row.tenant_domains = json.dumps(current_items)
            log_admin_action(db, org, "copilot.approve_internal_domains", f"proposal:{proposal.id} op={op} count={len(items)}")
        else:
            terms = spec.get("terms") or []
            current_terms: list[str] = json.loads(row.deny_terms or "[]")
            lower_set = {t.lower() for t in current_terms}
            if op == "add":
                for t in terms:
                    if t.lower() not in lower_set:
                        current_terms.append(t)
                        lower_set.add(t.lower())
            elif op == "remove":
                rm = {t.lower() for t in terms}
                current_terms = [t for t in current_terms if t.lower() not in rm]
            row.deny_terms = json.dumps(current_terms)
            log_admin_action(db, org, "copilot.approve_deny_terms", f"proposal:{proposal.id} op={op} count={len(terms)}")
    else:
        raw_changes = json.loads(proposal.changes_json) if proposal.changes_json else [{
            "entity_type": proposal.entity_type,
            "current_action": proposal.current_action,
            "proposed_action": proposal.proposed_action,
        }]
        pairs = [(c["entity_type"], c["proposed_action"]) for c in raw_changes]
        expected = {c["entity_type"]: c.get("current_action") for c in raw_changes}
        try:
            for label, action in pairs:
                guard_critical_secret(label, action)
            apply_policy_batch(db, org, pairs, expected_current=expected, audit_action="copilot.approve", commit=False)
        except PolicyConflictError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except (PolicyValidationError, PolicyWriteError) as exc:
            db.rollback()
            raise HTTPException(status_code=400, detail=str(exc)) from None

    db.commit()
    db.refresh(proposal)
    return _serialize_proposal(proposal)


@router.post("/proposals/{proposal_id}/reject", response_model=ProposalResponse)
def reject_proposal(proposal_id: int, org: Organization = Depends(require_org), db=Depends(get_db)):
    """Reject a pending proposal atomically without touching any policy."""
    proposal = _claim_proposal(db, org, proposal_id, "rejected")
    log_admin_action(db, org, "copilot.reject", f"proposal:{proposal.id}")
    db.commit()
    db.refresh(proposal)
    return _serialize_proposal(proposal)


__all__ = ["get_llm_router", "router"]
