"""Structured JSON logging with a trace ID and a strict extra-field allow-list.

The formatter emits exactly the fields the observability guide names: timestamp, level, logger,
message, trace_id. Extra fields are copied only from `SAFE_EXTRA_FIELDS`; an arbitrary
`extra={"conversation_id": ...}` or `extra={"text": ...}` is dropped rather than serialized.

Exception records keep only the exception class. The message and traceback are deliberately not
rendered: an exception string can echo prompt text, a file path or a vault value, and the class
is enough to alert on.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any, Optional

from .otel import current_trace_id

#: Metadata keys a caller may attach with `extra=`. Values must still be non-sensitive.
SAFE_EXTRA_FIELDS = frozenset({
    "action",
    "class",
    "conversation_id_present",
    "count",
    "elapsed_ms",
    "entity_type",
    "event_type",
    "label",
    "method",
    "outcome",
    "reason",
    "refiner",
    "route",
    "source",
    "stage",
    "status",
    "tier",
    "tool",
    "vault_now_has",
})

_HANDLER: Optional[logging.Handler] = None
_MARKER = "_doppel_json_handler"


def _timestamp(created: float) -> str:
    return datetime.fromtimestamp(created, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Never serializes arbitrary record attributes."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _timestamp(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": current_trace_id(),
        }
        for key in SAFE_EXTRA_FIELDS:
            if key in record.__dict__:
                payload[key] = record.__dict__[key]
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_json_logging(level: int = logging.INFO) -> bool:
    """Install the JSON formatter on the root logger once. Returns True if it was added.

    Only called when DLP_OTEL_ENABLED is on; a default deployment keeps its existing handlers.
    """
    global _HANDLER
    root = logging.getLogger()
    if _HANDLER is not None or any(getattr(h, _MARKER, False) for h in root.handlers):
        return False
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _MARKER, True)
    root.addHandler(handler)
    if root.level > level:
        root.setLevel(level)
    _HANDLER = handler
    return True


def shutdown_json_logging() -> None:
    """Remove the handler this module installed, if any."""
    global _HANDLER
    if _HANDLER is not None:
        logging.getLogger().removeHandler(_HANDLER)
        _HANDLER = None


__all__ = [
    "JsonFormatter",
    "SAFE_EXTRA_FIELDS",
    "configure_json_logging",
    "shutdown_json_logging",
]
