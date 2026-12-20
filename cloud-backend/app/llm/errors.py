"""Errors raised by the LLM layer.

Every message is a FIXED CODE. Never put provider response bodies, request payloads, prompt text
or exception text in here: those can carry admin input, and this layer must not leak it into logs
or HTTP responses.
"""
from __future__ import annotations


class LLMError(RuntimeError):
    """Base class. `args[0]` is always a fixed reason code."""

    @property
    def code(self) -> str:
        return str(self.args[0]) if self.args else "llm_error"


class LLMUnavailable(LLMError):
    """No provider could answer (none configured, all failing, or the time budget ran out)."""


class LLMBadResponse(LLMError):
    """A provider answered but the response was not usable (malformed JSON, no choices...)."""


class LLMOutboundBlocked(LLMError):
    """Centralized outbound validator blocked a provider-bound payload before transmission."""


__all__ = ["LLMBadResponse", "LLMError", "LLMOutboundBlocked", "LLMUnavailable"]
