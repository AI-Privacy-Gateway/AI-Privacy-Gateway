"""One registry for the feature flags that keep F1-F8 off until an owner enables them.

Every flag defaults to ``False``. A flag is read at process start (or in ``create_app`` for the
cloud), not per request, so behaviour cannot change halfway through a request. Unknown flag
names raise: a typo must not silently create a permanently disabled feature.

The parser is intentionally fail-closed. An unrecognised value (``DLP_TIER3_ENABLED=tru``) is
treated as the default, which is off. Set a flag to ``1/true/yes/on`` to enable it.
"""
from __future__ import annotations

import os

#: Every capability that must ship disabled by default, with its registered default.
FEATURE_FLAGS: dict[str, bool] = {
    "DLP_TIER3_ENABLED": False,       # F1: local contextual judge
    "DLP_REWRITE_ENABLED": False,     # F2: safe-rewrite suggestions
    "DLP_OCR_ENABLED": False,         # F3: OCR and visual PII
    "DLP_GATEWAY_ENABLED": False,     # F6: OpenAI-compatible / MCP gateway
    "DLP_OTEL_ENABLED": False,        # F8: OpenTelemetry instrumentation
    "CLOUD_COPILOT_ENABLED": False,   # F4: policy copilot
    "CLOUD_INSIGHTS_ENABLED": False,  # F5: audit insights
}

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off", ""})


def env_flag(name: str) -> bool:
    """Read one registered flag. Unknown names raise; invalid values fall back to off."""
    try:
        default = FEATURE_FLAGS[name]
    except KeyError:
        raise KeyError(f"unknown feature flag: {name}") from None
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    return default


def feature_enabled(name: str) -> bool:
    """Alias used by the feature modules; same fail-closed semantics as `env_flag`."""
    return env_flag(name)


def current_flags() -> dict[str, bool]:
    """Snapshot of every registered flag, useful for a startup log or a status endpoint."""
    return {name: env_flag(name) for name in FEATURE_FLAGS}


__all__ = ["FEATURE_FLAGS", "current_flags", "env_flag", "feature_enabled"]
