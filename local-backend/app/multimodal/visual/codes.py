"""QR code and 1-D barcode detection and decoding (OpenCV built-ins; no model download).

Decoded payloads are returned so the caller can run them through the text pipeline. A code that
is detected but cannot be decoded has `payload=None`: its content is unknown, so the caller must
redact it rather than pass it through.
"""
from __future__ import annotations

from dataclasses import dataclass

from .types import VisualRegion


@dataclass(frozen=True, slots=True)
class CodeRegion:
    region: VisualRegion
    payload: str | None


def _box(points, width: int, height: int):
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    x0, y0 = max(0.0, min(xs)), max(0.0, min(ys))
    x1, y1 = min(float(width), max(xs)), min(float(height), max(ys))
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def _overlap(a, b) -> float:
    """Intersection over the smaller box."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return 0.0 if smaller <= 0 else ix * iy / smaller


class CodeDetector:
    name = "codes"
    available = True

    def detect(self, image_path: str) -> list[VisualRegion]:
        from .imageio import decode

        with open(image_path, "rb") as handle:
            image, _ = decode(handle.read())
        return [c.region for c in self.detect_array(image)]

    def detect_array(self, image, page: int = 0) -> list[CodeRegion]:
        import cv2

        h, w = image.shape[:2]
        found: list[CodeRegion] = []
        # QR: OpenCV's ArUco-based detector. The classic multi-code detector misses a lone code
        # on a large page (seen with OpenCV 5.1); it is only the fallback for builds without
        # QRCodeDetectorAruco. Both are about the same cost, so only one runs.
        candidates: list[tuple] = []
        make = getattr(cv2, "QRCodeDetectorAruco", None) or cv2.QRCodeDetector
        try:
            ok, payloads, points, _ = make().detectAndDecodeMulti(image)
            if ok and points is not None:
                candidates += list(zip(payloads, points))
        except cv2.error:
            pass
        for payload, quad in candidates:
            box = _box(quad, w, h)
            if box is None:
                continue
            same = next((i for i, c in enumerate(found) if _overlap(c.region.bbox, box) > 0.5), None)
            if same is None:
                found.append(CodeRegion(VisualRegion(page, box, "QR_CODE", 1.0, "opencv-qr"), payload or None))
            elif found[same].payload is None and payload:      # keep the decoded reading
                found[same] = CodeRegion(found[same].region, payload)
        try:
            result = cv2.barcode.BarcodeDetector().detectAndDecodeWithType(image)
        except cv2.error:
            result = None
        # OpenCV 4.8+ returns (ok, infos, types, points); some builds omit the leading flag.
        if result is not None:
            if len(result) == 4:
                ok, infos, _types, quads = result
            else:
                infos, _types, quads = result
                ok = quads is not None
            if ok and quads is not None:
                for payload, quad in zip(infos, quads):
                    box = _box(quad, w, h)
                    if box:
                        found.append(CodeRegion(VisualRegion(page, box, "BARCODE", 1.0, "opencv-barcode"), payload or None))
        return found


__all__ = ["CodeDetector", "CodeRegion"]
