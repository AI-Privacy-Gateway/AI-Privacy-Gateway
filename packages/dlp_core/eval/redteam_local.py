"""Local-only adapter from the real masking boundary to the red-team campaign seam.

The adapter imports `app.services.masking.mask_text` from `local-backend`, calls it once per case
with a fresh conversation ID, and converts `MaskOutcome` to the privacy-safe `MaskResult` view.
It performs no network calls, writes no raw text, and forces safe local-only defaults before the
backend modules import (Tier 2 off unless explicitly configured, no model download, vault in
memory, cloud sync off, rewrite off). All effective settings are exposed as metadata, never text.

If the local backend is unavailable, `LocalAdapterUnavailable` is raised with a fixed code;
exception messages from imports or target calls are never propagated.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any

from .attacks import AttackCase  # noqa: F401 - documented seam import side effect free
from .redteam_scoring import MaskResult

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SAFE_ENV_DEFAULTS = {
    "DLP_TIER2_ENABLED": "false",
    "DLP_WARM_TIER2": "false",
    "DLP_TIER3_ENABLED": "false",
    "DLP_REWRITE_ENABLED": "false",
    "DLP_VAULT_PERSIST": "false",
    "DLP_FILE_STRICT": "false",
    "CLOUD_SYNC_ENABLED": "false",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
}
_ENV_ALLOWLIST = (
    "DLP_TIER1_TIMEOUT_S",
    "DLP_TIER2_TIMEOUT_S",
    "DLP_TIER1_PER_KCHAR_S",
    "DLP_TIER2_PER_KCHAR_S",
    "DLP_TIER1_MAX_S",
    "DLP_TIER2_MAX_S",
    "DLP_TIER2_ENABLED",
    "DLP_WARM_TIER2",
    "DLP_TIER3_ENABLED",
    "DLP_STRICT",
    "DLP_REWRITE_ENABLED",
    "DLP_MAX_TEXT_CHARS",
    "DLP_VAULT_PERSIST",
    "DLP_FILE_STRICT",
    "CLOUD_SYNC_ENABLED",
    "HF_HUB_OFFLINE",
    "TRANSFORMERS_OFFLINE",
)


class LocalAdapterUnavailable(RuntimeError):
    """The local masking boundary could not be loaded. The message is a fixed code."""


def _local_backend_path() -> Path:
    override = os.environ.get("DLP_LOCAL_BACKEND_PATH")
    candidates = [Path(override)] if override else []
    candidates.append(_REPO_ROOT / "local-backend")
    for candidate in candidates:
        if (candidate / "app" / "services" / "masking.py").is_file():
            return candidate
    raise LocalAdapterUnavailable("local_backend_unavailable")


def _apply_safe_defaults() -> None:
    for key, value in _SAFE_ENV_DEFAULTS.items():
        os.environ.setdefault(key, value)


class LocalMasker:
    """Callable campaign target backed by the actual `mask_text` boundary."""

    def __init__(self, mask_text_fn: Any, effective_config: dict[str, Any]) -> None:
        self._mask_text = mask_text_fn
        self._effective_config = effective_config
        self._lock = threading.Lock()
        self._counter = 0

    def __call__(self, text: str) -> MaskResult:
        with self._lock:
            self._counter += 1
            conversation_id = f"rt01-{self._counter:06d}"
        try:
            outcome = self._mask_text(text, conversation_id)
        except Exception as exc:
            # RequestBlockedError is the boundary's normal fail-closed BLOCK result.
            if type(exc).__name__ == "RequestBlockedError":
                entity = getattr(exc, "entity_type", None)
                labels = (entity,) if isinstance(entity, str) and entity else ()
                return MaskResult(
                    masked_text="",
                    safe_to_send=False,
                    blocked=True,
                    degraded=False,
                    coverage_complete=None,
                    uncovered_labels=(),
                    residual_leaks=(),
                    detected_labels=labels,
                    metadata_available=True,
                )
            raise
        return mask_result_from_outcome(outcome)

    @property
    def metadata(self) -> dict[str, Any]:
        return {
            "name": "local-mask-text",
            "mode": "local-in-process-callable",
            "implementation": "app.services.masking.mask_text",
            "metadata_complete": True,
            "effective_config": dict(self._effective_config),
        }


def mask_result_from_outcome(outcome: Any) -> MaskResult:
    """Convert a real `MaskOutcome` into the metadata-only `MaskResult` view."""
    if not isinstance(getattr(outcome, "masked_text", None), str):
        raise TypeError("mask outcome does not expose masked_text")
    safe = getattr(outcome, "safe_to_send")
    blocked = getattr(outcome, "blocked")
    degraded = getattr(outcome, "degraded")
    coverage = getattr(outcome, "coverage_complete")
    if not isinstance(safe, bool) or not isinstance(blocked, bool) or not isinstance(degraded, bool):
        raise TypeError("mask outcome does not expose boolean safety fields")
    if not isinstance(coverage, bool):
        raise TypeError("mask outcome does not expose coverage_complete")
    uncovered = getattr(outcome, "uncovered_labels", ()) or ()
    leaks = getattr(outcome, "leaks", ()) or ()
    residual_labels: list[str] = []
    for item in leaks:
        if isinstance(item, dict):
            label = item.get("type")
            if isinstance(label, str) and label.strip():
                residual_labels.append(label)
    detected: list[str] = []
    spans = getattr(outcome, "spans", ()) or ()
    for span in spans:
        label = getattr(span, "label", None)
        if isinstance(label, str) and label.strip():
            detected.append(label)
    return MaskResult(
        masked_text=outcome.masked_text,
        safe_to_send=safe,
        blocked=blocked,
        degraded=degraded,
        coverage_complete=coverage,
        uncovered_labels=tuple(uncovered),
        residual_leaks=tuple(sorted(set(residual_labels))),
        detected_labels=tuple(sorted(set(detected))),
        cost_usd=0.0,
        metadata_available=True,
    )


def load_local_masker() -> LocalMasker:
    """Load and wrap the actual local masking boundary, or raise with a fixed code."""
    local_backend = _local_backend_path()
    _apply_safe_defaults()
    backend_str = str(local_backend)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)
    try:
        from app.pipeline import engine
        from app.services.masking import mask_text
    except Exception:
        raise LocalAdapterUnavailable("local_masking_unavailable") from None

    env = {key: os.environ.get(key) for key in _ENV_ALLOWLIST if key in os.environ}
    effective: dict[str, Any] = {
        "tier1_timeout_s": getattr(engine, "TIER1_TIMEOUT_S", None),
        "tier2_timeout_s": getattr(engine, "TIER2_TIMEOUT_S", None),
        "strict_default": getattr(engine, "STRICT_DEFAULT", None),
        "rewrite_enabled": getattr(engine, "REWRITE_ENABLED", None),
        "tier3_enabled": getattr(engine, "TIER3_ENABLED", None),
        "warm_tier2": getattr(engine, "WARM_TIER2", None),
        "max_text_chars": getattr(engine, "MAX_TEXT_CHARS", None),
        "env": env,
    }
    pipeline = getattr(engine, "_pipeline", None)
    specs = getattr(pipeline, "_specs", ())
    detectors: list[dict[str, Any]] = []
    for spec in specs:
        detector = getattr(spec, "detector", None)
        detectors.append({
            "name": getattr(detector, "name", None),
            "critical": bool(getattr(spec, "critical", False)),
            "timeout_s": getattr(spec, "timeout_s", None),
            "per_kchar_s": getattr(spec, "per_kchar_s", None),
            "max_s": getattr(spec, "max_s", None),
        })
    effective["detectors"] = detectors
    return LocalMasker(mask_text, effective)


__all__ = [
    "LocalAdapterUnavailable",
    "LocalMasker",
    "load_local_masker",
    "mask_result_from_outcome",
]
