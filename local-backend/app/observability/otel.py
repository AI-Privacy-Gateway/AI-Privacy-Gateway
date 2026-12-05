"""OpenTelemetry seam (F8). Importing this module must not import the OTel SDK.

`DLP_OTEL_ENABLED` is off by default. While it is off:
  * `setup_tracing()` returns False without importing `opentelemetry.sdk` or any exporter;
  * `span()` is a no-op context manager (it still validates the span name);
  * `current_trace_id()` returns None unless a span is already active in the process.

When the flag is on, setup imports the SDK lazily. If the optional extra is not installed, setup
logs a warning and returns False: observability must never stop the gateway from serving. Only
metadata may be attached to spans; never prompt text, file content, entity values, vault values,
surrogate values, conversation IDs or exception messages.
"""
from __future__ import annotations

import logging
import os
import re
import sys
from contextlib import contextmanager
from typing import Iterator, Optional

from dlp_core.features import env_flag

_SPAN_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_.]*$")
_LOG = logging.getLogger("privacy_gateway.observability")
_PROVIDER = None


def otel_enabled() -> bool:
    """Read the flag at call time so a process can be started with it on or off."""
    return env_flag("DLP_OTEL_ENABLED")


def setup_tracing(service_name: str = "pii-gateway-local") -> bool:
    """Configure an OTLP tracer provider when the flag and the optional extra are present.

    Returns True only when a provider was installed. Never raises because of a missing SDK or a
    bad endpoint: a telemetry outage must not take down masking.
    """
    global _PROVIDER
    if not otel_enabled():
        return False
    if _PROVIDER is not None:
        return True
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        _LOG.warning("OTEL enabled but the optional SDK/exporter is not installed")
        return False

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    try:
        exporter = OTLPSpanExporter(endpoint=endpoint) if endpoint else OTLPSpanExporter()
        provider.add_span_processor(BatchSpanProcessor(exporter))
    except Exception as exc:  # noqa: BLE001 - telemetry setup must never fail the app
        _LOG.warning("OTEL exporter setup failed class=%s", type(exc).__name__)
        return False
    trace.set_tracer_provider(provider)
    _PROVIDER = provider
    return True


def shutdown_tracing() -> None:
    """Flush and stop the provider if one was installed. Safe to call when disabled."""
    global _PROVIDER
    provider, _PROVIDER = _PROVIDER, None
    if provider is not None:
        try:
            provider.shutdown()
        except Exception as exc:  # noqa: BLE001 - shutdown must not raise
            _LOG.warning("OTEL shutdown failed class=%s", type(exc).__name__)


def current_trace_id() -> Optional[str]:
    """The active W3C trace ID as 32 hex chars, or None. Imports nothing.

    FastAPI itself may import parts of `opentelemetry`, so this looks only at modules already
    loaded; it never pulls in the SDK just to format a log line.
    """
    trace_module = sys.modules.get("opentelemetry.trace")
    if trace_module is None:
        return None
    try:
        context = trace_module.get_current_span().get_span_context()
    except Exception:  # noqa: BLE001 - a broken SDK must not break logging
        return None
    if not getattr(context, "is_valid", False):
        return None
    return format(context.trace_id, "032x")


@contextmanager
def span(name: str, **attributes: object) -> Iterator[object]:
    """Start a span when tracing is enabled; otherwise yield None.

    Attributes are restricted to low-cardinality scalars. Callers must not pass text, filenames,
    conversation IDs, vault values or surrogate values; the name is validated to catch drift
    from the `<component>.<operation>` convention in docs/observability.md.
    """
    if not _SPAN_RE.match(name):
        raise ValueError("span names must look like 'local.detect' or 'gateway.chat.completions'")
    if not otel_enabled():
        yield None
        return
    from opentelemetry import trace

    with trace.get_tracer("doppel").start_as_current_span(name) as current:
        for key, value in attributes.items():
            if isinstance(value, (str, int, float, bool)):
                current.set_attribute(key, value)
        yield current


__all__ = [
    "current_trace_id",
    "otel_enabled",
    "setup_tracing",
    "shutdown_tracing",
    "span",
]
