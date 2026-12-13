"""Synthetic fixtures for external_test_report.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from external_test_report import ResultVerificationError, verify_report


SUCCESS = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="2" failures="0" errors="0" skipped="0">
  <testsuite name="external" tests="2">
    <testcase classname="suite.one" name="passes" time="0.1" />
    <testcase classname="suite.two" name="also_passes" time="0.2" />
  </testsuite>
</testsuites>
"""

FAILURE = """<testsuite name="external" tests="1" failures="1" errors="0" skipped="0">
  <testcase classname="suite" name="fails"><failure message="assertion" /></testcase>
</testsuite>
"""

SKIPPED = """<testsuite name="external" tests="1" failures="0" errors="0" skipped="1">
  <testcase classname="suite" name="skipped"><skipped message="not supported" /></testcase>
</testsuite>
"""


class ExternalTestReportTests(unittest.TestCase):
    def write_fixture(self, directory: Path, name: str, content: str) -> Path:
        path = directory / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_success(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "success.xml", SUCCESS)
            summary = verify_report(path, 0, required_testcases=("suite.one.passes",))
            self.assertEqual(summary["test_count"], 2)

    def test_assertion_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "failure.xml", FAILURE)
            with self.assertRaisesRegex(ResultVerificationError, "assertions failed"):
                verify_report(path, 0)

    def test_assertion_failure_with_nonzero_exit_is_classified_from_junit(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "failure.xml", FAILURE)
            with self.assertRaisesRegex(ResultVerificationError, "assertions failed"):
                verify_report(path, 1)

    def test_missing_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ResultVerificationError, "missing"):
                verify_report(Path(temp) / "missing.xml", 0)

    def test_malformed_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "malformed.xml", "<testsuite>")
            with self.assertRaisesRegex(ResultVerificationError, "malformed"):
                verify_report(path, 0)

    def test_zero_tests(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "zero.xml", "<testsuite name='external' />")
            with self.assertRaisesRegex(ResultVerificationError, "zero testcases"):
                verify_report(path, 0)

    def test_duplicate_testcase_identifiers(self) -> None:
        xml = """<testsuite tests="2">
          <testcase classname="suite" name="same" />
          <testcase classname="suite" name="same" />
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "duplicates.xml", xml)
            with self.assertRaisesRegex(ResultVerificationError, "duplicate testcase identifiers"):
                verify_report(path, 0)

    def test_inconsistent_junit_counters(self) -> None:
        xml = """<testsuite tests="2" failures="0" errors="0" skipped="0">
          <testcase classname="suite" name="only_case" />
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "inconsistent.xml", xml)
            with self.assertRaisesRegex(ResultVerificationError, "tests counter is inconsistent"):
                verify_report(path, 0)

    def test_all_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "skipped.xml", SKIPPED)
            with self.assertRaisesRegex(ResultVerificationError, "all tests skipped"):
                verify_report(path, 0)

    def test_partial_skips_fail_closed(self) -> None:
        xml = """<testsuite tests="2" failures="0" errors="0" skipped="1">
          <testcase classname="suite" name="passes" />
          <testcase classname="suite" name="skipped"><skipped /></testcase>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "partial-skips.xml", xml)
            with self.assertRaisesRegex(ResultVerificationError, "contains skipped testcases"):
                verify_report(path, 0)

    def test_partial_execution(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "partial.xml", SUCCESS)
            with self.assertRaisesRegex(ResultVerificationError, "omitted required testcase"):
                verify_report(path, 0, required_testcases=("suite.required.missing",))

    def test_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "timeout.xml", SUCCESS)
            with self.assertRaisesRegex(ResultVerificationError, "timed out"):
                verify_report(path, 124, timed_out=True)

    def test_unexpected_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "exit.xml", SUCCESS)
            with self.assertRaisesRegex(ResultVerificationError, "unexpected exit code"):
                verify_report(path, 7)

    def test_cancelled(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "cancelled.xml", SUCCESS)
            with self.assertRaisesRegex(ResultVerificationError, "cancelled"):
                verify_report(path, 0, cancelled=True)

    def test_cleanup_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = self.write_fixture(Path(temp), "cleanup.xml", SUCCESS)
            with self.assertRaisesRegex(ResultVerificationError, "cleanup failed"):
                verify_report(path, 0, cleanup_failed=True)


if __name__ == "__main__":
    unittest.main()
