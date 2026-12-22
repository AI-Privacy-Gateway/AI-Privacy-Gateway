"""Tests for report-only diagnostic classification and infrastructure failures."""

from __future__ import annotations

import json
import io
import unittest
from contextlib import redirect_stderr
from subprocess import CompletedProcess
from unittest.mock import patch

import quality_report
from quality_report import ToolFailure, classify_mypy, classify_ruff


class QualityReportTests(unittest.TestCase):
    def test_ruff_unformatted_files_are_reportable(self) -> None:
        diagnostic = {
            "code": "unformatted",
            "severity": "error",
            "filename": "/workspace/packages/dlp_core/features.py",
        }
        result = classify_ruff(1, json.dumps([diagnostic]), "")
        self.assertEqual(len(result), 1)

    def test_ruff_clean_run_is_reportable(self) -> None:
        self.assertEqual(classify_ruff(0, "[]", ""), [])

    def test_ruff_execution_failures_are_fatal(self) -> None:
        with self.assertRaises(ToolFailure):
            classify_ruff(2, "configuration error", "")
        with self.assertRaises(ToolFailure):
            classify_ruff(1, "not-json", "")
        with self.assertRaises(ToolFailure):
            classify_ruff(1, "[]", "")

    def test_mypy_type_errors_are_reportable(self) -> None:
        result = classify_mypy(1, "packages/dlp_core/span.py:12: error: bad type [arg-type]", "")
        self.assertEqual(result, [("packages/dlp_core/span.py", "arg-type")])

    def test_mypy_clean_run_is_reportable(self) -> None:
        self.assertEqual(classify_mypy(0, "", ""), [])

    def test_mypy_execution_failures_are_fatal(self) -> None:
        with self.assertRaises(ToolFailure):
            classify_mypy(2, "mypy crashed", "")
        with self.assertRaises(ToolFailure):
            classify_mypy(1, "error: invalid configuration", "")

    def test_report_entry_point_fails_on_ruff_execution_error(self) -> None:
        failed_tool = CompletedProcess([], 2, "invalid configuration", "")
        with patch.object(quality_report, "_run", return_value=failed_tool):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(quality_report.main(), 2)

    def test_report_entry_point_fails_on_mypy_execution_error(self) -> None:
        clean_ruff = CompletedProcess([], 0, "[]", "")
        failed_mypy = CompletedProcess([], 2, "mypy crashed", "")
        with (
            patch.object(quality_report, "_run", side_effect=[clean_ruff, failed_mypy]),
            patch.object(quality_report, "_tracked_python_files", return_value=174),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(quality_report.main(), 2)


if __name__ == "__main__":
    unittest.main()