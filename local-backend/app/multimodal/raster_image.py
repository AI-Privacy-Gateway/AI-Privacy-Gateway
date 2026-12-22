"""Standalone raster images (PNG, JPEG, WebP) through the shared raster step (ocr/raster.py).

Used by the image handler and for pictures inside .docx/.xlsx. The image is decoded from its
bytes (format sniffed from content, pixel ceiling checked from the header before decoding),
OCR'd and visually inspected in memory, and redacted by painting `REDACTION_FILL` boxes into
the pixels. The output is re-encoded from the pixels, so EXIF/XMP (GPS position, camera serial)
and anything appended after the image data are dropped. Unredacted pixels never touch disk.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

from app.multimodal import ocr as ocr_cfg
from app.multimodal.ocr.base import OcrUnavailable
from app.multimodal.ocr.raster import RasterOutcome, RasterPage, ocr_raster
from app.multimodal.ocr.redact import REDACTION_FILL

#: Images carry no reliable physical size. Ink coverage judges text sizes in points, so it needs
#: a resolution; 150 makes 12-60 px text count as text, which covers screenshots and scans.
DEFAULT_IMAGE_DPI = 150


def image_dpi() -> int:
    try:
        return min(600, max(72, int(os.environ.get("DLP_IMAGE_OCR_DPI", DEFAULT_IMAGE_DPI))))
    except ValueError:
        return DEFAULT_IMAGE_DPI


@dataclass
class ImageScan:
    fmt: str
    outcome: RasterOutcome
    segs: list = field(default_factory=list)
    blockers: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    verification: list = field(default_factory=list)

    @property
    def page(self) -> RasterPage | None:
        return self.outcome.page

    def __repr__(self) -> str:      # never expose text
        return f"ImageScan(fmt={self.fmt}, segments={len(self.segs)}, blockers={self.blockers})"


def scan_image(data: bytes, pid, *, verify: bool, visual: str = "required",
               unavailable_blockers: tuple = ("ocr_unavailable",)) -> ImageScan:
    """Decode + OCR + visual detection. Raises ImageFormatError (a ValueError with a machine
    code) for unsupported, unreadable or oversized images; everything else is a blocker."""
    import cv2

    from app.multimodal.visual.imageio import decode

    bgr, fmt = decode(data)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    scan = ImageScan(fmt, RasterOutcome())
    try:
        engines = ocr_cfg.get_verify_engines() if verify else [ocr_cfg.get_engine()]
    except OcrUnavailable:
        scan.blockers.extend(unavailable_blockers)
        scan.outcome.stop = True
        return scan
    scan.outcome = ocr_raster(rgb, pid, image_dpi(), engines, scan.segs, scan.blockers, scan.warnings,
                              scan.verification, verify=verify, digest=hashlib.sha256(data).hexdigest(),
                              visual=visual, unavailable_blockers=unavailable_blockers, allow_no_text=True)
    return scan


def paint_image(data: bytes, page: RasterPage, boxes) -> bytes:
    """Paint `boxes` over the image and re-encode it in its own format."""
    import cv2

    from app.multimodal.visual.imageio import decode, encode

    if hashlib.sha256(data).hexdigest() != page.digest:
        raise RuntimeError("image_changed_between_scan_and_write")
    bgr, fmt = decode(data)
    h, w = bgr.shape[:2]
    fill = tuple(int(c) for c in reversed(REDACTION_FILL))
    for x0, y0, x1, y1 in boxes:
        cv2.rectangle(bgr, (max(0, int(x0)), max(0, int(y0))),
                      (min(w - 1, int(x1 + 0.999)), min(h - 1, int(y1 + 0.999))), fill, thickness=-1)
    return encode(bgr, fmt)


__all__ = ["DEFAULT_IMAGE_DPI", "ImageScan", "image_dpi", "paint_image", "scan_image"]
