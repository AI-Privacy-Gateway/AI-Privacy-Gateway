"""Typed tool schemas shared by the policy copilot (F4) and audit insights (F5).

This module defines the contract only: names, descriptions, and strict Pydantic input models.
It makes no API calls and imports no model SDK. The Anthropic client is constructed lazily in
`copilot.py` / `audit_insights.py`, and only when `ANTHROPIC_API_KEY` is set.

Every input model forbids extra fields. That is deliberate: a free-form `rationale`, `prompt`
or `text` field would give an agent a place to carry user content into the cloud, which the
metadata-only rule forbids. The tool result shapes are also metadata only (labels, actions,
counts, timestamps), never entity values.

Tool names are stable identifiers; feature tracks may add tools but must not rename these
without updating the schemas and the tests.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal, Type

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Action = Literal["faker", "redact", "keep", "block"]
EventType = Literal["mask", "detect", "file", "fail_closed", "demask"]
EntityType = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True,
                      pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$"),
]


class _ToolInput(BaseModel):
    """Base for every tool input: no extra fields, ever."""

    model_config = ConfigDict(extra="forbid")


class ListPoliciesInput(_ToolInput):
    """List the caller's policies, optionally filtered by action."""

    action: Action | None = None


class ProposePolicyChangeInput(_ToolInput):
    """Propose changing one entity type's action. The proposal is not applied automatically."""

    entity_type: EntityType
    proposed_action: Action


class SimulatePolicyChangeInput(_ToolInput):
    """Re-run the caller's policy against synthetic eval cases without changing anything."""

    entity_type: EntityType
    proposed_action: Action
    case_set: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")] = "default"


class QueryAuditMetadataInput(_ToolInput):
    """Read aggregate audit metadata for a time window. Never returns event content."""

    hours: Annotated[int, Field(ge=1, le=720)] = 24
    event_type: EventType | None = None
    entity_type: EntityType | None = None


class SummarizeWeekInput(_ToolInput):
    """Build a weekly summary from aggregate metadata for the week starting on `week_start`."""

    week_start: date


class ListAnomaliesInput(_ToolInput):
    """List scored anomaly windows for the caller's organization."""

    hours: Annotated[int, Field(ge=1, le=720)] = 168


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One tool as the model sees it. `read_only` is enforced by the feature track, not here."""

    name: str
    description: str
    input_model: Type[BaseModel]
    read_only: bool

    def input_schema(self) -> dict:
        """JSON Schema for the tool input. Strict by construction (extra fields rejected)."""
        return self.input_model.model_json_schema()

    def to_anthropic(self) -> dict:
        """The shape `client.messages.create(tools=[...])` expects. No API call is made."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema(),
        }


COPILOT_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="list_policies",
        description="List the organization's entity-type policies, optionally by action.",
        input_model=ListPoliciesInput,
        read_only=True,
    ),
    ToolSpec(
        name="simulate_policy_change",
        description="Simulate one policy change against synthetic cases; changes nothing.",
        input_model=SimulatePolicyChangeInput,
        read_only=True,
    ),
    ToolSpec(
        name="propose_policy_change",
        description="Record a proposed action change for an admin to review. Does not apply it.",
        input_model=ProposePolicyChangeInput,
        read_only=False,
    ),
)

INSIGHTS_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="query_audit_metadata",
        description="Read aggregate audit counts for a time window. Metadata only.",
        input_model=QueryAuditMetadataInput,
        read_only=True,
    ),
    ToolSpec(
        name="summarize_week",
        description="Summarize one week of aggregate audit metadata.",
        input_model=SummarizeWeekInput,
        read_only=True,
    ),
    ToolSpec(
        name="list_anomalies",
        description="List scored anomaly windows for this organization.",
        input_model=ListAnomaliesInput,
        read_only=True,
    ),
)

TOOLS: tuple[ToolSpec, ...] = COPILOT_TOOLS + INSIGHTS_TOOLS
TOOLS_BY_NAME: dict[str, ToolSpec] = {tool.name: tool for tool in TOOLS}

if len(TOOLS_BY_NAME) != len(TOOLS):  # a duplicate name would silently shadow a tool
    raise RuntimeError("duplicate agent tool name")


__all__ = [
    "Action",
    "COPILOT_TOOLS",
    "EntityType",
    "EventType",
    "INSIGHTS_TOOLS",
    "ListAnomaliesInput",
    "ListPoliciesInput",
    "ProposePolicyChangeInput",
    "QueryAuditMetadataInput",
    "SimulatePolicyChangeInput",
    "SummarizeWeekInput",
    "TOOLS",
    "TOOLS_BY_NAME",
    "ToolSpec",
]
