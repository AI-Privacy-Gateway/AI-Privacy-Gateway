"""Tier 3 contextual judge scaffold.

F1 replaces `Tier3Judge.refine` with the pinned local-model call. Until then the judge is
explicitly unavailable, so the pipeline reports `unavailable` and keeps every pre-refiner span.
It never returns an empty suppression list by accident: a stub that claims success would make
the refiner look healthy while doing nothing.
"""
from __future__ import annotations

from typing import Sequence

from dlp_core.detection import (
    MergedSpan,
    RefinerResult,
    RefinerSpec,
    RefinerUnavailable,
)

from .config import Tier3Config


class Tier3Judge:
    """The F1 seam. It is a refiner, so it can only suppress model-only FAKER spans."""

    available = False
    unavailable_reason = "Tier3NotImplemented"

    def __init__(self, config: Tier3Config | None = None) -> None:
        self.config = config or Tier3Config.from_env()

    @property
    def name(self) -> str:
        return "tier3"

    def refine(self, text: str, spans: Sequence[MergedSpan]) -> RefinerResult:
        # The text is deliberately unused: this stub must not touch or log it.
        raise RefinerUnavailable("tier3")


def build_spec(config: Tier3Config | None = None) -> RefinerSpec:
    """Build the pipeline spec with Tier 3's own budget. Called only when the flag is on."""
    cfg = config or Tier3Config.from_env()
    return RefinerSpec(
        Tier3Judge(cfg),
        timeout_s=cfg.timeout_s,
        per_kchar_s=cfg.per_kchar_s,
        max_s=cfg.max_s,
        file_max_s=cfg.file_max_s,
    )


__all__ = ["Tier3Judge", "build_spec"]
