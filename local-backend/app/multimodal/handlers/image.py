"""Image handler scaffold (F3).

The pipeline only calls this handler when DLP_OCR_ENABLED is on. Until F3 implements OCR and
the image writer, extraction raises `OcrUnavailable`; the pipeline maps that to a fail-closed
`parse_failed:OcrUnavailable` result, so an image can never be sent uninspected.
"""
from __future__ import annotations

from dlp_core.segments import SegmentMaskResult

from ..ocr import OcrUnavailable, ocr_enabled
from .base import Extraction


class ImageHandler:
    name = "image"

    def extract(self, path: str) -> Extraction:
        if not ocr_enabled():
            # Defensive: the pipeline checks the flag first. Keeping the check here means a
            # future caller cannot bypass the flag by asking for the handler directly.
            raise OcrUnavailable("ocr_disabled")
        raise OcrUnavailable("ocr")

    def write(self, src: str, extraction: Extraction, result: SegmentMaskResult,
              out: str) -> list[str]:
        raise OcrUnavailable("ocr")


__all__ = ["ImageHandler"]
