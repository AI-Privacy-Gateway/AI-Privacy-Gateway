"""LLMRouter: one `chat()` call that automatically moves to the next free provider on failure.

Failure handling (all outcomes are fixed codes; response bodies are never read into messages):

    429                      cooldown until Retry-After (default 60 s; "daily/quota" wording -> 1 h)
    5xx / timeout / network  short cooldown (15 s), try the next provider
    404 (model gone)         cooldown 10 min, try the next provider
    400 / 422                skip for THIS call only (e.g. tools unsupported), try the next
    401 / 403                provider disabled for the life of the process (bad key)
    malformed JSON reply     treated like a failure of that provider, try the next

A total time budget bounds the whole call so the dashboard never hangs. Cooldown state is kept
in memory per process, which is right for a single cloud instance.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

import httpx

from .errors import LLMBadResponse, LLMOutboundBlocked, LLMUnavailable
from .providers import ProviderConfig, providers_from_env

log = logging.getLogger("doppel.llm")

COOLDOWN_RATE_LIMIT_S = 60.0
COOLDOWN_QUOTA_S = 3600.0
COOLDOWN_SERVER_S = 15.0
COOLDOWN_MODEL_GONE_S = 600.0
MAX_RETRY_AFTER_S = 3600.0


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class LLMResult:
    content: Optional[str]
    tool_calls: tuple[ToolCall, ...]
    provider: str
    model: str


@dataclass
class _State:
    cooldown_until: float = 0.0
    disabled: bool = False
    last_code: Optional[str] = None


def _retry_after(headers: httpx.Headers) -> Optional[float]:
    raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        return max(0.0, min(float(raw), MAX_RETRY_AFTER_S))
    except ValueError:
        return None


def _parse(data: Any) -> tuple[Optional[str], tuple[ToolCall, ...]]:
    """OpenAI-format response -> (content, tool_calls). Raises LLMBadResponse if unusable."""
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise LLMBadResponse("llm_bad_response") from None
    if not isinstance(message, dict):
        raise LLMBadResponse("llm_bad_response")
    calls: list[ToolCall] = []
    for i, tc in enumerate(message.get("tool_calls") or ()):
        try:
            fn = tc["function"]
            args = fn.get("arguments") or "{}"
            parsed = json.loads(args) if isinstance(args, str) else args
            if not isinstance(parsed, dict):
                raise ValueError
            calls.append(ToolCall(id=str(tc.get("id") or f"call_{i}"), name=str(fn["name"]),
                                  arguments=parsed))
        except (KeyError, TypeError, ValueError):   # JSONDecodeError is a ValueError
            raise LLMBadResponse("llm_bad_tool_call") from None
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise LLMBadResponse("llm_bad_response")
    if not calls and not (content or "").strip():
        raise LLMBadResponse("llm_empty_response")
    return content, tuple(calls)


class LLMRouter:
    def __init__(self, providers: Optional[Sequence[ProviderConfig]] = None, *,
                 client: Optional[httpx.Client] = None, timeout_s: float = 20.0,
                 total_budget_s: float = 45.0, clock: Callable[[], float] = time.monotonic) -> None:
        self._providers = list(providers_from_env() if providers is None else providers)
        self._client = client or httpx.Client(timeout=timeout_s)
        self._timeout = timeout_s
        self._budget = total_budget_s
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, _State] = {p.name: _State() for p in self._providers}

    # ------------------------------------------------------------------ public
    @property
    def configured(self) -> bool:
        return bool(self._providers)

    def status(self) -> list[dict]:
        """Per-provider health for /status. Never contains keys."""
        now = self._clock()
        out = []
        with self._lock:
            for p in self._providers:
                st = self._state[p.name]
                out.append({
                    "provider": p.name,
                    "model": p.model,
                    "available": not st.disabled and now >= st.cooldown_until,
                    "disabled": st.disabled,
                    "cooldown_s": max(0, round(st.cooldown_until - now)) if not st.disabled else 0,
                    "last_error": st.last_code,
                })
        return out

    def chat(self, messages: list[dict], *, tools: Optional[list[dict]] = None,
             json_mode: bool = False, temperature: float = 0.0,
             deadline: Optional[float] = None,
             outbound_validator: Optional[Callable[[list[dict], Optional[list[dict]]], None]] = None) -> LLMResult:
        if outbound_validator is not None:
            outbound_validator(messages, tools)
        if not self._providers:
            raise LLMUnavailable("llm_no_provider")
        effective_deadline = deadline if deadline is not None else (self._clock() + self._budget)
        tried = 0
        for p in self._providers:
            rem = effective_deadline - self._clock()
            if rem <= 0:
                raise LLMUnavailable("llm_budget_exceeded")
            if not self._usable(p.name):
                continue
            tried += 1
            try:
                return self._call(p, messages, tools, json_mode, temperature, timeout=min(self._timeout, max(0.05, rem)))
            except LLMBadResponse:
                continue          # _call already recorded the code/cooldown for this provider
        raise LLMUnavailable("llm_all_providers_failed" if tried else "llm_all_cooling_down")

    # ------------------------------------------------------------------ internals
    def _usable(self, name: str) -> bool:
        with self._lock:
            st = self._state[name]
            return not st.disabled and self._clock() >= st.cooldown_until

    def _mark(self, name: str, code: str, cooldown: float = 0.0, *, disable: bool = False) -> None:
        with self._lock:
            st = self._state[name]
            st.last_code = code
            if disable:
                st.disabled = True
            elif cooldown > 0:
                st.cooldown_until = max(st.cooldown_until, self._clock() + cooldown)
        log.warning("llm provider=%s code=%s", name, code)   # code only: no bodies, no prompts

    def _call(self, p: ProviderConfig, messages, tools, json_mode, temperature, *, timeout: Optional[float] = None) -> LLMResult:
        body: dict[str, Any] = {"model": p.model, "messages": messages, "temperature": temperature}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if json_mode and not tools:
            body["response_format"] = {"type": "json_object"}
        try:
            resp = self._client.post(
                p.url, json=body, timeout=self._timeout if timeout is None else timeout,
                headers={"Authorization": f"Bearer {p.api_key}", "Content-Type": "application/json"})
        except httpx.TimeoutException:
            self._mark(p.name, "timeout", COOLDOWN_SERVER_S)
            raise LLMBadResponse("timeout") from None
        except httpx.HTTPError:
            self._mark(p.name, "network_error", COOLDOWN_SERVER_S)
            raise LLMBadResponse("network_error") from None

        code = resp.status_code
        if code == 429:
            text = resp.text.lower()[:2000]
            default = COOLDOWN_QUOTA_S if ("per day" in text or "daily" in text) else COOLDOWN_RATE_LIMIT_S
            self._mark(p.name, "rate_limited", _retry_after(resp.headers) or default)
            raise LLMBadResponse("rate_limited")
        if code in (401, 403):
            self._mark(p.name, "auth_failed", disable=True)
            raise LLMBadResponse("auth_failed")
        if code == 404:
            self._mark(p.name, "model_not_found", COOLDOWN_MODEL_GONE_S)
            raise LLMBadResponse("model_not_found")
        if code in (400, 422):
            self._mark(p.name, "bad_request")            # this call only: no cooldown
            raise LLMBadResponse("bad_request")
        if code >= 500:
            self._mark(p.name, f"http_{code}", COOLDOWN_SERVER_S)
            raise LLMBadResponse(f"http_{code}")
        if code != 200:
            self._mark(p.name, f"http_{code}", COOLDOWN_SERVER_S)
            raise LLMBadResponse(f"http_{code}")

        try:
            content, calls = _parse(resp.json())
        except ValueError:                       # body is not JSON
            self._mark(p.name, "llm_bad_response", COOLDOWN_SERVER_S)
            raise LLMBadResponse("llm_bad_response") from None
        except LLMBadResponse as exc:
            self._mark(p.name, exc.code, COOLDOWN_SERVER_S)
            raise
        with self._lock:
            self._state[p.name].last_code = None
        return LLMResult(content=content, tool_calls=calls, provider=p.name, model=p.model)


__all__ = ["LLMResult", "LLMRouter", "ToolCall"]
