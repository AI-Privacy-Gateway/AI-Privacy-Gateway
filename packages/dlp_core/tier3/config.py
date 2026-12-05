"""Tier 3 settings. Every value is read once at process start and defaults to safe/off.

Tier 3 is a post-merge refiner, not a detector (see docs/adr/0001-refiner-contract.md). It is
non-critical: if the model is missing or slow, the pipeline keeps the spans it already has.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from dlp_core.features import env_flag

DEFAULT_CUES: tuple[str, ...] = (
    "confidential",
    "internal only",
    "do not share",
    "unreleased",
    "under nda",
    "secret",
)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True, slots=True)
class Tier3Config:
    """Configuration for the contextual judge.

    `min_score`/`max_score` define the uncertain Tier 2 band the judge is allowed to review.
    `cue_sentences` are case-insensitive phrases that mark a sentence as worth reviewing.
    """

    enabled: bool = False
    model_path: Optional[str] = None
    timeout_s: float = 1.0
    per_kchar_s: float = 0.2
    max_s: float = 5.0
    file_max_s: float = 30.0
    min_score: float = 0.3
    max_score: float = 0.75
    cue_sentences: tuple[str, ...] = DEFAULT_CUES

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_score <= self.max_score <= 1.0:
            raise ValueError("Tier 3 requires 0 <= min_score <= max_score <= 1")
        if self.timeout_s <= 0 or self.max_s <= 0 or self.file_max_s <= 0:
            raise ValueError("Tier 3 timeouts must be positive")
        if self.per_kchar_s < 0:
            raise ValueError("Tier 3 per_kchar_s must be non-negative")
        if not all(isinstance(cue, str) and cue.strip() for cue in self.cue_sentences):
            raise ValueError("Tier 3 cue sentences must be non-empty strings")

    @classmethod
    def from_env(cls) -> "Tier3Config":
        raw_cues = os.environ.get("DLP_TIER3_CUES")
        cues = (tuple(part.strip() for part in raw_cues.split(",") if part.strip())
                if raw_cues is not None else DEFAULT_CUES)
        return cls(
            enabled=env_flag("DLP_TIER3_ENABLED"),
            model_path=os.environ.get("DLP_TIER3_MODEL") or None,
            timeout_s=_env_float("DLP_TIER3_TIMEOUT_S", 1.0),
            per_kchar_s=_env_float("DLP_TIER3_PER_KCHAR_S", 0.2),
            max_s=_env_float("DLP_TIER3_MAX_S", 5.0),
            file_max_s=_env_float("DLP_TIER3_FILE_MAX_S", 30.0),
            min_score=_env_float("DLP_TIER3_MIN_SCORE", 0.3),
            max_score=_env_float("DLP_TIER3_MAX_SCORE", 0.75),
            cue_sentences=cues,
        )


__all__ = ["DEFAULT_CUES", "Tier3Config"]
