"""Policy copilot routes (F4) — mounted only when CLOUD_COPILOT_ENABLED is on.

Every route requires the admin API key (`require_org`); an enrollment or endpoint token is not
accepted. The organization always comes from the key, never from the body or query string, so a
proposal list is tenant-isolated by construction.

The scaffold never creates a proposal and never calls a model. `POST /propose` validates the
request, checks that the entity type belongs to the caller, then reports the agent unavailable
(503). F4 replaces the final step with the real `CopilotAgent.propose` result.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_serializer

from app.agents import AgentUnavailable, CopilotAgent, ProposePolicyChangeInput
from app.auth import require_org
from app.db import CopilotProposal, Organization, Policy, get_db
from app.timeutils import utc_z

router = APIRouter(prefix="/api/copilot", tags=["copilot"])


class AgentStatus(BaseModel):
    feature: str
    enabled: bool
    available: bool
    implemented: bool
    reason: Optional[str]
    tools: list[str]


class ProposalResponse(BaseModel):
    id: int
    org_id: int
    entity_type: str
    current_action: Optional[str]
    proposed_action: str
    status: str
    created_at: datetime

    @field_serializer("created_at")
    def _utc(self, value: datetime) -> str:
        return utc_z(value)


def _status() -> AgentStatus:
    agent = CopilotAgent()
    if not agent.available:
        reason = "missing_api_key"
    else:
        reason = "not_implemented"
    return AgentStatus(
        feature="copilot",
        enabled=True,          # the router only exists when the flag is on
        available=agent.available,
        implemented=False,     # F4 flips this when the agent loop lands
        reason=reason,
        tools=[tool.name for tool in agent.tools],
    )


@router.get("/status", response_model=AgentStatus)
def copilot_status(org: Organization = Depends(require_org)):
    """Report whether the copilot is configured. Never returns the API key."""
    return _status()


@router.get("/proposals", response_model=list[ProposalResponse])
def list_proposals(limit: int = Query(100, ge=1, le=1000),
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """List this organization's proposals, newest first."""
    return (db.query(CopilotProposal)
            .filter(CopilotProposal.org_id == org.id)
            .order_by(CopilotProposal.id.desc())
            .limit(limit)
            .all())


@router.post("/propose")
def propose_change(body: ProposePolicyChangeInput,
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """Ask the copilot for a policy proposal.

    The entity type must already belong to the caller (404 otherwise, which also avoids
    confirming another tenant's entity types). The scaffold reports 503 and writes nothing;
    a proposal is only stored once F4 implements the agent.
    """
    policy = (db.query(Policy)
              .filter(Policy.org_id == org.id, Policy.entity_type == body.entity_type)
              .first())
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")

    try:
        CopilotAgent().propose(body)
    except AgentUnavailable as exc:
        # `exc.args[0]` is a fixed reason code (copilot_disabled / CopilotNotImplemented).
        raise HTTPException(status_code=503,
                            detail=f"copilot unavailable: {exc.args[0]}") from None
    # F4 replaces the scaffold path above; reaching here means the agent returned a proposal.
    raise HTTPException(status_code=501, detail="copilot proposal persistence is not implemented")


__all__ = ["router"]
