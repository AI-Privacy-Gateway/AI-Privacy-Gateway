"""Synthetic fixtures for ocr_runtime_smoke.py (no native Tesseract required)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ocr_runtime_smoke import (
    ARABIC_TEXT,
    ENGLISH_TEXT,
    RuntimeSmokeError,
    normalize_text,
    run_smoke,
    text_tokens,
)


class FakeWord:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeEngine:
    def __init__(self, langs: str, words=(), *, fail: bool = False) -> None:
        self.name = "tesseract"
        self.version = "5.3.4"
        self.langs = langs
        self.available = True
        self._words = list(words)
        self._fail = fail

    def recognize(self, image):
        if self._fail:
            raise RuntimeError("tesseract invocation failed")
        return [FakeWord(word) for word in self._words]


class RuntimeSmokeTests(unittest.TestCase):
    def valid_inputs(self, *, arabic_words=None, english_words=None, fail_language=None):
        def engine_factory(language):
            if language == fail_language:
                raise RuntimeSmokeError(
                    f"production Tesseract engine initialization failed for {language}: RuntimeError: bad"
                )
            if language == "eng":
                words = english_words if english_words is not None else ENGLISH_TEXT.split()
            else:
                words = arabic_words if arabic_words is not None else ARABIC_TEXT.split()
            return FakeEngine(language, words)

        return {
            "font_path_provider": lambda name: "/synthetic/DejaVuSans.ttf",
            "renderer": lambda text, name: f"image:{name}:{len(text)}",
            "engine_factory": engine_factory,
        }

    def test_valid_english_and_arabic_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            summary_path = Path(temp) / "ocr-smoke-summary.json"
            code, summary = run_smoke(summary_path=str(summary_path), **self.valid_inputs())
            self.assertEqual(code, 0)
            self.assertEqual(summary["status"], "success")
            self.assertEqual(summary["verification_result"], "success")
            self.assertTrue(all(summary["checks"].values()))
            self.assertTrue(summary["results"]["english"]["passed"])
            self.assertTrue(summary["results"]["arabic"]["passed"])
            self.assertEqual(summary["results"]["english"]["expected_token_count"], 5)
            self.assertEqual(summary["results"]["arabic"]["expected_token_count"], 2)
            serialized = summary_path.read_text(encoding="utf-8")
            self.assertNotIn(ENGLISH_TEXT, serialized)
            self.assertNotIn(ARABIC_TEXT, serialized)
            stored = json.loads(serialized)
            self.assertEqual(stored["verification_result"], "success")

    def test_failed_english_smoke_check(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            inputs = self.valid_inputs(english_words=["unrelated"])
            code, summary = run_smoke(summary_path=str(Path(temp) / "summary.json"), **inputs)
            self.assertEqual(code, 1)
            self.assertIn("English synthetic OCR smoke text was not recognized as expected", summary["error"])
            self.assertFalse(summary["checks"]["english_recognized"])
            self.assertTrue(summary["checks"]["english_rendered"])
            self.assertNotIn("unrelated", summary["error"])

    def test_failed_arabic_smoke_check(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            summary_path = Path(temp) / "summary.json"
            inputs = self.valid_inputs(arabic_words=["كلمة", "أخرى"])
            code, summary = run_smoke(summary_path=str(summary_path), **inputs)
            self.assertEqual(code, 1)
            self.assertIn("Arabic synthetic OCR smoke text was not recognized as expected", summary["error"])
            self.assertTrue(summary["checks"]["english_recognized"])
            self.assertFalse(summary["checks"]["arabic_recognized"])
            self.assertEqual(json.loads(summary_path.read_text(encoding="utf-8"))["verification_result"], "failure")

    def test_missing_required_font(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            inputs = self.valid_inputs()

            def missing_font(name):
                raise RuntimeSmokeError(f"required OCR font is unavailable: {name}")

            inputs["font_path_provider"] = missing_font
            code, summary = run_smoke(summary_path=str(Path(temp) / "summary.json"), **inputs)
            self.assertEqual(code, 1)
            self.assertIn("required OCR font", summary["error"])
            self.assertFalse(summary["checks"]["required_font_available"])

    def test_rendering_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            summary_path = Path(temp) / "summary.json"
            inputs = self.valid_inputs()

            def broken_renderer(text, name):
                raise RuntimeError("cannot rasterize")

            inputs["renderer"] = broken_renderer
            code, summary = run_smoke(summary_path=str(summary_path), **inputs)
            self.assertEqual(code, 1)
            self.assertIn("rendering failed", summary["error"])
            self.assertFalse(summary["checks"]["english_rendered"])
            self.assertEqual(json.loads(summary_path.read_text(encoding="utf-8"))["verification_result"], "failure")

    def test_engine_initialization_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            summary_path = Path(temp) / "summary.json"
            inputs = self.valid_inputs(fail_language="eng")
            code, summary = run_smoke(summary_path=str(summary_path), **inputs)
            self.assertEqual(code, 1)
            self.assertIn("production Tesseract engine initialization failed for eng", summary["error"])
            self.assertFalse(summary["checks"]["production_engine_invoked"])
            self.assertEqual(json.loads(summary_path.read_text(encoding="utf-8"))["verification_result"], "failure")

    def test_engine_invocation_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            summary_path = Path(temp) / "summary.json"
            inputs = self.valid_inputs()

            def engine_factory(language):
                return FakeEngine(language, fail=True)

            inputs["engine_factory"] = engine_factory
            code, summary = run_smoke(summary_path=str(summary_path), **inputs)
            self.assertEqual(code, 1)
            self.assertIn("OCR invocation through the production Tesseract engine failed", summary["error"])
            self.assertFalse(summary["checks"]["production_engine_invoked"])
            self.assertEqual(json.loads(summary_path.read_text(encoding="utf-8"))["verification_result"], "failure")

    def test_text_normalization_handles_bidi_diacritics_and_case(self) -> None:
        self.assertEqual(normalize_text("  Doppel\tOCR  "), "doppel ocr")
        self.assertEqual(text_tokens("مرحباً بالعالم\u200f"), ["مرحبا", "بالعالم"])
        self.assertEqual(text_tokens("السلام عليكم"), ["السلام", "عليكم"])
        self.assertEqual(text_tokens("OCR-Check: 123"), ["ocr", "check", "123"])


if __name__ == "__main__":
    unittest.main()
