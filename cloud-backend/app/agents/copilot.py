"""Policy copilot scaffold (F4).

The copilot turns an admin question into a reviewed policy proposal. This scaffold defines the
seam and the failure modes only: it makes no model call, and it never touches policy rows. F4
implements `propose` using `_client()` and the typed tools in `tools.py`.

Availability is deliberately conservative:
  * the router is mounted only when `CLOUD_COPILOT_ENABLED` is on;
  * `available` is false when `ANTHROPIC_API_KEY` is absent, so a misconfigured deployment
    reports "disabled" instead of failing halfway through a request;
  * the SDK import lives in `_client()` and is never executed by import, status or the scaffold.

`AgentUnavailable` messages are fixed codes, never exception text or prompt content.
"""
from __future__ import annotations

import os
from typing import Optional

from .tools import COPILOT_TOOLS, ProposePolicyChangeInput, ToolSpec


class AgentUnavailable(RuntimeError):
    """The agent cannot run. The route maps this to a 503; it never blocks other admin work."""


class AgentDisabled(AgentUnavailable):
    """The API key is absent (or the feature is off)."""


class AgentNotImplemented(AgentUnavailable):
    """The scaffold has no implementation yet; F4 replaces this path."""


class CopilotAgent:
    name = "copilot"
    tools: tuple[ToolSpec, ...] = COPILOT_TOOLS
    unavailable_reason = "CopilotNotImplemented"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY")

    @property
    def available(self) -> bool:
        """True only when a key is configured. The key itself is never returned or logged."""
        return bool(self._api_key and self._api_key.strip())

    def _client(self):
        """Lazily construct the SDK client. Importing this module must not import `anthropic`."""
        if not self.available:
            raise AgentDisabled("copilot_disabled")
        try:
            from anthropic import Anthropic
        except ImportError:
            raise AgentUnavailable("anthropic_not_installed") from None
        return Anthropic(api_key=self._api_key)

    def propose(self, request: ProposePolicyChangeInput) -> None:
        """F4 returns a validated proposal here. The scaffold must not invent one."""
        if not self.available:
            raise AgentDisabled("copilot_disabled")
        raise AgentNotImplemented(self.unavailable_reason)


__all__ = [
    "AgentDisabled",
    "AgentNotImplemented",
    "AgentUnavailable",
    "CopilotAgent",
]
