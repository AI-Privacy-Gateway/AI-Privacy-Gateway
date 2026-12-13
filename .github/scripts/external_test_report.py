"""Fail-closed verification for an externally produced JUnit test report.

This utility verifies report and process metadata only. It does not execute external code,
download repositories, interpolate shell commands, or activate an external CI job.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable


class ResultVerificationError(ValueError):
    pass


def testcase_id(case: ET.Element) -> str:
    classname = case.get("classname", "")
    name = case.get("name", "")
    return f"{classname}.{name}" if classname else name


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _validate_junit_counters(root: ET.Element) -> None:
    root_name = _local_name(root.tag)
    if root_name not in ("testsuite", "testsuites"):
        raise ResultVerificationError("external test JUnit report has an unexpected root element")

    suites = [root]
    suites.extend(node for node in root.iter() if node is not root and _local_name(node.tag) == "testsuite")
    for suite in suites:
        cases = [node for node in suite.iter() if _local_name(node.tag) == "testcase"]
        actual = {
            "tests": len(cases),
            "failures": sum(any(_local_name(child.tag) == "failure" for child in case) for case in cases),
            "errors": sum(any(_local_name(child.tag) == "error" for child in case) for case in cases),
            "skipped": sum(any(_local_name(child.tag) == "skipped" for child in case) for case in cases),
        }
        for counter, observed in actual.items():
            declared = suite.get(counter)
            if declared is None:
                continue
            try:
                declared_count = int(declared)
            except ValueError as exc:
                raise ResultVerificationError(f"external test JUnit {counter} counter is invalid") from exc
            if declared_count < 0 or declared_count != observed:
                raise ResultVerificationError(
                    f"external test JUnit {counter} counter is inconsistent: "
                    f"declared={declared_count} observed={observed}"
                )


def verify_report(
    path: str | Path,
    exit_code: int,
    *,
    timed_out: bool = False,
    cancelled: bool = False,
    cleanup_failed: bool = False,
    required_testcases: Iterable[str] = (),
) -> dict[str, object]:
    report_path = Path(path)

    if timed_out:
        raise ResultVerificationError("external test execution timed out")
    if cancelled:
        raise ResultVerificationError("external test execution was cancelled")
    if cleanup_failed:
        raise ResultVerificationError("external test cleanup failed")

    if not report_path.is_file():
        raise ResultVerificationError(f"external test JUnit report is missing: {report_path}")

    try:
        root = ET.parse(report_path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ResultVerificationError(f"external test JUnit report is malformed: {exc}") from exc

    _validate_junit_counters(root)
    cases = [node for node in root.iter() if _local_name(node.tag) == "testcase"]
    if not cases:
        raise ResultVerificationError("external test JUnit report contains zero testcases")

    identifiers = [testcase_id(case) for case in cases]
    if any(not identifier for identifier in identifiers):
        raise ResultVerificationError("external test JUnit report contains a testcase without an identifier")
    if len(set(identifiers)) != len(identifiers):
        raise ResultVerificationError("external test JUnit report contains duplicate testcase identifiers")

    failures: list[str] = []
    errors: list[str] = []
    skipped: list[str] = []
    for case in cases:
        identifier = testcase_id(case)
        for child in case:
            tag = _local_name(child.tag)
            if tag == "failure":
                failures.append(identifier)
            elif tag == "error":
                errors.append(identifier)
            elif tag == "skipped":
                skipped.append(identifier)

    if failures:
        raise ResultVerificationError("external test assertions failed: " + ", ".join(failures))
    if errors:
        raise ResultVerificationError("external test cases errored: " + ", ".join(errors))
    if len(skipped) == len(cases):
        raise ResultVerificationError("external test JUnit report shows all tests skipped")
    if skipped:
        raise ResultVerificationError("external test JUnit report contains skipped testcases: " + ", ".join(skipped))

    if exit_code != 0:
        raise ResultVerificationError(
            f"external test process returned unexpected exit code {exit_code}; expected 0"
        )

    ids = {testcase_id(case) for case in cases}
    missing_required = sorted(set(required_testcases) - ids)
    if missing_required:
        raise ResultVerificationError(
            "external test report omitted required testcase(s): " + ", ".join(missing_required)
        )

    return {
        "status": "success",
        "exit_code": exit_code,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "cleanup_failed": cleanup_failed,
        "test_count": len(cases),
        "failure_count": len(failures),
        "error_count": len(errors),
        "skipped_count": len(skipped),
        "junit_path": str(report_path),
    }


def write_summary(path: str | None, summary: dict[str, object]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", required=True, help="Path to JUnit XML or equivalent report")
    parser.add_argument("--exit-code", required=True, type=int, help="External test process exit code")
    parser.add_argument("--timed-out", action="store_true", help="Mark execution as timed out")
    parser.add_argument("--cancelled", action="store_true", help="Mark execution as cancelled")
    parser.add_argument("--cleanup-failed", action="store_true", help="Mark cleanup as failed")
    parser.add_argument(
        "--required-testcase",
        action="append",
        default=[],
        help="Required testcase id (repeatable; no default count or threshold)",
    )
    parser.add_argument("--summary", help="Optional JSON summary artifact path")
    args = parser.parse_args()

    try:
        summary = verify_report(
            args.junit,
            args.exit_code,
            timed_out=args.timed_out,
            cancelled=args.cancelled,
            cleanup_failed=args.cleanup_failed,
            required_testcases=args.required_testcase,
        )
    except ResultVerificationError as exc:
        print(f"external test verification failed: {exc}", file=sys.stderr)
        return 1

    write_summary(args.summary, summary)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
