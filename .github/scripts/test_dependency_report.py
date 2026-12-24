"""Synthetic fixtures for dependency audit reporting and failure classification."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import dependency_report
from dependency_report import ScanFailure, classify_npm_audit, classify_pip_audit


class DependencyReportTests(unittest.TestCase):
    def test_pip_clean(self) -> None:
        result = classify_pip_audit(0, json.dumps({"dependencies": [{"name": "fastapi", "version": "1", "vulns": []}]}), "")
        self.assertEqual(result["status"], "clean")

    def test_pip_vulnerabilities(self) -> None:
        output = {"dependencies": [{"name": "setuptools", "version": "78", "vulns": [{"id": "PYSEC-1", "fix_versions": ["78.1.1"]}]}]}
        result = classify_pip_audit(1, json.dumps(output), "")
        self.assertEqual(result["status"], "vulnerabilities")

    def test_pip_invalid_output(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_pip_audit(1, "not-json", "")

    def test_pip_malformed_dependency_entry_is_fatal(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_pip_audit(0, json.dumps({"dependencies": ["fastapi"]}), "")

    def test_pip_malformed_vulnerability_entry_is_fatal(self) -> None:
        output = {"dependencies": [{"name": "x", "version": "1", "vulns": ["PYSEC-1"]}]}
        with self.assertRaises(ScanFailure):
            classify_pip_audit(1, json.dumps(output), "")

    def test_pip_skipped_dependency_is_accepted(self) -> None:
        output = {"dependencies": [{"name": "local-package", "skip_reason": "Dependency not found on PyPI"}]}
        result = classify_pip_audit(0, json.dumps(output), "")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["dependencies"], 1)

    def test_pip_malformed_skip_entry_is_fatal(self) -> None:
        output = {"dependencies": [{"name": "local-package", "skip_reason": ""}]}
        with self.assertRaises(ScanFailure):
            classify_pip_audit(0, json.dumps(output), "")

    def test_pip_unexpected_exit(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_pip_audit(3, json.dumps({"dependencies": []}), "")

    def test_pip_network_failure(self) -> None:
        with self.assertRaisesRegex(ScanFailure, "network"):
            classify_pip_audit(1, "", "TLS certificate verification failed")

    def test_pip_timeout(self) -> None:
        with self.assertRaisesRegex(ScanFailure, "timeout"):
            classify_pip_audit(124, "", "")

    def test_npm_clean(self) -> None:
        output = {"metadata": {"vulnerabilities": {"total": 0, "critical": 0, "high": 0, "moderate": 0, "low": 0, "info": 0}}, "vulnerabilities": {}}
        result = classify_npm_audit(0, json.dumps(output), "")
        self.assertEqual(result["status"], "clean")

    def test_npm_vulnerabilities(self) -> None:
        output = {"metadata": {"vulnerabilities": {"total": 1, "critical": 1, "high": 0, "moderate": 0, "low": 0, "info": 0}}, "vulnerabilities": {"next": {"severity": "critical"}}}
        result = classify_npm_audit(1, json.dumps(output), "")
        self.assertEqual(result["status"], "vulnerabilities")

    def test_npm_service_failure(self) -> None:
        output = json.dumps({"error": {"code": "EAI_AGAIN", "summary": "registry unavailable"}})
        with self.assertRaisesRegex(ScanFailure, "network"):
            classify_npm_audit(1, output, "")

    def test_npm_invalid_output(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_npm_audit(1, "not-json", "")

    def test_npm_malformed_vulnerability_entry_is_fatal(self) -> None:
        output = {"metadata": {"vulnerabilities": {"total": 1, "critical": 1}}, "vulnerabilities": {"next": "critical"}}
        with self.assertRaises(ScanFailure):
            classify_npm_audit(1, json.dumps(output), "")

    def test_npm_inconsistent_counts_are_fatal(self) -> None:
        output = {"metadata": {"vulnerabilities": {"total": 2, "critical": 1}}, "vulnerabilities": {"next": {"severity": "critical"}}}
        with self.assertRaises(ScanFailure):
            classify_npm_audit(1, json.dumps(output), "")

    def test_npm_timeout(self) -> None:
        with self.assertRaisesRegex(ScanFailure, "timeout"):
            classify_npm_audit(124, "", "")

    def test_entry_point_scanner_not_installed(self) -> None:
        with patch.object(dependency_report.shutil, "which", return_value=None), redirect_stderr(io.StringIO()):
            self.assertEqual(dependency_report.main(["pip-audit", "--component", "ci-tooling"]), 2)

    def test_entry_point_optional_json_report(self) -> None:
        result = {
            "status": "vulnerabilities",
            "dependencies": 2,
            "vulnerable": [
                {"name": "setuptools", "version": "78.1.0", "vulns": [{"id": "PYSEC-1"}]}
            ],
        }
        with tempfile.TemporaryDirectory() as temp:
            report_path = Path(temp) / "nested" / "dependency-findings.json"
            argv = [
                "dependency_report.py",
                "pip-audit",
                "--component",
                "local-backend-ocr",
                "--json-report",
                str(report_path),
            ]
            with patch.object(dependency_report, "run_scan", return_value=result), redirect_stdout(io.StringIO()), patch.object(dependency_report.sys, "argv", argv):
                self.assertEqual(dependency_report.main(), 0)
            stored = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(stored["component"], "local-backend-ocr")
            self.assertEqual(stored["status"], "vulnerabilities")
            self.assertEqual(stored["dependencies"], 2)
            self.assertEqual(stored["vulnerable"], result["vulnerable"])

    def test_entry_point_json_report_write_failure_is_blocking(self) -> None:
        result = {"status": "clean", "dependencies": 1, "vulnerable": []}
        with tempfile.TemporaryDirectory() as temp:
            blocker = Path(temp) / "not-a-directory"
            blocker.write_text("x", encoding="utf-8")
            argv = [
                "dependency_report.py",
                "pip-audit",
                "--component",
                "local-backend-ocr",
                "--json-report",
                str(blocker / "report.json"),
            ]
            with patch.object(dependency_report, "run_scan", return_value=result), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), patch.object(dependency_report.sys, "argv", argv):
                self.assertEqual(dependency_report.main(), 2)


if __name__ == "__main__":
    unittest.main()
