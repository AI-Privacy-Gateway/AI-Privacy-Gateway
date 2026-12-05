"""MCP masking proxy scaffold (F6).

An MCP client (for example an editor integration) will send tool arguments through the same
local detection/masking path before they reach an MCP server. This module defines the seam only:
it makes no network call and never parses or logs tool arguments.

The proxy must fail closed. A `GatewayUnavailable` means the request was not inspected and must
not be forwarded.
"""
from __future__ import annotations

from typing import Any, Mapping

from .openai_stream import GatewayUnavailable


def forward_mcp_request(payload: Mapping[str, Any]) -> dict:
    """F6 replaces this with mask -> MCP server -> response. No upstream call in the scaffold."""
    raise GatewayUnavailable("mcp_gateway_not_implemented")


__all__ = ["GatewayUnavailable", "forward_mcp_request"]
