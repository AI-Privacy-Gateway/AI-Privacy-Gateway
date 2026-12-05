"""Contract tests for the visual/OCR geometry types shared with the F3 and F6 tracks."""
from __future__ import annotations

import dataclasses

import pytest

from app.multimodal.visual import OcrWord, VisualRegion


def test_visual_region_normalises_label_and_bbox():
    region = VisualRegion(page=0, bbox=[10, 20, 30, 40], label=" face ",
                          confidence=0.9, source=" yunet ")
    assert region.bbox == (10.0, 20.0, 30.0, 40.0)
    assert region.label == "FACE"
    assert region.source == "yunet"


def test_ocr_word_keeps_text_and_offsets():
    word = OcrWord(text="jane@example.com", bbox=(1, 2, 3, 4),
                   confidence=0.8, char_start=5, char_end=21)
    assert word.text == "jane@example.com"
    assert (word.char_start, word.char_end) == (5, 21)
    assert word.bbox == (1.0, 2.0, 3.0, 4.0)


@pytest.mark.parametrize("kwargs", [
    {"page": -1, "bbox": (0, 0, 1, 1), "label": "FACE", "confidence": 0.5, "source": "x"},
    {"page": 0, "bbox": (1, 0, 1, 1), "label": "FACE", "confidence": 0.5, "source": "x"},
    {"page": 0, "bbox": (0, 0, 0, 1), "label": "FACE", "confidence": 0.5, "source": "x"},
    {"page": 0, "bbox": (0, 0, 1, 1), "label": "", "confidence": 0.5, "source": "x"},
    {"page": 0, "bbox": (0, 0, 1, 1), "label": "FACE", "confidence": 1.5, "source": "x"},
    {"page": 0, "bbox": (0, 0, 1, 1), "label": "FACE", "confidence": 0.5, "source": ""},
])
def test_invalid_visual_regions_are_rejected(kwargs):
    with pytest.raises(ValueError):
        VisualRegion(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {"text": "", "bbox": (0, 0, 1, 1), "confidence": 0.5, "char_start": 0, "char_end": 1},
    {"text": "a", "bbox": (0, 0, 1, 1), "confidence": 0.5, "char_start": 1, "char_end": 1},
    {"text": "a", "bbox": (0, 0, 1, 1), "confidence": 0.5, "char_start": -1, "char_end": 1},
    {"text": "a", "bbox": (0, 0, 1, 1), "confidence": 2, "char_start": 0, "char_end": 1},
    {"text": "a", "bbox": (0, 0, 1, 1), "confidence": 0.5, "char_start": True, "char_end": 1},
])
def test_invalid_ocr_words_are_rejected(kwargs):
    with pytest.raises(ValueError):
        OcrWord(**kwargs)


def test_types_are_frozen():
    region = VisualRegion(0, (0, 0, 1, 1), "FACE", 0.5, "x")
    with pytest.raises(dataclasses.FrozenInstanceError):
        region.label = "OTHER"  # type: ignore[misc]
