import json
import tempfile
import unittest
from pathlib import Path

import container_security_report as report


class ContainerSecurityReportTests(unittest.TestCase):
    def test_hadolint_clean(self):
        result = report.classify_hadolint(0, "[]", "")
        self.assertEqual(result["status"], "clean")

    def test_hadolint_findings(self):
        output = json.dumps([{"code": "DL3013", "column": 1, "file": "local-backend/Dockerfile", "level": "warning", "line": 10, "message": "Pin versions"}])
        result = report.classify_hadolint(1, output, "")
        self.assertEqual(result["status"], "findings")
        self.assertEqual(len(result["findings"]), 1)

    def test_hadolint_malformed_json(self):
        with self.assertRaises(report.ScanFailure):
            report.classify_hadolint(0, "not-json", "")

    def test_hadolint_empty_output_is_fatal(self):
        for returncode in (0, 1):
            with self.subTest(returncode=returncode), self.assertRaises(report.ScanFailure):
                report.classify_hadolint(returncode, "", "")

    def test_hadolint_unexpected_exit(self):
        with self.assertRaises(report.ScanFailure):
            report.classify_hadolint(2, "[]", "fatal")

    def test_trivy_clean_fixture(self):
        result = report.classify_trivy_json({"SchemaVersion": 2, "Results": []}, 0)
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["findings"], [])

    def test_trivy_findings_fixture(self):
        data = {"Results": [{"Class": "os-pkgs", "Type": "debian", "Vulnerabilities": [{"PkgName": "openssl", "InstalledVersion": "1", "VulnerabilityID": "CVE-TEST", "Severity": "HIGH", "FixedVersion": "2", "PrimaryURL": "https://example.invalid/CVE-TEST"}]}]}
        result = report.classify_trivy_json(data, 0, "sha256:test")
        self.assertEqual(result["status"], "findings")
        self.assertEqual(result["severities"]["HIGH"], 1)
        self.assertEqual(result["fixed_count"], 1)

    def test_trivy_malformed_json(self):
        with self.assertRaises(report.ScanFailure):
            report.classify_trivy_json({"Results": "bad"}, 0)

    def test_trivy_invalid_finding_entry(self):
        data = {"Results": [{"Class": "lang-pkgs", "Type": "python-pkg", "Vulnerabilities": [{"PkgName": "pip"}]}]}
        with self.assertRaises(report.ScanFailure):
            report.classify_trivy_json(data, 0)

    def test_trivy_unexpected_exit(self):
        with self.assertRaises(report.ScanFailure):
            report.classify_trivy_json({"Results": []}, 3)

    def test_missing_hadolint_target(self):
        original = report.HADOLINT_TARGETS
        report.HADOLINT_TARGETS = ("missing/Dockerfile",)
        try:
            with tempfile.TemporaryDirectory():
                with self.assertRaises(report.ScanFailure):
                    report.run_hadolint(1)
        finally:
            report.HADOLINT_TARGETS = original


if __name__ == "__main__":
    unittest.main()
