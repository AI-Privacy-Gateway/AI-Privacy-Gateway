"""Synthetic fixtures for ocr_dependency_audit_summary.py (no scanner required)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ocr_dependency_audit_summary import (
    AuditSummaryError,
    canonical_name,
    classify_findings,
    load_findings,
    main,
    parse_package_snapshot,
)


def findings_document(vulnerable: list[dict[str, object]], *, status: str | None = None) -> dict[str, object]:
    if status is None:
        status = "vulnerabilities" if vulnerable else "clean"
    return {
        "component": "local-backend-ocr",
        "kind": "pip-audit",
        "status": status,
        "dependencies": 5,
        "vulnerable": vulnerable,
    }


class DependencyAuditSummaryTests(unittest.TestCase):
    def test_parse_snapshot_and_canonical_names(self) -> None:
        snapshot = parse_package_snapshot(
            "# comment\n"
            "-e file:///workspace/packages/dlp_core\n"
            "Pillow==13.0.0\n"
            "pytesseract==0.3.13\n"
            "some_pkg @ file:///tmp/x\n"
        )
        self.assertEqual(snapshot, {"pillow": "13.0.0", "pytesseract": "0.3.13"})
        self.assertEqual(canonical_name("My_Package.Name"), "my-package-name")

    def test_inherited_and_ocr_introduced_findings_are_distinguished(self) -> None:
        data = findings_document(
            [
                {"name": "setuptools", "version": "78.1.0", "vulns": [{"id": "PYSEC-1"}]},
                {"name": "Pillow", "version": "13.0.0", "vulns": [{"id": "PYSEC-2"}, {"id": "PYSEC-2"}]},
                {"name": "other-tool", "version": "1.0", "vulns": []},
            ]
        )
        baseline = {"setuptools": "78.1.0", "numpy": "2.5.5", "pip": "26.3.1"}
        ocr_resolved = {"setuptools": "78.1.0", "numpy": "2.5.5", "pip": "26.3.1", "pillow": "13.0.0"}
        final = {"setuptools": "78.1.0", "numpy": "2.5.5", "pip": "26.3.1", "pillow": "13.0.0", "other-tool": "1.0"}
        summary = classify_findings(data, baseline, ocr_resolved, final)
        self.assertEqual(summary["audit_status"], "vulnerabilities")
        self.assertEqual(summary["scanner"], "pip-audit==2.9.0")
        self.assertEqual(summary["policy"]["mode"], "report-only")
        self.assertEqual(summary["policy"]["suppressions"], [])
        self.assertEqual(summary["policy"]["upgrades_applied"], [])
        self.assertEqual(summary["findings_by_classification"]["inherited"], ["setuptools==78.1.0"])
        self.assertEqual(summary["findings_by_classification"]["ocr-introduced"], ["Pillow==13.0.0"])
        self.assertEqual(summary["findings_by_classification"]["other"], ["other-tool==1.0"])
        pillow = next(item for item in summary["findings"] if item["package"] == "Pillow")
        self.assertEqual(pillow["advisory_ids"], ["PYSEC-2"])
        self.assertEqual(summary["ocr_changed_packages"], [
            {"package": "pillow", "before": None, "after": "13.0.0", "change": "added"}
        ])

    def test_clean_audit_has_no_findings(self) -> None:
        summary = classify_findings(
            findings_document([]),
            {"pip": "26.3.1"},
            {"pip": "26.3.1", "pytesseract": "0.3.13"},
            {"pip": "26.3.1", "pytesseract": "0.3.13"},
        )
        self.assertEqual(summary["audit_status"], "clean")
        self.assertEqual(summary["findings"], [])
        self.assertEqual(summary["findings_by_classification"]["ocr-introduced"], [])

    def test_cli_writes_classification_artifact_and_appends_text(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            findings_path = directory / "findings.json"
            findings_path.write_text(
                json.dumps(findings_document([{"name": "setuptools", "version": "78.1.0", "vulns": [{"id": "PYSEC-1"}]}])) + "\n",
                encoding="utf-8",
            )
            baseline = directory / "baseline.txt"
            ocr_resolved = directory / "ocr-resolved.txt"
            final = directory / "final.txt"
            output = directory / "classification.json"
            audit_text = directory / "audit.txt"
            audit_text.write_text("## Dependency audit\n", encoding="utf-8")
            baseline.write_text("setuptools==78.1.0\n", encoding="utf-8")
            ocr_resolved.write_text("setuptools==78.1.0\npillow==13.0.0\n", encoding="utf-8")
            final.write_text("setuptools==78.1.0\npillow==13.0.0\n", encoding="utf-8")
            code = main(
                [
                    "--findings",
                    str(findings_path),
                    "--baseline",
                    str(baseline),
                    "--ocr-resolved",
                    str(ocr_resolved),
                    "--final",
                    str(final),
                    "--output",
                    str(output),
                    "--append-text",
                    str(audit_text),
                ]
            )
            self.assertEqual(code, 0)
            stored = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(stored["findings"][0]["classification"], "inherited")
            self.assertIn("setuptools==78.1.0", audit_text.read_text(encoding="utf-8"))
            self.assertIn("report-only", audit_text.read_text(encoding="utf-8"))

    def test_malformed_findings_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "findings.json"
            path.write_text("not-json", encoding="utf-8")
            with self.assertRaisesRegex(AuditSummaryError, "could not read dependency findings"):
                load_findings(path)
            path.write_text(json.dumps({"component": "x"}), encoding="utf-8")
            with self.assertRaisesRegex(AuditSummaryError, "unexpected status"):
                load_findings(path)


if __name__ == "__main__":
    unittest.main()
