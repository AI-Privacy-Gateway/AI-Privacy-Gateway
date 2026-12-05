"""F2 scaffold: the rewrite field is wired, off by default, and never trusts the generator."""
from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app import cloud_sync
from app.main import app
from app.pipeline import engine
from app.security import origin_check
from app.security.auth import get_install_token
from dlp_core.rewrite import RewriteSuggestion, RewriteUnavailable, suggest_rewrite

origin_check.ALLOWED_HOSTS = origin_check.ALLOWED_HOSTS | {"testclient"}
client = TestClient(app, base_url="http://127.0.0.1:8765")
AUTH = {"Authorization": f"Bearer {get_install_token()}"}


@pytest.fixture(autouse=True)
def no_cloud(monkeypatch):
    monkeypatch.setattr(cloud_sync, "record_event", lambda *a, **k: None)


def _mask(text: str, monkeypatch, result):
    monkeypatch.setattr(engine, "REWRITE_ENABLED", True)
    calls: list[tuple[str, tuple[str, ...]]] = []

    def fake(masked_text, labels):
        calls.append((masked_text, tuple(labels)))
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr("app.services.masking.suggest_rewrite", fake)
    response = client.post("/api/mask", json={"text": text, "conversation_id": "rw1"},
                           headers=AUTH)
    assert response.status_code == 200, response.text
    return response.json(), calls


def test_flag_off_never_calls_the_generator(monkeypatch):
    monkeypatch.setattr(engine, "REWRITE_ENABLED", False)

    def fail(*args, **kwargs):
        raise AssertionError("rewrite must not be called when the flag is off")

    monkeypatch.setattr("app.services.masking.suggest_rewrite", fail)
    response = client.post("/api/mask", json={"text": "mail jane@example.com",
                                             "conversation_id": "rw-off"}, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["suggested_rewrite"] is None


def test_stub_raises_unavailable_and_the_field_stays_null(monkeypatch):
    with pytest.raises(RewriteUnavailable):
        suggest_rewrite("already masked", ["EMAIL"])
    body, _ = _mask("mail jane@example.com", monkeypatch, RewriteUnavailable("rewrite"))
    assert body["suggested_rewrite"] is None


def test_suggestion_is_re_masked_before_it_is_returned(monkeypatch):
    body, calls = _mask("hello there", monkeypatch, RewriteSuggestion("please review the contract"))
    assert calls and calls[0][0] == "hello there"
    assert body["suggested_rewrite"] == "please review the contract"


def test_suggestion_that_reintroduces_pii_is_masked_again(monkeypatch):
    body, _ = _mask("hello there", monkeypatch,
                    RewriteSuggestion("my card is 4242 4242 4242 4242"))
    suggestion = body["suggested_rewrite"]
    assert suggestion is not None
    assert "4242 4242 4242 4242" not in suggestion
    assert "[REDACTED:CREDIT_CARD]" in suggestion


def test_empty_suggestion_is_discarded(monkeypatch):
    body, _ = _mask("hello there", monkeypatch, RewriteSuggestion("   "))
    assert body["suggested_rewrite"] is None


def test_generator_failure_logs_only_the_exception_class(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger="privacy_gateway.mask")
    body, _ = _mask("hello there", monkeypatch, RuntimeError("SECRET-PII-IN-MESSAGE"))
    assert body["suggested_rewrite"] is None
    assert "RuntimeError" in caplog.text
    assert "SECRET-PII-IN-MESSAGE" not in caplog.text
