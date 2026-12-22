import json
import os
import subprocess
import unittest
import tempfile
from unittest.mock import patch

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

    def test_hadolint_summary_uses_configured_version(self):
        result = report.classify_hadolint(0, "[]", "")
        with patch.dict("os.environ", {"HADOLINT_VERSION": "9.9.9"}):
            self.assertIn("hadolint==9.9.9", report.render_hadolint_summary(result))

    def test_trivy_summary_uses_configured_version(self):
        result = report.classify_trivy_json({"SchemaVersion": 2, "Results": []}, 0)
        with patch.dict("os.environ", {"TRIVY_VERSION": "8.8.8"}):
            self.assertIn("trivy==8.8.8", report.render_trivy_summary("example:test", result))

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

    def test_version_probe_contains_only_supported_version_argument(self):
        self.assertEqual(report.build_trivy_version_command("/tools/trivy"), ["/tools/trivy", "--version"])
        with patch.object(
            report.subprocess, "run",
            return_value=subprocess.CompletedProcess(["/tools/trivy", "--version"], 0, "Version: 0.77.0\n", ""),
        ) as run:
            self.assertEqual(report.verify_trivy_version("/tools/trivy", "0.77.0"), "Version: 0.77.0")
        self.assertEqual(run.call_args.args[0], ["/tools/trivy", "--version"])

    def test_version_probe_rejects_unexpected_version(self):
        with patch.object(
            report.subprocess, "run",
            return_value=subprocess.CompletedProcess(["/tools/trivy", "--version"], 0, "Version: 0.76.0\n", ""),
        ), self.assertRaises(report.ScanFailure):
            report.verify_trivy_version("/tools/trivy", "0.77.0")

    def test_image_commands_keep_database_cache_and_identity_after_subcommand(self):
        for image in ("doppel-local-ci:sha", "doppel-cloud-ci:sha"):
            with self.subTest(image=image):
                command = report.build_trivy_image_command(
                    "/tools/trivy", image, 900, "/tmp/trivy-cache", "ghcr.io/aquasecurity/trivy-db:2",
                )
                self.assertEqual(command[1], "image")
                self.assertGreater(command.index("--cache-dir"), command.index("image"))
                self.assertGreater(command.index("--db-repository"), command.index("image"))
                self.assertEqual(command[command.index("--cache-dir") + 1], "/tmp/trivy-cache")
                self.assertEqual(command[command.index("--db-repository") + 1], "ghcr.io/aquasecurity/trivy-db:2")
                self.assertEqual(command[command.index("--scanners") + 1], "vuln")
                self.assertEqual(command[command.index("--format") + 1], "json")
                self.assertEqual(command[command.index("--timeout") + 1], "900s")
                self.assertNotIn("--skip-update", command)
                self.assertEqual(command[-1], image)

    @unittest.skipUnless(os.environ.get("TRIVY_BINARY"), "set TRIVY_BINARY to the checksum-verified Trivy binary")
    def test_pinned_trivy_cli_argument_compatibility(self):
        executable = os.environ["TRIVY_BINARY"]
        cache = "/tmp/trivy-cli-compatibility-test-cache"
        repository = "ghcr.io/aquasecurity/trivy-db:2"
        version = subprocess.run([executable, "--version"], capture_output=True, text=True, check=False)
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertIn("Version: 0.77.0", version.stdout)

        original = subprocess.run(
            [executable, "--cache-dir", cache, "--db-repository", repository, "--version"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(original.returncode, 0)
        self.assertIn("unknown flag: --db-repository", original.stderr + original.stdout)

        corrected = subprocess.run(
            [executable, "image", "--cache-dir", cache, "--db-repository", repository, "--help"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(corrected.returncode, 0, corrected.stderr)
        self.assertIn("--db-repository", corrected.stdout)
        self.assertIn("--cache-dir", corrected.stdout)

    def _run_trivy_with_result(self, image, output, returncode=0, stderr=""):
        image_id = "sha256:" + "a" * 64

        def fake_run(command, **kwargs):
            if command[0] == "docker":
                return subprocess.CompletedProcess(command, 0, image_id + "\n", "")
            return subprocess.CompletedProcess(command, returncode, output, stderr)

        with tempfile.TemporaryDirectory() as cache, \
                patch.object(report.shutil, "which", return_value="/tools/trivy"), \
                patch.object(report.subprocess, "run", side_effect=fake_run) as run:
            result = report.run_trivy(image, 900, cache, "ghcr.io/aquasecurity/trivy-db:2")
        return result, run, image_id

    def test_scan_builds_correct_local_and_cloud_commands_and_parses_complete_json(self):
        data = {
            "SchemaVersion": 2,
            "Results": [{"Class": "os-pkgs", "Type": "debian", "Vulnerabilities": [{
                "PkgName": "openssl", "InstalledVersion": "1", "VulnerabilityID": "CVE-TEST",
                "Severity": "HIGH", "FixedVersion": "2", "PrimaryURL": "https://example.invalid/CVE-TEST",
            }]}],
        }
        for image in ("doppel-local-ci:sha", "doppel-cloud-ci:sha"):
            with self.subTest(image=image):
                result, run, image_id = self._run_trivy_with_result(image, json.dumps(data))
                scan_command = run.call_args_list[-1].args[0]
                self.assertEqual(scan_command[1], "image")
                self.assertEqual(scan_command[-1], image)
                self.assertIn("--db-repository", scan_command)
                self.assertIn("--cache-dir", scan_command)
                self.assertEqual(result["image_id"], image_id)
                self.assertEqual(result["findings"][0]["id"], "CVE-TEST")
                self.assertEqual(result["unique_advisories"], 1)

    def test_vulnerability_findings_remain_report_only(self):
        data = {"Results": [{"Class": "os-pkgs", "Type": "debian", "Vulnerabilities": [{
            "PkgName": "openssl", "InstalledVersion": "1", "VulnerabilityID": "CVE-TEST",
            "Severity": "HIGH",
        }]}]}
        result, _, _ = self._run_trivy_with_result("doppel-local-ci:sha", json.dumps(data), returncode=1)
        self.assertEqual(result["status"], "findings")
        self.assertEqual(result["severities"]["HIGH"], 1)

    def test_missing_image_is_blocking(self):
        with patch.object(report.shutil, "which", return_value="/tools/trivy"), patch.object(
            report.subprocess, "run",
            return_value=subprocess.CompletedProcess(["docker"], 1, "", "No such image"),
        ), self.assertRaisesRegex(report.ScanFailure, "missing Docker image"):
            report.run_trivy("missing:image", 900, "/tmp/trivy-cache", "ghcr.io/aquasecurity/trivy-db:2")

    def test_invalid_database_configuration_and_scanner_errors_are_blocking(self):
        for output, returncode, stderr in (("", 2, "invalid database repository"), ("{}", 2, "scanner failed")):
            with self.subTest(stderr=stderr), self.assertRaises(report.ScanFailure):
                self._run_trivy_with_result("doppel-local-ci:sha", output, returncode, stderr)

    def test_malformed_and_incomplete_scan_reports_are_blocking(self):
        for output in ("not-json", json.dumps({"SchemaVersion": 2})):
            with self.subTest(output=output), self.assertRaises(report.ScanFailure):
                self._run_trivy_with_result("doppel-local-ci:sha", output)

    def test_trivy_database_failures_are_classified_as_database_failures(self):
        for stderr in (
            "invalid database repository",
            "FATAL Fatal error init error: DB error: failed to download vulnerability DB",
            "failed to download vulnerability DB: database download error",
        ):
            with self.subTest(stderr=stderr), self.assertRaisesRegex(
                report.ScanFailure, "vulnerability database failure",
            ):
                self._run_trivy_with_result("doppel-local-ci:sha", "", 2, stderr)

    def test_echoed_db_flags_do_not_misclassify_malformed_output(self):
        flag = "trivy image --cache-dir /tmp/trivy --db-repository ghcr.io/aquasecurity/trivy-db:2"
        for output, stderr, expected in (
            ("not-json", flag, "malformed or invalid Trivy JSON output"),
            ("", flag, "malformed or empty Trivy JSON output"),
            ("", "download failed: " + flag, "malformed or empty Trivy JSON output"),
        ):
            with self.subTest(output=output, stderr=stderr), self.assertRaisesRegex(
                report.ScanFailure, expected,
            ):
                self._run_trivy_with_result("doppel-local-ci:sha", output, returncode=1, stderr=stderr)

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
