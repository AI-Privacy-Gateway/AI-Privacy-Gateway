"""Synthetic fixtures for ocr_native_test_report.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import quoteattr

from ocr_native_test_report import (
    REQUIRED_NATIVE_OCR_TESTS,
    ResultVerificationError,
    verify_report,
)

Case = tuple[str, str, str | None]


def required_cases() -> list[Case]:
    cases: list[Case] = []
    for module, tests in REQUIRED_NATIVE_OCR_TESTS.items():
        for name, count in tests.items():
            if count == 1:
                cases.append((module, name, None))
            else:
                for index in range(count):
                    cases.append((module, f"{name}[case-{index}]", None))
    return cases


def render_report(cases: list[Case], *, include_counters: bool = True) -> str:
    def outcome_xml(outcome: str | None) -> str:
        if outcome == "failure":
            return '<failure message="assertion failed" />'
        if outcome == "error":
            return '<error message="test error" />'
        if outcome == "collection_error":
            return '<error message="collection failure">ImportError</error>'
        if outcome == "skipped":
            return '<skipped message="tesseract not installed" />'
        if outcome == "module_skip":
            return '<skipped message="collection skipped">could not import dependency</skipped>'
        return ""

    failures = sum(outcome == "failure" for _, _, outcome in cases)
    errors = sum(outcome in ("error", "collection_error") for _, _, outcome in cases)
    skipped = sum(outcome in ("skipped", "module_skip") for _, _, outcome in cases)
    counters = ""
    if include_counters:
        counters = (
            f' tests="{len(cases)}" failures="{failures}" errors="{errors}" skipped="{skipped}"'
        )
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<testsuites name="pytest tests">']
    lines.append(f'<testsuite name="pytest"{counters}>')
    for classname, name, outcome in cases:
        child = outcome_xml(outcome)
        attrs = f"classname={quoteattr(classname)} name={quoteattr(name)} time=\"0.001\""
        if child:
            lines.append(f"  <testcase {attrs}>{child}</testcase>")
        else:
            lines.append(f"  <testcase {attrs} />")
    lines.extend(["</testsuite>", "</testsuites>"])
    return "\n".join(lines) + "\n"


class NativeOcrTestReportTests(unittest.TestCase):
    def write_fixture(self, directory: Path, name: str, content: str) -> Path:
        path = directory / name
        path.write_text(content, encoding="utf-8")
        return path

    def write_cases(self, directory: Path, cases: list[Case], *, include_counters: bool = True) -> Path:
        return self.write_fixture(directory, "report.xml", render_report(cases, include_counters=include_counters))

    def test_successful_native_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_cases(Path(temp), required_cases())
            summary = verify_report(path, 0)
            self.assertEqual(summary["verification_result"], "success")
            self.assertEqual(summary["ocr_native_expected"], 5)
            self.assertEqual(summary["ocr_native_mandatory_collected"], 5)
            self.assertEqual(summary["ocr_native_mandatory_passed"], 5)
            self.assertEqual(summary["ocr_native_mandatory_failed"], 0)
            self.assertEqual(summary["ocr_native_mandatory_skipped"], 0)
            self.assertEqual(
                summary["ocr_native_required_tests"],
                [
                    "tests.test_multimodal::test_real_tesseract_and_yunet_mask_a_rendered_card",
                    "tests.test_ocr_failclosed::test_real_tesseract_timeout_raises",
                    "tests.test_ocr_failclosed::test_real_tesseract_writes_nothing_to_the_temp_dir",
                    "tests.test_ocr_pdf::test_real_tesseract_arabic_scan_end_to_end",
                    "tests.test_ocr_pdf::test_real_tesseract_masks_a_rendered_scan",
                ],
            )

    def test_extra_passing_native_regression_test_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = required_cases() + [
                ("tests.test_ocr_pdf", "test_future_native_ocr_regression", None),
            ]
            path = self.write_cases(Path(temp), cases)
            summary = verify_report(path, 0)
            self.assertEqual(summary["verification_result"], "success")
            self.assertEqual(summary["total_passed"], 6)
            self.assertEqual(summary["ocr_native_collected"], 6)

    def test_missing_junit_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ResultVerificationError, "missing"):
                verify_report(Path(temp) / "missing.xml", 0)

    def test_malformed_junit_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "malformed.xml", "<testsuites><testsuite>")
            with self.assertRaisesRegex(ResultVerificationError, "malformed"):
                verify_report(path, 0)

    def test_empty_test_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(
                Path(temp),
                "empty.xml",
                '<testsuites><testsuite name="pytest" tests="0" failures="0" errors="0" skipped="0" /></testsuites>',
            )
            with self.assertRaisesRegex(ResultVerificationError, "zero testcases"):
                verify_report(path, 0)

    def test_missing_mandatory_native_test(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = [
                case
                for case in required_cases()
                if case[:2] != ("tests.test_ocr_pdf", "test_real_tesseract_arabic_scan_end_to_end")
            ]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "omitted required native OCR test"):
                verify_report(path, 0)

    def test_skipped_mandatory_native_test(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = [
                (module, name, "skipped" if name == "test_real_tesseract_masks_a_rendered_scan" else outcome)
                for module, name, outcome in required_cases()
            ]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "skipped unexpectedly"):
                verify_report(path, 0)

    def test_failed_mandatory_native_test(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = [
                (module, name, "failure" if name == "test_real_tesseract_masks_a_rendered_scan" else outcome)
                for module, name, outcome in required_cases()
            ]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(
                ResultVerificationError,
                "test failure.*test_real_tesseract_masks_a_rendered_scan",
            ):
                verify_report(path, 0)

    def test_collection_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases: list[Case] = [("", "tests.test_ocr_pdf", "collection_error")]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "collection error"):
                verify_report(path, 2)

    def test_duplicate_testcase_identifiers(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = required_cases() + required_cases()
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "duplicate testcase identifiers"):
                verify_report(path, 0)

    def test_ambiguous_required_identifier(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = [
                (
                    module,
                    "test_real_tesseract_masks_a_rendered_scan[extra]"
                    if name == "test_real_tesseract_masks_a_rendered_scan"
                    else name,
                    outcome,
                )
                for module, name, outcome in required_cases()
            ]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "ambiguous identifier"):
                verify_report(path, 0)

    def test_nonzero_exit_code_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_cases(Path(temp), required_cases())
            with self.assertRaisesRegex(ResultVerificationError, "unexpected exit code 1"):
                verify_report(path, 1)

    def test_cancelled_or_timed_out_execution_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_cases(Path(temp), required_cases())
            with self.assertRaisesRegex(ResultVerificationError, "timed out"):
                verify_report(path, 0, timed_out=True)
            with self.assertRaisesRegex(ResultVerificationError, "cancelled"):
                verify_report(path, 0, cancelled=True)

    def test_module_level_skip_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases: list[Case] = [("", "tests.test_ocr_pdf", "module_skip")]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "skipped at collection"):
                verify_report(path, 0)

    def test_unexpected_skipped_extra_native_test_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            cases = required_cases() + [
                ("tests.test_ocr_pdf", "test_future_native_ocr_regression", "skipped"),
            ]
            path = self.write_cases(Path(temp), cases)
            with self.assertRaisesRegex(ResultVerificationError, "skipped unexpectedly"):
                verify_report(path, 0)

    def test_inconsistent_junit_counters(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            content = render_report(required_cases(), include_counters=False).replace(
                '<testsuite name="pytest">',
                '<testsuite name="pytest" tests="999" failures="0" errors="0" skipped="0">',
            )
            path = self.write_fixture(Path(temp), "inconsistent.xml", content)
            with self.assertRaisesRegex(ResultVerificationError, "counter is inconsistent"):
                verify_report(path, 0)


if __name__ == "__main__":
    unittest.main()
