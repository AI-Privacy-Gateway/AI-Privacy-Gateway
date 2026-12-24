"""F3 scaffold: OCR stays off by default and the image path keeps its pre-F3 behaviour."""
from __future__ import annotations

import base64

import pytest

from app.multimodal import ocr
from app.multimodal.file_type_detector import detect_file_type
from app.multimodal.handlers import HANDLERS
from app.multimodal.handlers.image import ImageHandler
from app.multimodal.ocr import OcrAdapter, OcrUnavailable, StubOcrEngine
from app.multimodal.ocr.adapter import OcrText, box_for_range, normalize_words
from app.multimodal.pipeline import MultimodalPipeline
from app.multimodal.visual import OcrWord, StubVisualDetector, VisualUnavailable
from app.pipeline import engine

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class FakeEngine:
    name = "fake"
    available = True

    def recognize(self, image_path):
        return [
            OcrWord("jane", (1, 2, 11, 12), 0.9, 0, 4),
            OcrWord("doe", (20, 2, 30, 12), 0.9, 5, 8),
        ]


def _write_png(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(PNG)
    return path


def test_ocr_flag_defaults_off(monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", False)
    assert ocr.ocr_enabled() is False


def test_stub_engine_is_explicitly_unavailable():
    with pytest.raises(OcrUnavailable):
        StubOcrEngine().recognize("never-opened.png")
    with pytest.raises(VisualUnavailable):
        StubVisualDetector().detect("never-opened.png")


def test_adapter_joins_words_and_rewrites_offsets():
    text, words = normalize_words(FakeEngine().recognize("x"))
    assert text == "jane doe"
    assert [(w.char_start, w.char_end) for w in words] == [(0, 4), (5, 8)]


def test_adapter_maps_char_offsets_to_pixel_boxes():
    ocr_text = OcrText.from_words(FakeEngine().recognize("x"))
    assert ocr_text.box_for(0, 4) == (1.0, 2.0, 11.0, 12.0)
    assert ocr_text.box_for(5, 8) == (20.0, 2.0, 30.0, 12.0)
    assert ocr_text.box_for(3, 6) == (1.0, 2.0, 30.0, 12.0)
    assert ocr_text.box_for(8, 9) is None
    with pytest.raises(ValueError):
        box_for_range(ocr_text.words, 4, 4)


def test_adapter_delegates_to_the_engine():
    adapter = OcrAdapter(FakeEngine())
    assert adapter.available is True
    assert adapter.extract("x").text == "jane doe"


def test_image_handler_is_registered_and_refuses_when_the_flag_is_off(monkeypatch):
    assert HANDLERS["image"] is ImageHandler
    monkeypatch.setattr(ocr, "OCR_ENABLED", False)
    with pytest.raises(OcrUnavailable):
        ImageHandler().extract("x.png")


def test_file_type_detector_still_identifies_png(tmp_path):
    assert detect_file_type(str(_write_png(tmp_path))) == "image"


def test_flag_off_keeps_the_exact_image_rejection(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", False)
    monkeypatch.setattr(engine, "IMAGE_POLICY", "default")
    result = MultimodalPipeline().process(str(_write_png(tmp_path)))
    assert result["success"] is False
    assert result["error"] == "image_files_need_ocr_not_supported"
    assert result["blockers"] == ["image_file"]


def test_flag_off_warn_mode_still_passes_through_with_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", False)
    monkeypatch.setattr(engine, "IMAGE_POLICY", "warn")
    result = MultimodalPipeline().process(str(_write_png(tmp_path)))
    assert result["success"] is True
    assert result["warnings"] == ["image_not_inspected"]
    assert result["replacements_made"] == 0


def test_flag_on_without_an_ocr_engine_fails_closed(tmp_path, monkeypatch):
    pytest.importorskip("cv2")

    def unavailable():
        raise OcrUnavailable("tesseract_not_installed")

    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "get_engine", unavailable)
    monkeypatch.setattr(engine, "IMAGE_POLICY", "default")
    result = MultimodalPipeline().process(str(_write_png(tmp_path)))
    assert result["success"] is False
    assert result["blockers"] == ["ocr_unavailable"]
    assert result["output_path"] is None
