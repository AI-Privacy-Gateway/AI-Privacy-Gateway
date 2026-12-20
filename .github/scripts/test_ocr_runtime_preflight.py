"""Synthetic fixtures for ocr_runtime_preflight.py (no native Tesseract required)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ocr_runtime_preflight import (
    RuntimePreflightError,
    parse_language_list_output,
    parse_tesseract_version_output,
    run_preflight,
)


class FakeWrapper:
    __version__ = "0.3.13"

    def get_tesseract_version(self):
        return "5.3.4"

    def get_languages(self, config=""):
        return ["ara", "eng", "osd"]


class FakeEngine:
    name = "tesseract"
    available = True
    langs = "eng+ara"
    version = "5.3.4"

    def recognize(self, image):
        return []


class GoodCommandRunner:
    def __init__(self, tessdata_dir: Path, version: str = "5.3.4", leptonica: str = "1.82.0", languages=("ara", "eng", "osd")):
        self.tessdata_dir = tessdata_dir
        self.version = version
        self.leptonica = leptonica
        self.languages = list(languages)

    def __call__(self, command, timeout=30):
        if command[1] == "--version":
            return SimpleNamespace(
                returncode=0,
                stdout=f"tesseract {self.version}\n leptonica-{self.leptonica}\n",
                stderr="",
            )
        if command[1] == "--list-langs":
            joined = "\n".join(self.languages)
            return SimpleNamespace(
                returncode=0,
                stdout=(
                    f'List of available languages in "{self.tessdata_dir}/" '
                    f"({len(self.languages)}):\n{joined}\n"
                ),
                stderr="",
            )
        raise AssertionError(f"unexpected command: {command}")


class RuntimePreflightTests(unittest.TestCase):
    def make_fakes(self, directory: Path, **overrides):
        tessdata_dir = directory / "tessdata"
        tessdata_dir.mkdir()
        (tessdata_dir / "eng.traineddata").write_bytes(b"english-traineddata")
        (tessdata_dir / "ara.traineddata").write_bytes(b"arabic-traineddata")
        (tessdata_dir / "osd.traineddata").write_bytes(b"osd-traineddata")
        font_path = directory / "DejaVuSans.ttf"
        font_path.write_bytes(b"synthetic-font")
        fakes = {
            "executable_lookup": lambda name: "/usr/bin/tesseract",
            "command_runner": GoodCommandRunner(tessdata_dir),
            "font_loader": lambda name: str(font_path),
            "wrapper_loader": lambda: FakeWrapper(),
            "engine_factory": lambda: FakeEngine(),
            "engine_ocr_checker": lambda engine, font_name: {
                "word_count": 2,
                "latin_script": True,
                "arabic_script": True,
            },
            "platform_collector": lambda: {
                "os": "Ubuntu 24.04.1 LTS",
                "os_id": "ubuntu",
                "os_version_id": "24.04",
                "kernel": "6.8.0",
                "architecture": "x86_64",
                "image_os": "ubuntu24",
                "image_version": "20261201.1",
            },
            "package_collector": lambda: {
                "tesseract-ocr": "5.3.4-1build5",
                "libtesseract5": "5.3.4-1build5",
                "liblept5": "1.82.0-3build4",
                "tesseract-ocr-eng": "1:4.1.0-2",
                "tesseract-ocr-ara": "1:4.1.0-2",
                "fonts-dejavu-core": "2.37-8",
            },
        }
        fakes.update(overrides)
        return fakes, tessdata_dir, font_path

    def test_valid_native_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, tessdata_dir, font_path = self.make_fakes(directory)
            summary_path = directory / "ocr-runtime-summary.json"
            code, summary = run_preflight(
                "5.3.4",
                summary_path=str(summary_path),
                package_source="Ubuntu 24.04 official archive via apt-get",
                **fakes,
            )
            self.assertEqual(code, 0)
            self.assertEqual(summary["status"], "success")
            self.assertEqual(summary["verification_result"], "success")
            self.assertTrue(all(summary["checks"].values()))
            self.assertEqual(summary["tesseract"]["version"], "5.3.4")
            self.assertEqual(summary["tesseract"]["leptonica_version"], "1.82.0")
            self.assertEqual(summary["native_package_source"], "Ubuntu 24.04 official archive via apt-get")
            self.assertEqual(summary["native_packages"]["tesseract-ocr"], "5.3.4-1build5")
            self.assertEqual(summary["runner"]["architecture"], "x86_64")
            self.assertEqual(summary["languages"]["english"]["traineddata_path"], str(tessdata_dir / "eng.traineddata"))
            self.assertEqual(
                summary["languages"]["english"]["sha256"],
                hashlib.sha256(b"english-traineddata").hexdigest(),
            )
            self.assertEqual(
                summary["languages"]["arabic"]["sha256"],
                hashlib.sha256(b"arabic-traineddata").hexdigest(),
            )
            self.assertEqual(summary["font"]["path"], str(font_path))
            self.assertEqual(summary["wrapper"]["version"], "0.3.13")
            self.assertEqual(summary["engine"]["langs"], "eng+ara")
            self.assertTrue(summary["ocr_execution"]["succeeded"])
            self.assertIn("Pillow", summary["python"]["packages"])
            self.assertIn("pytesseract", summary["python"]["packages"])
            stored = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(stored["verification_result"], "success")
            self.assertIsNone(stored["error"])

    def test_unapproved_expected_version_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, _, _ = self.make_fakes(directory)
            code, summary = run_preflight("5.4.0", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("unsupported expected Tesseract version policy: 5.4.0", summary["error"])
            self.assertEqual(summary["checks"], {name: False for name in summary["checks"]})

    def test_missing_executable(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, _, _ = self.make_fakes(directory, executable_lookup=lambda name: None)
            code, summary = run_preflight("5.3.4", summary_path=str(directory / "summary.json"), **fakes)
            self.assertEqual(code, 1)
            self.assertEqual(summary["status"], "failure")
            self.assertIn("Tesseract executable was not found", summary["error"])
            self.assertFalse(summary["checks"]["tesseract_executable"])

    def test_unsupported_runtime_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, returned_dir, _ = self.make_fakes(directory)
            fakes["command_runner"] = GoodCommandRunner(
                returned_dir, version="5.5.0", leptonica="1.86.0"
            )
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("unsupported Tesseract runtime version: 5.5.0; expected 5.3.4", summary["error"])
            self.assertEqual(summary["tesseract"]["version"], "5.5.0")
            self.assertFalse(summary["checks"]["tesseract_version_policy"])

    def test_missing_english_language_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, returned_dir, _ = self.make_fakes(directory)
            fakes["command_runner"] = GoodCommandRunner(returned_dir, languages=("ara", "osd"))
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("missing required Tesseract language data: eng", summary["error"])
            self.assertFalse(summary["checks"]["english_language_data"])
            self.assertTrue(summary["checks"]["arabic_language_data"])

    def test_missing_arabic_language_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, returned_dir, _ = self.make_fakes(directory)
            fakes["command_runner"] = GoodCommandRunner(returned_dir, languages=("eng", "osd"))
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("missing required Tesseract language data: ara", summary["error"])
            self.assertTrue(summary["checks"]["english_language_data"])
            self.assertFalse(summary["checks"]["arabic_language_data"])

    def test_missing_arabic_traineddata_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, returned_dir, _ = self.make_fakes(directory)
            (returned_dir / "ara.traineddata").unlink()
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("required Arabic traineddata file is missing", summary["error"])
            self.assertFalse(summary["checks"]["arabic_language_data"])

    def test_missing_required_font(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)

            def missing_font(name):
                raise RuntimePreflightError(f"required OCR font is unavailable: {name}")

            fakes, _, _ = self.make_fakes(directory, font_loader=missing_font)
            code, summary = run_preflight("5.3.4", summary_path=str(directory / "summary.json"), **fakes)
            self.assertEqual(code, 1)
            self.assertIn("required OCR font", summary["error"])
            self.assertFalse(summary["checks"]["required_font"])

    def test_wrapper_import_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)

            def missing_wrapper():
                raise RuntimePreflightError("pytesseract wrapper is unavailable: No module named pytesseract")

            fakes, _, _ = self.make_fakes(directory, wrapper_loader=missing_wrapper)
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("pytesseract wrapper is unavailable", summary["error"])
            self.assertFalse(summary["checks"]["pytesseract_communication"])

    def test_wrapper_communication_failure(self) -> None:
        class BrokenWrapper(FakeWrapper):
            def get_tesseract_version(self):
                raise RuntimeError("cannot start tesseract")

        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fakes, _, _ = self.make_fakes(directory, wrapper_loader=lambda: BrokenWrapper())
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("pytesseract could not communicate with Tesseract", summary["error"])
            self.assertFalse(summary["wrapper"]["communication_ok"])

    def test_engine_initialization_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)

            def broken_engine():
                raise RuntimePreflightError(
                    "production Tesseract engine initialization failed: RuntimeError: bad engine"
                )

            fakes, _, _ = self.make_fakes(directory, engine_factory=broken_engine)
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("production Tesseract engine initialization failed", summary["error"])
            self.assertFalse(summary["checks"]["engine_initialization"])

    def test_engine_execution_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)

            def failed_execution(engine, font_name):
                raise RuntimePreflightError("OCR execution with eng+ara failed: RuntimeError: recognition failed")

            fakes, _, _ = self.make_fakes(directory, engine_ocr_checker=failed_execution)
            code, summary = run_preflight("5.3.4", **fakes)
            self.assertEqual(code, 1)
            self.assertIn("OCR execution with eng+ara failed", summary["error"])
            self.assertFalse(summary["checks"]["ocr_execution_both_languages"])

    def test_parse_helpers(self) -> None:
        version, leptonica = parse_tesseract_version_output("tesseract 5.3.4\n leptonica-1.82.0\n")
        self.assertEqual((version, leptonica), ("5.3.4", "1.82.0"))
        directory, languages = parse_language_list_output(
            'List of available languages in "/usr/share/tesseract-ocr/5/tessdata/" (2):\neng\nara\n'
        )
        self.assertEqual(directory, "/usr/share/tesseract-ocr/5/tessdata/")
        self.assertEqual(languages, ["eng", "ara"])
        with self.assertRaisesRegex(RuntimePreflightError, "Tesseract version"):
            parse_tesseract_version_output("unexpected output")


if __name__ == "__main__":
    unittest.main()
