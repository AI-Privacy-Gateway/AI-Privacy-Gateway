"""Provider catalogue for the free-tier LLM router.

Groq, Gemini and OpenRouter all expose an OpenAI-compatible `/chat/completions`, so one small
HTTP client serves all of them and no vendor SDK is needed.

Everything that changes often is an environment variable (model names on free tiers are renamed
and retired regularly):

    LLM_PROVIDER_ORDER   comma list, default "groq,gemini,openrouter"
    GROQ_API_KEY         GROQ_MODEL         (default llama-3.3-70b-versatile)
    GEMINI_API_KEY       GEMINI_MODEL       (default gemini-2.0-flash)
    OPENROUTER_API_KEY   OPENROUTER_MODEL   (default meta-llama/llama-3.3-70b-instruct:free)

A provider without an API key is simply skipped. Keys are read once, never logged, never returned.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    api_key: str = field(repr=False)     # repr=False: a stray log of the config can't leak the key
    model: str = ""

    @property
    def url(self) -> str:
        return f"{self.base_url.rstrip('/')}/chat/completions"


# name -> (base_url, key env var, model env var, default model)
_CATALOGUE: dict[str, tuple[str, str, str, str]] = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "GROQ_MODEL",
             "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
               "GEMINI_MODEL", "gemini-2.5-flash"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
                   "openrouter/free"),
}
DEFAULT_ORDER = ("groq", "gemini", "openrouter")


def known_providers() -> tuple[str, ...]:
    return tuple(_CATALOGUE)


def providers_from_env() -> list[ProviderConfig]:
    """Configured providers, in the order set by LLM_PROVIDER_ORDER. Unknown names and
    providers without a key are skipped (a typo must not crash startup)."""
    raw = os.environ.get("LLM_PROVIDER_ORDER", "")
    order = [p.strip().lower() for p in raw.split(",") if p.strip()] or list(DEFAULT_ORDER)
    out: list[ProviderConfig] = []
    seen: set[str] = set()
    for name in order:
        if name in seen or name not in _CATALOGUE:
            continue
        seen.add(name)
        base_url, key_env, model_env, default_model = _CATALOGUE[name]
        key = (os.environ.get(key_env) or "").strip()
        if not key:
            continue
        model = (os.environ.get(model_env) or "").strip() or default_model
        out.append(ProviderConfig(name=name, base_url=base_url, api_key=key, model=model))
    return out


__all__ = ["DEFAULT_ORDER", "ProviderConfig", "known_providers", "providers_from_env"]
