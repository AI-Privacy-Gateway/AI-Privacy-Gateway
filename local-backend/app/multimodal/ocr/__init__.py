"""OCR and scanned-page seam (F3 scaffold).

DLP_OCR_ENABLED is off by default. When it is off, the multimodal pipeline keeps the existing
fail-closed behaviour: standalone images are rejected with `image_files_need_ocr_not_supported`
(or passed through with a warning only when the org chose `DLP_IMAGE_POLICY=warn`), and
image-only PDF pages keep their `no_extractable_text` blocker.

The real engine is an optional extra and must be imported lazily inside the engine module.
Importing this package only loads the protocol and the pure-Python adapter.
"""
from __future__ import annotations

from dlp_core.features import env_flag

from .adapter import OcrAdapter, OcrText, StubOcrEngine, box_for_range, normalize_words
from .base import OcrEngine, OcrUnavailable

#: Read once at import. Tests monkeypatch this attribute; the pipeline calls `ocr_enabled()`.
OCR_ENABLED = env_flag("DLP_OCR_ENABLED")


def ocr_enabled() -> bool:
    """True only when the operator explicitly enabled OCR. Default off."""
    return OCR_ENABLED


__all__ = [
    "OCR_ENABLED",
    "OcrAdapter",
    "OcrEngine",
    "OcrText",
    "OcrUnavailable",
    "StubOcrEngine",
    "box_for_range",
    "normalize_words",
    "ocr_enabled",
]
