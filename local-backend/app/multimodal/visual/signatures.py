"""Handwritten signature detection, anchored on OCR cue words (heuristic, no model).

A signature is rarely recognisable text, so OCR alone misses it. This detector looks for a
signature cue among the OCR words ("Signature", "Signed", "توقيع", ...) and, in a window around
the cue, for ink that no confident OCR word explains and that is not a straight rule line. That
ink is reported as a SIGNATURE region.

Known limits (documented in docs/f3-multimodal.md): a signature with no nearby cue word is not
found, and dense handwriting next to a cue can be over-redacted. Over-redaction is the safe side.
"""
from __future__ import annotations

import re
from typing import Sequence

from .types import OcrWord, VisualRegion

_CUE = re.compile(
    r"^(signature|signatures|signed|sign|signatory|sig|"
    r"signé|signe|firma|unterschrift|"
    r"توقيع|التوقيع|توقيعه|الإمضاء|الامضاء|امضاء|إمضاء)[:.\-_]*$",
    re.IGNORECASE,
)
INK_LEVEL = 110          # grey level below which a pixel counts as ink
CONFIDENT_WORD = 0.5     # OCR words at or above this confidence are text, not signature ink


class CueSignatureDetector:
    name = "signature-cue"
    label = "SIGNATURE"
    available = True

    def detect(self, image_path: str) -> list[VisualRegion]:
        # The protocol method has no OCR words to anchor on; the image handler calls
        # `detect_array` with them. Without words there is nothing to anchor: no regions.
        return []

    def detect_array(self, image, words: Sequence[OcrWord], page: int = 0) -> list[VisualRegion]:
        import cv2
        import numpy as np

        cues = [w for w in words if _CUE.match(w.text.strip())]
        if not cues:
            return []
        h, w = image.shape[:2]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        ink = (gray < INK_LEVEL).astype(np.uint8)
        for word in words:                     # confident text is text: remove it from the ink
            if word.confidence >= CONFIDENT_WORD:
                x0, y0, x1, y1 = (int(v) for v in word.bbox)
                ink[max(0, y0 - 2):min(h, y1 + 2), max(0, x0 - 2):min(w, x1 + 2)] = 0
        regions: list[VisualRegion] = []
        for cue in cues:
            x0, y0, x1, y1 = cue.bbox
            lh = max(8.0, y1 - y0)
            rx0, ry0 = int(max(0, x0 - 2 * lh)), int(max(0, y0 - 4 * lh))
            rx1, ry1 = int(min(w, x1 + 14 * lh)), int(min(h, y1 + 3 * lh))
            if rx1 <= rx0 or ry1 <= ry0:
                continue
            roi = ink[ry0:ry1, rx0:rx1].copy()
            # Remove straight rules (the "______" a signature sits on) and table borders.
            long_h = cv2.morphologyEx(roi, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, int(lh * 3)), 1)))
            long_v = cv2.morphologyEx(roi, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(3, int(lh * 3)))))
            roi[(long_h > 0) | (long_v > 0)] = 0
            count, _, stats, _ = cv2.connectedComponentsWithStats(roi, connectivity=8)
            min_area = max(4, int(lh * lh / 25))
            boxes = [stats[i] for i in range(1, count) if stats[i][cv2.CC_STAT_AREA] >= min_area]
            if not boxes:
                continue
            bx0 = min(int(b[cv2.CC_STAT_LEFT]) for b in boxes)
            by0 = min(int(b[cv2.CC_STAT_TOP]) for b in boxes)
            bx1 = max(int(b[cv2.CC_STAT_LEFT] + b[cv2.CC_STAT_WIDTH]) for b in boxes)
            by1 = max(int(b[cv2.CC_STAT_TOP] + b[cv2.CC_STAT_HEIGHT]) for b in boxes)
            ink_px = sum(int(b[cv2.CC_STAT_AREA]) for b in boxes)
            if bx1 - bx0 < lh or ink_px < lh * lh * 0.3:
                continue
            pad = 0.15 * lh
            box = (max(0.0, rx0 + bx0 - pad), max(0.0, ry0 + by0 - pad),
                   min(float(w), rx0 + bx1 + pad), min(float(h), ry0 + by1 + pad))
            regions.append(VisualRegion(page, box, self.label, 0.5, self.name))
        return regions


__all__ = ["CueSignatureDetector"]
