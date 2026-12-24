"""Synthetic fixtures for ocr_artifact_manifest.py."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ocr_artifact_manifest import (
    EXPECTED_ARTIFACTS,
    build_manifest,
    main,
    render_step_summary,
)


class ArtifactManifestTests(unittest.TestCase):
    def populate_all(self, root: Path) -> None:
        for index, relative in enumerate(EXPECTED_ARTIFACTS):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"artifact-{index}\n", encoding="utf-8")

    def test_all_present_records_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_all(root)
            manifest = build_manifest(root)
            self.assertTrue(manifest["metadata_only"])
            self.assertEqual(manifest["present_count"], len(EXPECTED_ARTIFACTS))
            self.assertEqual(manifest["missing_count"], 0)
            self.assertEqual(manifest["missing"], [])
            entry = manifest["artifacts"][0]
            self.assertEqual(entry["path"], EXPECTED_ARTIFACTS[0])
            self.assertTrue(entry["exists"])
            self.assertEqual(entry["size_bytes"], len("artifact-0\n"))
            self.assertEqual(entry["sha256"], hashlib.sha256(b"artifact-0\n").hexdigest())
            self.assertNotIn("artifact-0", render_step_summary(manifest))

    def test_missing_artifacts_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / EXPECTED_ARTIFACTS[0]).write_text("present\n", encoding="utf-8")
            manifest = build_manifest(root)
            self.assertEqual(manifest["present_count"], 1)
            self.assertEqual(manifest["missing_count"], len(EXPECTED_ARTIFACTS) - 1)
            self.assertIn(EXPECTED_ARTIFACTS[-1], manifest["missing"])
            summary = render_step_summary(manifest)
            self.assertIn(f"Missing: {len(EXPECTED_ARTIFACTS) - 1}", summary)
            self.assertIn(EXPECTED_ARTIFACTS[-1], summary)

    def test_cli_writes_manifest_and_step_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.populate_all(root)
            output = root / "ocr-artifact-manifest.json"
            step_summary = root / "summary.md"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(step_summary)}):
                code = main(["--root", str(root), "--output", str(output)])
            self.assertEqual(code, 0)
            stored = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(stored["present_count"], len(EXPECTED_ARTIFACTS))
            self.assertIn("OCR integration artifact availability", step_summary.read_text(encoding="utf-8"))

    def test_cli_reports_unwritable_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            blocker = root / "not-a-directory"
            blocker.write_text("x", encoding="utf-8")
            code = main(["--root", str(root), "--output", str(blocker / "manifest.json")])
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
