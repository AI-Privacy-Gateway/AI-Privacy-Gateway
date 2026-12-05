"""Visual PII types and detector protocols (F3 scaffold).

The types are dependency-free so the gateway and eval tracks can import them without pulling in
an OCR or ONNX runtime. Heavy detectors are optional extras and must be imported lazily.
"""
from .base import StubVisualDetector, VisualDetector, VisualUnavailable
from .types import BBox, OcrWord, VisualRegion

__all__ = [
    "BBox",
    "OcrWord",
    "StubVisualDetector",
    "VisualDetector",
    "VisualRegion",
    "VisualUnavailable",
]
