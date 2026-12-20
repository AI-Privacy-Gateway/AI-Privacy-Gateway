"""LLM router: failover across free providers, cooldowns, bad keys, and no secret leakage."""
from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.llm import LLMOutboundBlocked, LLMRouter, LLMUnavailable, ProviderConfig, providers_from_env

MSG = [{"role": "user", "content": "hi"}]


def _ok(content="hello", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx.Response(200, json={"choices": [{"message": message}]})


def _providers(*names):
    return [ProviderConfig(n, f"https://{n}.test/v1", f"key-{n}-secret", f"{n}-model") for n in names]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _router(handler, *names, clock=None, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LLMRouter(_providers(*names), client=client, clock=clock or Clock(), **kw)


def _host(request):
    return request.url.host.split(".")[0]


def test_first_provider_answers_and_others_are_not_called():
    seen = []

    def handler(req):
        seen.append(_host(req))
        return _ok()

    r = _router(handler, "groq", "gemini").chat(MSG)
    assert (r.provider, r.content, r.model) == ("groq", "hello", "groq-model")
    assert seen == ["groq"]


def test_sends_bearer_key_model_and_json_mode():
    captured = {}

    def handler(req):
        captured["auth"] = req.headers["authorization"]
        captured["body"] = json.loads(req.content)
        return _ok("{}")

    _router(handler, "groq").chat(MSG, json_mode=True)
    assert captured["auth"] == "Bearer key-groq-secret"
    assert captured["body"]["model"] == "groq-model"
    assert captured["body"]["response_format"] == {"type": "json_object"}


def test_429_fails_over_then_cooldown_skips_provider_until_it_expires():
    clock, seen = Clock(), []

    def handler(req):
        seen.append(_host(req))
        if _host(req) == "groq":
            return httpx.Response(429, headers={"retry-after": "30"}, text="slow down")
        return _ok("from gemini")

    router = _router(handler, "groq", "gemini", clock=clock)
    assert router.chat(MSG).provider == "gemini"
    assert seen == ["groq", "gemini"]

    seen.clear()
    assert router.chat(MSG).provider == "gemini"      # groq still cooling down: not even tried
    assert seen == ["gemini"]
    status = {s["provider"]: s for s in router.status()}
    assert status["groq"]["available"] is False and status["groq"]["last_error"] == "rate_limited"

    clock.t += 31                                      # cooldown over: groq is tried again
    seen.clear()
    router.chat(MSG)
    assert seen[0] == "groq"


def test_daily_quota_429_uses_a_long_cooldown():
    def handler(req):
        if _host(req) == "groq":
            return httpx.Response(429, text="You exceeded your daily quota")
        return _ok()

    router = _router(handler, "groq", "gemini")
    router.chat(MSG)
    assert {s["provider"]: s for s in router.status()}["groq"]["cooldown_s"] >= 3000


@pytest.mark.parametrize("status", [500, 502, 503])
def test_server_errors_fail_over(status):
    router = _router(lambda req: httpx.Response(status) if _host(req) == "groq" else _ok(),
                     "groq", "gemini")
    assert router.chat(MSG).provider == "gemini"


def test_timeout_and_network_errors_fail_over():
    def handler(req):
        if _host(req) == "groq":
            raise httpx.ReadTimeout("slow")
        if _host(req) == "gemini":
            raise httpx.ConnectError("down")
        return _ok("third")

    assert _router(handler, "groq", "gemini", "openrouter").chat(MSG).provider == "openrouter"


def test_bad_key_disables_provider_permanently():
    seen = []

    def handler(req):
        seen.append(_host(req))
        return httpx.Response(401) if _host(req) == "groq" else _ok()

    router = _router(handler, "groq", "gemini")
    router.chat(MSG)
    seen.clear()
    router.chat(MSG)
    assert seen == ["gemini"]
    assert {s["provider"]: s for s in router.status()}["groq"]["disabled"] is True


def test_bad_request_skips_only_this_call():
    seen = []

    def handler(req):
        seen.append(_host(req))
        return httpx.Response(400) if _host(req) == "groq" else _ok()

    router = _router(handler, "groq", "gemini")
    router.chat(MSG)
    router.chat(MSG)
    assert seen == ["groq", "gemini", "groq", "gemini"]    # groq retried: no cooldown for a 400


def test_malformed_reply_fails_over():
    def handler(req):
        if _host(req) == "groq":
            return httpx.Response(200, text="<html>not json</html>")
        return _ok()

    assert _router(handler, "groq", "gemini").chat(MSG).provider == "gemini"


def test_empty_reply_fails_over():
    def handler(req):
        return _ok("   ") if _host(req) == "groq" else _ok("real")

    assert _router(handler, "groq", "gemini").chat(MSG).content == "real"


def test_tool_calls_are_parsed():
    calls = [{"id": "c1", "type": "function",
              "function": {"name": "list_labels", "arguments": '{"x": 1}'}}]
    r = _router(lambda req: _ok(None, calls), "groq").chat(MSG, tools=[{"type": "function"}])
    assert r.tool_calls[0].name == "list_labels" and r.tool_calls[0].arguments == {"x": 1}


def test_invalid_tool_arguments_fail_over_instead_of_crashing():
    bad = [{"id": "c1", "function": {"name": "t", "arguments": "{not json"}}]

    def handler(req):
        return _ok(None, bad) if _host(req) == "groq" else _ok("fine")

    assert _router(handler, "groq", "gemini").chat(MSG).provider == "gemini"


def test_all_providers_failing_raises_a_fixed_code():
    router = _router(lambda req: httpx.Response(503), "groq", "gemini")
    with pytest.raises(LLMUnavailable) as e:
        router.chat(MSG)
    assert e.value.code == "llm_all_providers_failed"
    with pytest.raises(LLMUnavailable) as e2:           # now everything is cooling down
        router.chat(MSG)
    assert e2.value.code == "llm_all_cooling_down"


def test_no_providers_configured():
    router = LLMRouter([], client=httpx.Client(transport=httpx.MockTransport(lambda r: _ok())))
    assert router.configured is False
    with pytest.raises(LLMUnavailable) as e:
        router.chat(MSG)
    assert e.value.code == "llm_no_provider"


def test_total_budget_stops_the_loop():
    clock = Clock()

    def handler(req):
        clock.t += 30                                   # each failing attempt "takes" 30 s
        return httpx.Response(503)

    with pytest.raises(LLMUnavailable) as e:
        _router(handler, "groq", "gemini", "openrouter", clock=clock, total_budget_s=45).chat(MSG)
    assert e.value.code == "llm_budget_exceeded"


def test_keys_and_prompts_never_reach_logs_status_or_errors(caplog):
    secret_prompt = [{"role": "user", "content": "TOP-SECRET-PROMPT"}]
    caplog.set_level(logging.DEBUG)
    router = _router(lambda req: httpx.Response(503, text="TOP-SECRET-PROMPT key-groq-secret"), "groq")
    with pytest.raises(LLMUnavailable) as e:
        router.chat(secret_prompt)
    blob = caplog.text + json.dumps(router.status()) + str(e.value) + repr(_providers("groq"))
    assert "key-groq-secret" not in blob and "TOP-SECRET-PROMPT" not in blob


def test_providers_from_env_order_models_and_skipping(monkeypatch):
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_MODEL",
              "LLM_PROVIDER_ORDER"):
        monkeypatch.delenv(k, raising=False)
    assert providers_from_env() == []
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("GROQ_API_KEY", "q")
    monkeypatch.setenv("GROQ_MODEL", "custom-model")
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "gemini, nonsense, groq, gemini")
    got = providers_from_env()
    assert [p.name for p in got] == ["gemini", "groq"]          # order kept, typo + dup dropped
    assert got[1].model == "custom-model"
    assert "OPENROUTER_API_KEY" not in repr(got)


def test_outbound_validator_blocks_before_http_call():
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return _ok()

    def block_all(msgs, tools):
        raise LLMOutboundBlocked("outbound_privacy_violation")

    router = _router(handler, "groq")
    with pytest.raises(LLMOutboundBlocked) as exc:
        router.chat(MSG, outbound_validator=block_all)
    assert exc.value.code == "outbound_privacy_violation"
    assert called["n"] == 0
