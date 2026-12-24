"""Tests for Bandit baseline classification and infrastructure failures."""

from __future__ import annotations

import json
import io
import subprocess
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import static_security_report
from static_security_report import ScanFailure, classify_bandit


def bandit_output(results: list[dict[str, object]] | None = None) -> str:
    findings = results or []
    metrics = {"_totals": {"loc": 1}} | {
        f"fixture/{index}.py": {"loc": 1}
        for index in range(len(findings) or 1)
    }
    return json.dumps({"results": findings, "errors": [], "metrics": metrics})


def finding(rule: str = "B101", severity: str = "LOW", confidence: str = "HIGH") -> dict[str, object]:
    return {
        "filename": "./cloud-backend/app/example.py",
        "line_number": 12,
        "issue_severity": severity,
        "issue_confidence": confidence,
        "test_id": rule,
        "issue_text": "Synthetic finding",
        "issue_cwe": {"id": 78, "link": "https://example.invalid/cwe-78"},
    }


class StaticSecurityReportTests(unittest.TestCase):
    def test_clean_result_is_reportable(self) -> None:
        result = classify_bandit(0, bandit_output(), "")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["finding_count"], 0)

    def test_finding_result_is_reportable(self) -> None:
        result = classify_bandit(1, bandit_output([finding()]), "")
        self.assertEqual(result["status"], "findings")
        self.assertEqual(result["finding_count"], 1)
        self.assertEqual(result["rules"], {"B101": 1})

    def test_malformed_json_is_fatal(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_bandit(1, "not-json", "")

    def test_invalid_structure_is_fatal(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_bandit(0, "{}", "")

    def test_unexpected_exit_is_fatal(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_bandit(2, bandit_output(), "scanner crashed")

    def test_exit_and_findings_mismatch_is_fatal(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_bandit(0, bandit_output([finding()]), "")
        with self.assertRaises(ScanFailure):
            classify_bandit(1, bandit_output(), "")

    def test_scan_errors_are_fatal(self) -> None:
        payload = json.loads(bandit_output())
        payload["errors"] = [{"filename": "fixture.py", "reason": "syntax error"}]
        with self.assertRaises(ScanFailure):
            classify_bandit(0, json.dumps(payload), "")

    def test_timeout_is_fatal(self) -> None:
        with self.assertRaises(ScanFailure):
            classify_bandit(124, "", "timed out")

    def test_missing_target_is_fatal(self) -> None:
        with patch.object(static_security_report, "SCAN_TARGETS", ("missing-target",)):
            with self.assertRaises(ScanFailure):
                static_security_report.run_bandit(300)

    def test_scanner_timeout_from_subprocess_is_fatal(self) -> None:
        with patch.object(static_security_report.subprocess, "run", side_effect=subprocess.TimeoutExpired(["bandit"], 300)):
            with self.assertRaises(ScanFailure):
                static_security_report.run_bandit(300)

    def test_report_entry_point_fails_on_scanner_failure(self) -> None:
        with patch.object(static_security_report, "run_bandit", side_effect=ScanFailure("scanner crashed")):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(static_security_report.main([]), 2)


if __name__ == "__main__":
    unittest.main()
