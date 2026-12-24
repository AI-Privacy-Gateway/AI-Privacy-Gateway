"""Fail-closed verification of mandatory native OCR execution in Integration CI JUnit XML.

The Integration CI ``ocr-integration`` job runs the strict ``ocr_native`` marker
selection with native Tesseract provisioned and verified. This verifier validates
the actual JUnit report against the mandatory native OCR inventory from the
repository so a missing, skipped, failed, errored, duplicated or unexecuted
native test cannot silently satisfy the required gate.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from junit_report_utils import (
    ResultVerificationError,
    ensure_zero_exit,
    parse_junit_report,
    testcase_id,
    write_json_summary,
)

LABEL = "native OCR"

# Mandatory native OCR/visual tests by JUnit classname and base test name.
# Parameterized tests map to the expected number of generated testcases.
# Add new native OCR/visual regression tests here when the OCR feature owner delivers
# them; extra passing native tests are also accepted, but every skip and every
# failure/error in the native selection remains fail-closed.
REQUIRED_NATIVE_OCR_TESTS: dict[str, dict[str, int]] = {
    "tests.test_ocr_pdf": {
        "test_real_tesseract_masks_a_rendered_scan": 1,
        "test_real_tesseract_arabic_scan_end_to_end": 1,
    },
    "tests.test_ocr_failclosed": {
        "test_real_tesseract_writes_nothing_to_the_temp_dir": 1,
        "test_real_tesseract_timeout_raises": 1,
    },
    "tests.test_multimodal": {
        "test_real_tesseract_and_yunet_mask_a_rendered_card": 1,
    },
}


def _required_base_test_name(name: str) -> str:
    if "[" not in name and "]" not in name:
        return name
    if not name.endswith("]") or name.count("[") != 1:
        raise ResultVerificationError(f"{LABEL} JUnit report has an ambiguous test identifier: {name}")
    base, _, parameter = name.partition("[")
    if not base or not parameter[:-1]:
        raise ResultVerificationError(f"{LABEL} JUnit report has an ambiguous test identifier: {name}")
    return base


def _module_name_from_junit(testcase_name: str) -> str:
    normalized = testcase_name.removesuffix(".py").replace("/", ".")
    return normalized


def _required_inventory() -> tuple[int, list[str]]:
    expected_tests = sum(
        count
        for module_tests in REQUIRED_NATIVE_OCR_TESTS.values()
        for count in module_tests.values()
    )
    required_ids = sorted(
        f"{module}::{name}"
        for module, tests in REQUIRED_NATIVE_OCR_TESTS.items()
        for name in tests
    )
    return expected_tests, required_ids


def verify_report(
    path: str | Path,
    exit_code: int,
    *,
    timed_out: bool = False,
    cancelled: bool = False,
) -> dict[str, object]:
    report = parse_junit_report(
        path,
        label=LABEL,
        timed_out=timed_out,
        cancelled=cancelled,
    )
    cases = list(report.cases)
    statuses = list(report.statuses)
    status_by_case = {id(case): status for case, status in zip(cases, statuses)}

    required_modules = set(REQUIRED_NATIVE_OCR_TESTS)
    module_skips = []
    for case, status in zip(cases, statuses):
        if status != "skipped":
            continue
        classname = case.get("classname", "")
        name = case.get("name", "")
        if not classname and _module_name_from_junit(name) in required_modules:
            module_skips.append(name)
    if module_skips:
        raise ResultVerificationError(
            "required native OCR test module was skipped at collection: " + ", ".join(sorted(module_skips))
        )

    module_cases: dict[str, list[ET.Element]] = {module: [] for module in required_modules}
    for case in cases:
        classname = case.get("classname", "")
        if classname in module_cases:
            module_cases[classname].append(case)

    missing_modules = sorted(module for module, members in module_cases.items() if not members)
    if missing_modules:
        raise ResultVerificationError(
            "required native OCR test module(s) missing from JUnit report: " + ", ".join(missing_modules)
        )

    missing_required: list[str] = []
    required_cases: list[ET.Element] = []
    for module, required_tests in REQUIRED_NATIVE_OCR_TESTS.items():
        grouped: dict[str, list[ET.Element]] = {}
        for case in module_cases[module]:
            base_name = _required_base_test_name(case.get("name", ""))
            grouped.setdefault(base_name, []).append(case)

        for test_name, expected_count in required_tests.items():
            matches = grouped.get(test_name, [])
            qualified_name = f"{module}.{test_name}"
            if expected_count == 1:
                if not matches:
                    missing_required.append(qualified_name)
                    continue
                if len(matches) != 1:
                    raise ResultVerificationError(
                        f"ambiguous required native OCR test {qualified_name}: found {len(matches)} testcases"
                    )
                case = matches[0]
                if case.get("name", "") != test_name:
                    raise ResultVerificationError(
                        f"ambiguous identifier for required native OCR test {qualified_name}: {case.get('name', '')}"
                    )
                required_cases.append(case)
                continue

            if len(matches) != expected_count:
                raise ResultVerificationError(
                    f"required parameterized native OCR test {qualified_name} has {len(matches)} case(s); "
                    f"expected {expected_count}"
                )
            for case in matches:
                name = case.get("name", "")
                if not name.startswith(f"{test_name}[") or not name.endswith("]"):
                    raise ResultVerificationError(
                        f"ambiguous identifier for parameterized native OCR test {qualified_name}: {name}"
                    )
                required_cases.append(case)

    if missing_required:
        raise ResultVerificationError(
            "native OCR JUnit report omitted required native OCR test(s): "
            + ", ".join(sorted(missing_required))
        )

    required_ids = {testcase_id(case) for case in required_cases}
    skipped_required = [
        identifier
        for identifier, status in zip(report.identifiers, statuses)
        if status == "skipped" and identifier in required_ids
    ]
    if skipped_required:
        raise ResultVerificationError(
            "required native OCR test(s) were skipped unexpectedly: " + ", ".join(sorted(skipped_required))
        )
    skipped_native = [
        identifier
        for identifier, status in zip(report.identifiers, statuses)
        if status == "skipped"
    ]
    if skipped_native:
        raise ResultVerificationError(
            "native OCR test(s) were skipped unexpectedly: " + ", ".join(sorted(skipped_native))
        )

    ensure_zero_exit(exit_code, label=LABEL)

    required_statuses = [status_by_case[id(case)] for case in required_cases]
    expected_tests, required_ids_list = _required_inventory()
    return {
        "status": "success",
        "verification_result": "success",
        "exit_code": exit_code,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "junit_path": str(report.path),
        "total_test_count": len(cases),
        "total_passed": statuses.count("passed"),
        "total_failed": statuses.count("failure"),
        "total_errors": statuses.count("error"),
        "total_skipped": statuses.count("skipped"),
        "ocr_native_expected": expected_tests,
        "ocr_native_collected": len(cases),
        "ocr_native_executed": len(cases) - statuses.count("skipped"),
        "ocr_native_mandatory_collected": len(required_cases),
        "ocr_native_mandatory_passed": required_statuses.count("passed"),
        "ocr_native_mandatory_failed": required_statuses.count("failure"),
        "ocr_native_mandatory_errored": required_statuses.count("error"),
        "ocr_native_mandatory_skipped": required_statuses.count("skipped"),
        "ocr_native_required_tests": required_ids_list,
    }


def write_summary(path: str | None, summary: dict[str, object]) -> None:
    write_json_summary(path, summary)


def append_step_summary(summary: dict[str, object]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    lines = [
        "## Native OCR test verification",
        "",
        f"- Verification contract: **{summary['verification_result']}**",
        f"- Mandatory native OCR tests expected: {summary['ocr_native_expected']}",
        f"- Mandatory native OCR tests collected: {summary['ocr_native_mandatory_collected']}",
        f"- Mandatory native OCR tests passed: {summary['ocr_native_mandatory_passed']}",
        f"- Mandatory native OCR tests failed: {summary['ocr_native_mandatory_failed']}",
        f"- Mandatory native OCR tests skipped: {summary['ocr_native_mandatory_skipped']}",
        f"- Total native testcases: {summary['total_test_count']} "
        f"(passed={summary['total_passed']}, failed={summary['total_failed']}, "
        f"errors={summary['total_errors']}, skipped={summary['total_skipped']})",
        "",
    ]
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def append_failure_step_summary(error: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    lines = [
        "## Native OCR test verification",
        "",
        "- Verification contract: **failure**",
        f"- Error: `{error}`",
        "",
    ]
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", required=True, help="Path to the native OCR JUnit XML report")
    parser.add_argument("--exit-code", required=True, type=int, help="Native OCR pytest process exit code")
    parser.add_argument("--timed-out", action="store_true", help="Mark execution as timed out")
    parser.add_argument("--cancelled", action="store_true", help="Mark execution as cancelled")
    parser.add_argument("--summary", help="Optional JSON summary artifact path")
    args = parser.parse_args()

    try:
        summary = verify_report(
            args.junit,
            args.exit_code,
            timed_out=args.timed_out,
            cancelled=args.cancelled,
        )
    except ResultVerificationError as exc:
        write_summary(
            args.summary,
            {
                "status": "failure",
                "verification_result": "failure",
                "exit_code": args.exit_code,
                "timed_out": args.timed_out,
                "cancelled": args.cancelled,
                "error": str(exc),
                "junit_path": args.junit,
            },
        )
        append_failure_step_summary(str(exc))
        print(f"native OCR test verification failed: {exc}", file=sys.stderr)
        return 1

    write_summary(args.summary, summary)
    append_step_summary(summary)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
