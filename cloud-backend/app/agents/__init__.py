"""Agentic admin seams (F4/F5): typed tools, lazy SDK access, no calls in the scaffold.

Importing this package is cheap and safe: it does not import `anthropic`, does not read the
environment beyond constructing an agent, and does not touch the database.
"""
from .audit_insights import AuditInsightsAgent
from .copilot import (AgentDisabled, AgentInputRejected, AgentNotImplemented, AgentUnavailable,
                      CopilotAgent, CopilotChatResult)
from .tools import (
    COPILOT_TOOLS,
    INSIGHTS_TOOLS,
    TOOLS,
    TOOLS_BY_NAME,
    ProposePolicyChangeInput,
    SummarizeWeekInput,
    ToolSpec,
)

__all__ = [
    "AgentDisabled",
    "AgentInputRejected",
    "AgentNotImplemented",
    "AgentUnavailable",
    "AuditInsightsAgent",
    "COPILOT_TOOLS",
    "CopilotAgent",
    "CopilotChatResult",
    "INSIGHTS_TOOLS",
    "ProposePolicyChangeInput",
    "SummarizeWeekInput",
    "TOOLS",
    "TOOLS_BY_NAME",
    "ToolSpec",
]
