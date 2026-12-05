"""F6/F8 scaffolds: gateway 501s, authenticated metrics, JSON logs and the lazy OTel no-op."""
from __future__ import annotations

import json
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from app.api import proxy
from app.gateway import GatewayUnavailable, forward_mcp_request, stream_chat_completion
from app.main import app, create_app
from app.observability import (
    JsonFormatter,
    setup_observability,
    setup_tracing,
    span,
)
from app.observability.metrics import Counter, Gauge, Histogram, Registry
from app.security import origin_check
from app.security.auth import get_install_token

origin_check.ALLOWED_HOSTS = origin_check.ALLOWED_HOSTS | {"testclient"}
client = TestClient(app, base_url="http://127.0.0.1:8765")
AUTH = {"Authorization": f"Bearer {get_install_token()}"}


# === Gateway ===

def _chat(prompt: str = "PROMPT-MUST-NOT-ECHO") -> dict:
    return {"model": "doppel-local",
            "messages": [{"role": "user", "content": prompt}],
            "stream": False}


def test_gateway_disabled_returns_501_and_does_not_echo_the_prompt(monkeypatch):
    monkeypatch.setattr(proxy, "GATEWAY_ENABLED", False)
    prompt = "PROMPT-MUST-NOT-ECHO-9137"
    response = client.post("/v1/chat/completions", json=_chat(prompt))
    assert response.status_code == 501
    assert response.json()["detail"] == "gateway disabled"
    assert prompt not in response.text


def test_gateway_enabled_requires_the_install_token(monkeypatch):
    monkeypatch.setattr(proxy, "GATEWAY_ENABLED", True)
    assert client.post("/v1/chat/completions", json=_chat()).status_code == 401


def test_gateway_enabled_fails_closed_until_f6(monkeypatch):
    monkeypatch.setattr(proxy, "GATEWAY_ENABLED", True)
    prompt = "PROMPT-MUST-NOT-ECHO-9137"
    response = client.post("/v1/chat/completions", json=_chat(prompt), headers=AUTH)
    assert response.status_code == 501
    assert "openai_gateway_not_implemented" in response.json()["detail"]
    assert prompt not in response.text


def test_gateway_stubs_make_no_network_call():
    with pytest.raises(GatewayUnavailable, match="openai_gateway_not_implemented"):
        stream_chat_completion({"messages": []})
    with pytest.raises(GatewayUnavailable, match="mcp_gateway_not_implemented"):
        forward_mcp_request({"method": "tools/call"})


# === Metrics registry ===

def test_registry_renders_prometheus_text():
    registry = Registry()
    requests = registry.counter("doppel_requests_total", "Requests", ("route", "status"))
    requests.inc(route="/api/mask", status="200")
    requests.inc(2, route="/api/mask", status="200")
    inflight = registry.gauge("doppel_inflight", "Inflight requests")
    inflight.set(2)
    latency = registry.histogram("doppel_latency_seconds", "Latency", ("route",),
                                 buckets=(0.1, 1.0))
    latency.observe(0.05, route="/api/mask")
    latency.observe(2.0, route="/api/mask")

    text = registry.render()
    assert '# HELP doppel_requests_total Requests' in text
    assert 'doppel_requests_total{route="/api/mask",status="200"} 3' in text
    assert "doppel_inflight 2" in text
    assert 'doppel_latency_seconds_bucket{route="/api/mask",le="0.1"} 1' in text
    assert 'doppel_latency_seconds_bucket{route="/api/mask",le="+Inf"} 2' in text
    assert 'doppel_latency_seconds_sum{route="/api/mask"} 2.05' in text
    assert 'doppel_latency_seconds_count{route="/api/mask"} 2' in text


def test_registry_rejects_bad_names_labels_and_negative_counters():
    registry = Registry()
    with pytest.raises(ValueError):
        registry.counter("requests_total", "no doppel prefix")
    with pytest.raises(ValueError):
        registry.counter("doppel_bad", "bad label", ("Has Space",))
    counter = registry.counter("doppel_ok_total", "ok", ("status",))
    with pytest.raises(ValueError):
        counter.inc(status="200", route="/api/mask")
    with pytest.raises(ValueError):
        counter.inc(-1, status="200")
    gauge = registry.gauge("doppel_ok_gauge", "ok")
    gauge.set(1)
    with pytest.raises(ValueError):
        registry.counter("doppel_ok_total", "duplicate")


def test_registry_escapes_label_values():
    registry = Registry()
    counter = registry.counter("doppel_escaped_total", "escape", ("reason",))
    counter.inc(reason='a"b\nc\\d')
    text = registry.render()
    assert 'reason="a\\"b\\nc\\\\d"' in text


# === /metrics route ===

def _metrics_client(monkeypatch):
    monkeypatch.setenv("DLP_OTEL_ENABLED", "1")
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def test_metrics_route_is_absent_when_otel_is_off(monkeypatch):
    monkeypatch.delenv("DLP_OTEL_ENABLED", raising=False)
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as off_client:
        assert off_client.get("/metrics").status_code == 404


def test_metrics_requires_the_install_token(monkeypatch):
    with _metrics_client(monkeypatch) as metrics_client:
        assert metrics_client.get("/metrics").status_code == 401
        assert metrics_client.get(
            "/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        response = metrics_client.get("/metrics", headers=AUTH)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        assert "doppel_metrics_scrapes_total" in response.text


def test_metrics_rejects_a_non_loopback_peer(monkeypatch):
    monkeypatch.setattr(origin_check, "ALLOWED_HOSTS", {"127.0.0.1", "::1"})
    with _metrics_client(monkeypatch) as metrics_client:
        assert metrics_client.get("/metrics", headers=AUTH).status_code == 403


# === Observability no-op and JSON formatter ===

def test_observability_is_a_noop_when_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("DLP_OTEL_ENABLED", raising=False)
    assert setup_tracing() is False
    assert setup_observability() is False
    assert "opentelemetry.sdk" not in sys.modules
    with span("local.detect") as current:
        assert current is None
    with pytest.raises(ValueError):
        with span("not-a-span-name"):
            pass


def test_json_formatter_adds_trace_id_and_keeps_only_the_exception_class(monkeypatch):
    monkeypatch.setattr("app.observability.logging.current_trace_id",
                        lambda: "4bf92f3577b34da6a3ce929d0e0e4736")
    try:
        raise RuntimeError("SECRET-PII-IN-EXCEPTION")
    except RuntimeError:
        record = logging.LogRecord(
            "privacy_gateway.mask", logging.WARNING, __file__, 1,
            "MASK DONE", (), sys.exc_info(),
        )
    record.conversation_id = "conv-secret"
    record.conversation_id_present = True
    record.vault_now_has = 3

    payload = json.loads(JsonFormatter().format(record))
    assert payload["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert payload["message"] == "MASK DONE"
    assert payload["exception"] == "RuntimeError"
    assert payload["conversation_id_present"] is True
    assert payload["vault_now_has"] == 3
    assert "conversation_id" not in payload
    assert "SECRET-PII-IN-EXCEPTION" not in json.dumps(payload)


def test_json_formatter_has_a_trace_id_field_even_without_a_span():
    record = logging.LogRecord("privacy_gateway.mask", logging.INFO, __file__, 1, "ok", (), None)
    payload = json.loads(JsonFormatter().format(record))
    assert "trace_id" in payload


def test_counter_gauge_histogram_are_usable_directly():
    counter = Counter("doppel_direct_total", "direct")
    counter.inc()
    assert counter.value() == 1
    gauge = Gauge("doppel_direct_gauge", "direct")
    gauge.set(4)
    assert gauge.value() == 4
    histogram = Histogram("doppel_direct_seconds", "direct")
    histogram.observe(0.2)
    assert "doppel_direct_seconds_count 1" in "\n".join(histogram.render())
