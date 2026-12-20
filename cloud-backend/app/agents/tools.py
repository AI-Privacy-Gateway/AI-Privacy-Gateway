"""Typed tool schemas shared by the policy copilot (F4) and audit insights (F5).

Every input model forbids extra fields (`extra="forbid"`). A free-form `rationale`, `prompt`
or `text` field would give an agent a place to carry user content into the cloud, which the
metadata-only rule forbids. `apply_policy` is intentionally NOT a model tool: proposals are
only applied when an admin explicitly hits the approve endpoint.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Action = Literal["faker", "redact", "keep", "block"]
EventType = Literal["mask", "detect", "file", "fail_closed", "demask"]
EntityType = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True,
                      pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$"),
]
CaseSet = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
Placeholder = Annotated[str, StringConstraints(pattern=r"^\{TERM_[1-9][0-9]{0,2}\}$")]


class _ToolInput(BaseModel):
    """Base for every tool input: no extra fields, ever."""

    model_config = ConfigDict(extra="forbid")


class ListPoliciesInput(_ToolInput):
    """List the caller's active policies, optionally filtered by action."""

    action: Action | None = None


class ListLabelsInput(_ToolInput):
    """List all canonical entity labels, their risk levels, and which are immutable-critical."""

    category: str | None = None


class PolicyChangeItem(_ToolInput):
    """One entity_type -> action change."""

    entity_type: EntityType
    action: Action


class ProposePolicyInput(_ToolInput):
    """Record one or more proposed policy changes for admin review. Does not apply them."""

    changes: list[PolicyChangeItem] = Field(min_length=1, max_length=20)


class SimulatePolicyInput(_ToolInput):
    """Re-run candidate policy changes against synthetic eval cases without changing anything."""

    changes: list[PolicyChangeItem] = Field(min_length=1, max_length=20)
    case_set: CaseSet = "default"


class ProposeDenyTermsInput(_ToolInput):
    """Propose adding or removing tenant deny-term placeholders (e.g. {TERM_1}) for admin review."""

    operation: Literal["add", "remove"]
    term_placeholders: list[Placeholder] = Field(min_length=1, max_length=20)


class ProposeInternalDomainsInput(_ToolInput):
    """Propose adding or removing internal domain placeholders (e.g. {TERM_1}) for admin review."""

    operation: Literal["add", "remove"]
    domain_placeholders: list[Placeholder] = Field(min_length=1, max_length=20)


class ProposeSemanticLabelInput(_ToolInput):
    """Propose adding or removing a zero-shot GLiNER2 semantic label with a natural-language description."""

    operation: Literal["add", "remove"] = "add"
    label: EntityType
    description: str = Field(default="", max_length=200)
    action: Action | None = None


class ProposePolicyChangeInput(_ToolInput):
    """Single-change input used by POST /api/copilot/propose."""

    entity_type: EntityType
    proposed_action: Action


class SimulatePolicyChangeInput(_ToolInput):
    """Single-change simulation input."""

    entity_type: EntityType
    proposed_action: Action
    case_set: CaseSet = "default"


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


def _clean_openai_schema(node: dict, defs: Optional[dict] = None) -> dict:
    """Inline $defs/$ref and collapse nullable anyOf so Groq/Gemini OpenAI-compat accept it."""
    if defs is None:
        defs = node.get("$defs") or {}
    if "$ref" in node:
        ref_name = node["$ref"].rsplit("/", 1)[-1]
        return _clean_openai_schema(dict(defs.get(ref_name, {})), defs)

    out: dict = {}
    if "anyOf" in node:
        non_null = [x for x in node["anyOf"] if x != {"type": "null"}]
        if len(non_null) == 1:
            merged = dict(non_null[0])
            if "description" in node:
                merged["description"] = node["description"]
            return _clean_openai_schema(merged, defs)

    for k, v in node.items():
        if k in ("$defs", "title"):
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: _clean_openai_schema(pv, defs) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            out[k] = _clean_openai_schema(v, defs)
        else:
            out[k] = v
    return out


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One tool as the model sees it. `read_only` is enforced by the agent runner."""

    name: str
    description: str
    input_model: Type[BaseModel]
    read_only: bool

    def input_schema(self) -> dict:
        """JSON Schema for the tool input. Strict by construction (extra fields rejected)."""
        return self.input_model.model_json_schema()

    def to_anthropic(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema(),
        }

    def to_openai(self) -> dict:
        """OpenAI-compatible function tool schema (Groq, Gemini, OpenRouter)."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _clean_openai_schema(self.input_schema()),
            },
        }


COPILOT_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_active_policy",
        description="List the organization's active entity-type policies, optionally filtered by action.",
        input_model=ListPoliciesInput,
        read_only=True,
    ),
    ToolSpec(
        name="list_labels",
        description="List canonical entity labels, default actions, risk levels, and immutable-critical flags.",
        input_model=ListLabelsInput,
        read_only=True,
    ),
    ToolSpec(
        name="simulate_policy",
        description="Simulate candidate policy changes against synthetic cases; changes nothing.",
        input_model=SimulatePolicyInput,
        read_only=True,
    ),
    ToolSpec(
        name="propose_policy",
        description="Record proposed policy changes for admin review and approval. Does not apply them.",
        input_model=ProposePolicyInput,
        read_only=False,
    ),
    ToolSpec(
        name="propose_deny_terms",
        description="Record a proposed deny-term add/remove using {TERM_N} placeholders. Does not apply it.",
        input_model=ProposeDenyTermsInput,
        read_only=False,
    ),
    ToolSpec(
        name="propose_internal_domains",
        description="Record a proposed internal domain/hostname add/remove using {TERM_N} placeholders. Does not apply it.",
        input_model=ProposeInternalDomainsInput,
        read_only=False,
    ),
    ToolSpec(
        name="propose_semantic_label",
        description="Propose a zero-shot GLiNER2 semantic label with a description (and optional policy action) for admin approval.",
        input_model=ProposeSemanticLabelInput,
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

if len(TOOLS_BY_NAME) != len(TOOLS):
    raise RuntimeError("duplicate agent tool name")


__all__ = [
    "Action",
    "COPILOT_TOOLS",
    "EntityType",
    "EventType",
    "INSIGHTS_TOOLS",
    "ListAnomaliesInput",
    "ListLabelsInput",
    "ListPoliciesInput",
    "PolicyChangeItem",
    "ProposeDenyTermsInput",
    "ProposeInternalDomainsInput",
    "ProposePolicyChangeInput",
    "ProposePolicyInput",
    "ProposeSemanticLabelInput",
    "QueryAuditMetadataInput",
    "SimulatePolicyChangeInput",
    "SimulatePolicyInput",
    "SummarizeWeekInput",
    "TOOLS",
    "TOOLS_BY_NAME",
    "ToolSpec",
]
