"""Audit insights agent scaffold (F5).

The insights agent answers questions over aggregate audit metadata and drafts weekly summaries.
It must never receive event content: the audit tables store entity types and counts, not text,
and the read-only `audit_events_v` view intentionally omits `conversation_id`.

This scaffold defines the seam only. F5 implements `summarize` using `_client()` and the typed
tools in `tools.py`; until then every call reports unavailable. The Anthropic SDK is imported
lazily and only when `ANTHROPIC_API_KEY` is set.
"""
from __future__ import annotations

import os
from typing import Optional

from .copilot import AgentDisabled, AgentNotImplemented, AgentUnavailable
from .tools import INSIGHTS_TOOLS, SummarizeWeekInput, ToolSpec


class AuditInsightsAgent:
    name = "insights"
    tools: tuple[ToolSpec, ...] = INSIGHTS_TOOLS
    unavailable_reason = "InsightsNotImplemented"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY")

    @property
    def available(self) -> bool:
        return bool(self._api_key and self._api_key.strip())

    def _client(self):
        """Lazily construct the SDK client; importing this module never imports `anthropic`."""
        if not self.available:
            raise AgentDisabled("insights_disabled")
        try:
            from anthropic import Anthropic
        except ImportError:
            raise AgentUnavailable("anthropic_not_installed") from None
        return Anthropic(api_key=self._api_key)

    def summarize(self, request: SummarizeWeekInput) -> None:
        """F5 returns a metadata-only summary here. The scaffold must not invent one."""
        if not self.available:
            raise AgentDisabled("insights_disabled")
        raise AgentNotImplemented(self.unavailable_reason)


__all__ = ["AuditInsightsAgent"]
