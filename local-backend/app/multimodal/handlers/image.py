"""Image handler (F3): PNG, JPEG and WebP, behind DLP_OCR_ENABLED.

The pipeline only calls this handler when DLP_OCR_ENABLED is on (off by default, which keeps the
pre-F3 rejection). The image goes through the same raster step as a scanned PDF page
(ocr/raster.py): OCR with the confidence, ink-coverage and digit-guard rules, plus faces,
signatures, QR codes and barcodes. The writer paints every finding into the pixels and
re-encodes the image; `extract_for_verify` re-reads the output with every verification view.

Fail-closed: no OCR engine (`ocr_unavailable`), no visual detector (`visual_unavailable`), low
confidence or coverage, a timeout, an engine error, an unsupported/oversized image
(`parse_failed:<code>`), or a span that maps to no pixels (`ocr_edit_unmappable`) never yield
an uninspected image. `DLP_IMAGE_POLICY=block` still refuses every image (`images_present`).
"""
from __future__ import annotations

from pathlib import Path

from dlp_core.segments import SegmentMaskResult

from ..ocr import OcrUnavailable, ocr_enabled
from ..ocr.raster import raster_boxes
from ..raster_image import paint_image, scan_image
from .base import Extraction


class ImageHandler:
    name = "image"
    file_type = "image"

    def extract(self, path: str) -> Extraction:
        return self._extract(path, verify=False)

    def extract_for_verify(self, path: str) -> Extraction:
        """Re-read a MASKED output with every verification view (see PdfHandler)."""
        return self._extract(path, verify=True)

    def _extract(self, path: str, *, verify: bool) -> Extraction:
        if not ocr_enabled():
            # Defensive: the pipeline checks the flag first. Keeping the check here means a
            # future caller cannot bypass the flag by asking for the handler directly.
            raise OcrUnavailable("ocr_disabled")
        scan = scan_image(Path(path).read_bytes(), 0, verify=verify)
        warnings = list(scan.warnings) + ([] if verify else ["ocr_applied"])
        raster = {0: scan.page} if scan.page is not None else {}
        return Extraction(scan.segs, sorted(set(scan.blockers)), list(dict.fromkeys(warnings)), False,
                          state={"raster": raster, "ocr_scanned_pages": [0], "ocr_verification": scan.verification})

    def write(self, src: str, extraction: Extraction, result: SegmentMaskResult, out: str) -> list[str]:
        from app.multimodal.ocr.redact import UnmappableEdit

        page = extraction.state["raster"][0]
        try:
            boxes = raster_boxes(page, result, 0)
        except UnmappableEdit:
            return ["ocr_edit_unmappable"]
        Path(out).write_bytes(paint_image(Path(src).read_bytes(), page, boxes))
        return []


__all__ = ["ImageHandler"]
