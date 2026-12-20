"""F3 metrics on the shared observability registry (names per docs/observability.md).

Metadata only: stage latencies, label/source counts. Never text, payloads or coordinates.
Every function swallows its own errors: metrics must never change a masking result.
"""
from __future__ import annotations

import time
from typing import Iterable

_FAMILIES: dict | None = None


def _families() -> dict | None:
    global _FAMILIES
    if _FAMILIES is None:
        try:
            from app.observability.metrics import REGISTRY
            _FAMILIES = {
                "ocr": REGISTRY.histogram("doppel_ocr_duration_seconds", "OCR latency per call.", ("status",)),
                "visual": REGISTRY.histogram("doppel_visual_duration_seconds",
                                             "Latency of each F3 visual detection stage.", ("stage",)),
                "regions": REGISTRY.counter("doppel_visual_regions_total",
                                            "Faces, signatures and codes found, by label and source.",
                                            ("label", "source")),
            }
        except Exception:  # noqa: BLE001
            return None
    return _FAMILIES


def observe(stage: str, started: float, regions: Iterable = ()) -> None:
    families = _families()
    if families is None:
        return
    try:
        families["visual"].observe(time.perf_counter() - started, stage=stage)
        for region in regions:
            families["regions"].inc(label=region.label, source=region.source)
    except Exception:  # noqa: BLE001
        pass


def observe_ocr(started: float, status: str) -> None:
    families = _families()
    if families is None:
        return
    try:
        families["ocr"].observe(time.perf_counter() - started, status=status)
    except Exception:  # noqa: BLE001
        pass


__all__ = ["observe", "observe_ocr"]
