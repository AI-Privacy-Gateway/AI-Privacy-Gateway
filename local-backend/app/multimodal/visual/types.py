"""Shared geometry types for OCR and visual detectors.

Step 4 fixes these shapes so the multimodal track (F3) and the gateway track (F6) can build
against them without editing each other's files. They are deliberately plain dataclasses with
no OCR/ONNX dependency: the heavy engines live in optional extras and import these types.

Coordinates are PDF/image pixels with the origin at the top-left: ``bbox = (x0, y0, x1, y1)``
with ``x1 > x0`` and ``y1 > y0``. ``page`` is zero-based. Confidence is always 0..1.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

BBox: TypeAlias = tuple[float, float, float, float]


def _bbox(value: object) -> BBox:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        raise ValueError("bbox must be a 4-tuple (x0, y0, x1, y1)")
    coords = tuple(value)
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in coords):
        raise ValueError("bbox coordinates must be numbers")
    x0, y0, x1, y1 = (float(v) for v in coords)
    if x0 < 0 or y0 < 0:
        raise ValueError("bbox coordinates must be non-negative")
    if x1 <= x0 or y1 <= y0:
        raise ValueError("bbox must satisfy x1 > x0 and y1 > y0")
    return (x0, y0, x1, y1)


def _confidence(value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError("confidence must be a number")
    confidence = float(value)
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    return confidence


@dataclass(frozen=True, slots=True)
class VisualRegion:
    """A non-text detection: a face, signature, QR code or barcode.

    ``source`` names the detector (for example ``yunet`` or ``qrcode``) so a report can explain
    which engine produced the region without exposing the underlying image.
    """

    page: int
    bbox: BBox
    label: str
    confidence: float
    source: str

    def __post_init__(self) -> None:
        if not isinstance(self.page, int) or isinstance(self.page, bool) or self.page < 0:
            raise ValueError("page must be a non-negative integer")
        object.__setattr__(self, "bbox", _bbox(self.bbox))
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("label must be a non-empty string")
        object.__setattr__(self, "label", self.label.strip().upper())
        object.__setattr__(self, "confidence", _confidence(self.confidence))
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("source must be a non-empty string")
        object.__setattr__(self, "source", self.source.strip())


@dataclass(frozen=True, slots=True)
class OcrWord:
    """One OCR word and its position in both the image and the extracted text.

    ``char_start``/``char_end`` are offsets into the concatenated OCR text that the adapter
    hands to the detection pipeline (end-exclusive). The adapter uses them to map a detected
    span back to the union of the words' pixel boxes.
    """

    text: str
    bbox: BBox
    confidence: float
    char_start: int
    char_end: int

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text:
            raise ValueError("text must be a non-empty string")
        object.__setattr__(self, "bbox", _bbox(self.bbox))
        object.__setattr__(self, "confidence", _confidence(self.confidence))
        if not isinstance(self.char_start, int) or isinstance(self.char_start, bool):
            raise ValueError("char_start must be an integer")
        if not isinstance(self.char_end, int) or isinstance(self.char_end, bool):
            raise ValueError("char_end must be an integer")
        if self.char_start < 0 or self.char_end <= self.char_start:
            raise ValueError("char offsets must satisfy 0 <= char_start < char_end")


__all__ = ["BBox", "OcrWord", "VisualRegion"]
