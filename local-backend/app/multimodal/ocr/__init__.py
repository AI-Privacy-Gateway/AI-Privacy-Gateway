"""OCR and scanned-page seam (F3 scaffold).

DLP_OCR_ENABLED is off by default. When it is off, the multimodal pipeline keeps the existing
fail-closed behaviour: standalone images are rejected with `image_files_need_ocr_not_supported`
(or passed through with a warning only when the org chose `DLP_IMAGE_POLICY=warn`), and
image-only PDF pages keep their `no_extractable_text` blocker.

The real engine is an optional extra and must be imported lazily inside the engine module.
Importing this package only loads the protocol and the pure-Python adapter.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import time
from typing import Iterator

from dlp_core.features import env_flag

from .adapter import OcrAdapter, OcrText, StubOcrEngine, box_for_range, normalize_words
from .base import OcrEngine, OcrFailed, OcrTimeout, OcrUnavailable

#: Read once at import. Tests monkeypatch this attribute; the pipeline calls `ocr_enabled()`.
OCR_ENABLED = env_flag("DLP_OCR_ENABLED")


def ocr_enabled() -> bool:
    """True only when the operator explicitly enabled OCR. Default off."""
    return OCR_ENABLED


def _env_num(name: str, default: float, lo: float, hi: float) -> float:
    try:
        return min(hi, max(lo, float(os.environ.get(name, default))))
    except ValueError:
        return default


#: Raster resolution for OCR and for the redacted output page.
OCR_DPI = int(_env_num("DLP_OCR_DPI", 300, 100, 600))
#: More scanned pages than this in one file: block instead of OCR-ing for minutes.
OCR_MAX_PAGES = int(_env_num("DLP_OCR_MAX_PAGES", 50, 1, 2000))
#: Pixel cap per page (a poster-sized page is rendered at a lower dpi, never above this).
OCR_MAX_PIXELS = int(_env_num("DLP_OCR_MAX_PIXELS", 40_000_000, 1_000_000, 200_000_000))
#: Below this effective dpi a page is too large to OCR reliably: block it.
OCR_MIN_DPI = 100
#: Wall-clock budget for all OCR of one document: the masking pass AND the verification pass
#: share it (MultimodalPipeline opens one budget per file). Past it the file is blocked
#: (`ocr_timeout`). Each single OCR call is also capped by DLP_OCR_PAGE_TIMEOUT_S (engines.py).
OCR_DOC_TIMEOUT_S = _env_num("DLP_OCR_DOC_TIMEOUT_S", 600, 1, 86_400)

_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar("doppel_ocr_deadline", default=None)


@contextlib.contextmanager
def ocr_budget(seconds: float | None = None) -> Iterator[None]:
    """Open the per-document OCR budget. Nested calls keep the outer (earlier) deadline, so a
    handler called inside the pipeline can never extend the file's budget."""
    deadline = time.monotonic() + (OCR_DOC_TIMEOUT_S if seconds is None else seconds)
    outer = _DEADLINE.get()
    token = _DEADLINE.set(deadline if outer is None else min(outer, deadline))
    try:
        yield
    finally:
        _DEADLINE.reset(token)


def budget_remaining() -> float | None:
    """Seconds left in the current document budget, or None when no budget is open."""
    deadline = _DEADLINE.get()
    return None if deadline is None else deadline - time.monotonic()

_ENGINE = None
_VERIFY_ENGINES = None


def get_engine():
    """The configured engine, built once per process. Raises OcrUnavailable (fail closed)."""
    global _ENGINE
    if _ENGINE is None:
        from .engines import create_engine
        _ENGINE = create_engine()
    return _ENGINE


def get_verify_engines() -> list:
    """Views used to re-read a redacted page. The second, always-denoised Tesseract view sees
    the page differently from the masking pass, so one blind spot is less likely to hide a
    leak in both. DLP_OCR_VERIFY_VIEWS=standard turns it off."""
    global _VERIFY_ENGINES
    if _VERIFY_ENGINES is None:
        engines = [get_engine()]
        views = {v.strip() for v in os.environ.get("DLP_OCR_VERIFY_VIEWS", "standard,denoised").split(",")}
        if "denoised" in views and getattr(engines[0], "name", "") == "tesseract":
            from .engines import TesseractEngine
            engines.append(TesseractEngine(langs=engines[0].langs, denoise_sigma=0.0))
        _VERIFY_ENGINES = engines
    return _VERIFY_ENGINES


def set_engine(engine, verify_engines: list | None = None) -> None:
    """Install an engine (tests, or a host that builds its own). None resets to the default."""
    global _ENGINE, _VERIFY_ENGINES
    _ENGINE = engine
    _VERIFY_ENGINES = verify_engines if verify_engines is not None else ([engine] if engine is not None else None)


__all__ = [
    "OCR_DOC_TIMEOUT_S",
    "OCR_DPI",
    "OcrFailed",
    "OcrTimeout",
    "budget_remaining",
    "ocr_budget",
    "OCR_ENABLED",
    "OCR_MAX_PAGES",
    "get_engine",
    "get_verify_engines",
    "set_engine",
    "OcrAdapter",
    "OcrEngine",
    "OcrText",
    "OcrUnavailable",
    "StubOcrEngine",
    "box_for_range",
    "normalize_words",
    "ocr_enabled",
]
