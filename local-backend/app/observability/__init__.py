"""Observability foundation (F8): JSON logs, a metrics registry and a lazy OTel seam.

Importing this package is a no-op with respect to the environment: it does not import the
OpenTelemetry SDK, install a log handler or start an exporter. `setup_observability()` does
that only when `DLP_OTEL_ENABLED` is on, and `shutdown_observability()` reverses it.

The `/metrics` route is exported from `app.observability.metrics.router`; `app.main` mounts it
only when the flag is on, so a default deployment exposes no metrics endpoint.
"""
from __future__ import annotations

from .logging import JsonFormatter, configure_json_logging, shutdown_json_logging
from .otel import current_trace_id, otel_enabled, setup_tracing, shutdown_tracing, span

__all__ = [
    "JsonFormatter",
    "configure_json_logging",
    "current_trace_id",
    "otel_enabled",
    "setup_observability",
    "setup_tracing",
    "shutdown_json_logging",
    "shutdown_observability",
    "shutdown_tracing",
    "span",
]


def setup_observability(service_name: str = "pii-gateway-local") -> bool:
    """Install JSON logging and tracing when the flag is on. No-op (False) when it is off."""
    if not otel_enabled():
        return False
    configure_json_logging()
    return setup_tracing(service_name)


def shutdown_observability() -> None:
    """Stop the tracer provider and remove the JSON handler if this process installed one."""
    shutdown_tracing()
    shutdown_json_logging()
