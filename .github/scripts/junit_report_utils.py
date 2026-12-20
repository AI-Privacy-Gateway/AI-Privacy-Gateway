"""Shared fail-closed JUnit XML parsing and validation for CI report verifiers.

The Fast CI deterministic-OCR verifier and the Integration CI native-OCR verifier
share these generic checks and their failure wording conventions. Specialized
inventories stay in their respective verifier modules.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


class ResultVerificationError(ValueError):
    """The JUnit report does not prove the required CI test contract."""


@dataclass(frozen=True)
class JunitReport:
    path: Path
    cases: tuple[ET.Element, ...]
    identifiers: tuple[str, ...]
    statuses: tuple[str, ...]


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def testcase_id(case: ET.Element) -> str:
    classname = case.get("classname", "")
    name = case.get("name", "")
    return f"{classname}.{name}" if classname else name


def base_test_name(name: str) -> str:
    return name.split("[", 1)[0]


def case_status(case: ET.Element, *, label: str) -> str:
    tags = [local_name(child.tag) for child in case]
    outcome_tags = [tag for tag in tags if tag in ("failure", "error", "skipped")]
    identifier = testcase_id(case)
    if len(outcome_tags) > 1:
        raise ResultVerificationError(
            f"{label} JUnit testcase has conflicting outcomes: {identifier}"
        )
    if "error" in tags:
        return "error"
    if "failure" in tags:
        return "failure"
    if "skipped" in tags:
        return "skipped"
    return "passed"


def is_collection_error(case: ET.Element) -> bool:
    for child in case:
        if local_name(child.tag) == "error":
            message = (child.get("message") or "").lower()
            if "collection" in message:
                return True
    return False


def validate_junit_counters(root: ET.Element, *, label: str) -> None:
    root_name = local_name(root.tag)
    if root_name not in ("testsuite", "testsuites"):
        raise ResultVerificationError(f"{label} JUnit report has an unexpected root element")

    suites = [root]
    suites.extend(node for node in root.iter() if node is not root and local_name(node.tag) == "testsuite")
    for suite in suites:
        cases = [node for node in suite.iter() if local_name(node.tag) == "testcase"]
        actual = {
            "tests": len(cases),
            "failures": sum(any(local_name(child.tag) == "failure" for child in case) for case in cases),
            "errors": sum(any(local_name(child.tag) == "error" for child in case) for case in cases),
            "skipped": sum(any(local_name(child.tag) == "skipped" for child in case) for case in cases),
        }
        for counter, observed in actual.items():
            declared = suite.get(counter)
            if declared is None:
                continue
            try:
                declared_count = int(declared)
            except ValueError as exc:
                raise ResultVerificationError(f"{label} JUnit {counter} counter is invalid") from exc
            if declared_count < 0 or declared_count != observed:
                raise ResultVerificationError(
                    f"{label} JUnit {counter} counter is inconsistent: "
                    f"declared={declared_count} observed={observed}"
                )


def parse_junit_report(
    path: str | Path,
    *,
    label: str,
    timed_out: bool = False,
    cancelled: bool = False,
) -> JunitReport:
    report_path = Path(path)

    if timed_out:
        raise ResultVerificationError(f"{label} test execution timed out")
    if cancelled:
        raise ResultVerificationError(f"{label} test execution was cancelled")

    if not report_path.is_file():
        raise ResultVerificationError(f"{label} JUnit report is missing: {report_path}")

    try:
        root = ET.parse(report_path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ResultVerificationError(f"{label} JUnit report is malformed: {exc}") from exc

    validate_junit_counters(root, label=label)
    cases = tuple(node for node in root.iter() if local_name(node.tag) == "testcase")
    if not cases:
        raise ResultVerificationError(f"{label} JUnit report contains zero testcases")

    identifiers = tuple(testcase_id(case) for case in cases)
    if any(not identifier for identifier in identifiers):
        raise ResultVerificationError(f"{label} JUnit report contains a testcase without an identifier")
    duplicates = sorted(identifier for identifier, count in Counter(identifiers).items() if count > 1)
    if duplicates:
        raise ResultVerificationError(
            f"{label} JUnit report contains duplicate testcase identifiers: " + ", ".join(duplicates)
        )

    statuses: list[str] = []
    collection_errors: list[str] = []
    errors: list[str] = []
    failures: list[str] = []
    for case in cases:
        identifier = testcase_id(case)
        status = case_status(case, label=label)
        statuses.append(status)
        if status == "error":
            if is_collection_error(case):
                collection_errors.append(identifier)
            else:
                errors.append(identifier)
        elif status == "failure":
            failures.append(identifier)

    if collection_errors:
        raise ResultVerificationError(
            f"{label} JUnit report contains collection error(s): " + ", ".join(collection_errors)
        )
    if errors:
        raise ResultVerificationError(f"{label} JUnit report contains test error(s): " + ", ".join(errors))
    if failures:
        raise ResultVerificationError(f"{label} JUnit report contains test failure(s): " + ", ".join(failures))

    return JunitReport(
        path=report_path,
        cases=cases,
        identifiers=identifiers,
        statuses=tuple(statuses),
    )


def ensure_zero_exit(exit_code: int, *, label: str) -> None:
    if exit_code != 0:
        raise ResultVerificationError(
            f"{label} pytest returned unexpected exit code {exit_code}; expected 0"
        )


def write_json_summary(path: str | None, summary: dict[str, object]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
