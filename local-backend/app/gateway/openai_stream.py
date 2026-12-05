"""OpenAI-compatible chat-completions gateway scaffold (F6).

The gateway will mask each message locally, forward the masked request to the configured
upstream, and stream the response back. This scaffold defines the seam only: it never opens a
network connection and never inspects prompt text.

`GatewayUnavailable` is a fixed-code error. The route maps it to 501, so a misconfigured or
half-built gateway fails closed and cannot accidentally forward an unmasked request.
"""
from __future__ import annotations

from typing import Any, Mapping


class GatewayUnavailable(RuntimeError):
    """The gateway is disabled or not implemented. The caller must not forward the request."""


def stream_chat_completion(request: Mapping[str, Any]) -> dict:
    """F6 replaces this with mask -> upstream -> stream. The scaffold must not call upstream."""
    raise GatewayUnavailable("openai_gateway_not_implemented")


__all__ = ["GatewayUnavailable", "stream_chat_completion"]
