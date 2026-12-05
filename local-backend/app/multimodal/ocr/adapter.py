"""Map OCR words to the text pipeline and map detected offsets back to pixel boxes.

The adapter is pure geometry and string handling: it has no OCR/ONNX import. F3's real engine
produces `OcrWord`s; the adapter joins them with single spaces, rewrites the offsets so they
describe that exact joined string, and can then union the boxes of the words covered by a
detected span. That union is what the image/PDF writer redacts.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from app.multimodal.visual.types import BBox, OcrWord

from .base import OcrEngine, OcrUnavailable


class StubOcrEngine:
    """The scaffold engine: explicit, unavailable, and never touches the image."""

    name = "stub"
    available = False
    unavailable_reason = "OcrNotImplemented"

    def recognize(self, image_path: str) -> Sequence[OcrWord]:
        raise OcrUnavailable("ocr")


def normalize_words(words: Sequence[OcrWord]) -> tuple[str, tuple[OcrWord, ...]]:
    """Join words with one space and make their char offsets describe the joined string."""
    text = ""
    normalized: list[OcrWord] = []
    for word in words:
        if not isinstance(word, OcrWord):
            raise TypeError("OCR engines must return OcrWord values")
        if text:
            text += " "
        start = len(text)
        text += word.text
        normalized.append(replace(word, char_start=start, char_end=len(text)))
    return text, tuple(normalized)


def box_for_range(words: Sequence[OcrWord], char_start: int, char_end: int) -> BBox | None:
    """Union the boxes of every word that overlaps `[char_start, char_end)`.

    Returns None when no word overlaps; the caller must treat that as "cannot redact" and fail
    closed rather than guessing a box.
    """
    if char_start < 0 or char_end <= char_start:
        raise ValueError("char range must satisfy 0 <= char_start < char_end")
    covered = [word for word in words if word.char_start < char_end and word.char_end > char_start]
    if not covered:
        return None
    return (
        min(word.bbox[0] for word in covered),
        min(word.bbox[1] for word in covered),
        max(word.bbox[2] for word in covered),
        max(word.bbox[3] for word in covered),
    )


@dataclass(frozen=True, slots=True)
class OcrText:
    """The joined OCR text plus the words whose offsets point into it."""

    text: str
    words: tuple[OcrWord, ...]

    @classmethod
    def from_words(cls, words: Sequence[OcrWord]) -> "OcrText":
        text, normalized = normalize_words(words)
        return cls(text=text, words=normalized)

    def box_for(self, char_start: int, char_end: int) -> BBox | None:
        return box_for_range(self.words, char_start, char_end)


class OcrAdapter:
    """The seam between an OCR engine and the segment masker."""

    def __init__(self, engine: OcrEngine | None = None) -> None:
        self.engine: OcrEngine = engine or StubOcrEngine()

    @property
    def available(self) -> bool:
        return bool(getattr(self.engine, "available", False))

    def extract(self, image_path: str) -> OcrText:
        return OcrText.from_words(self.engine.recognize(image_path))


__all__ = [
    "OcrAdapter",
    "OcrText",
    "StubOcrEngine",
    "box_for_range",
    "normalize_words",
]
