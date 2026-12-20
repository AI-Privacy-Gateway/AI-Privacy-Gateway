"""Fail-closed verification of deterministic OCR execution in local backend JUnit XML.

Fast CI installs the Python OCR extra and excludes tests marked ``ocr_native``.
This verifier checks the required deterministic OCR inventory against the actual
JUnit report so missing dependencies, skipped tests, collection errors or an
unexpected native-engine test cannot silently reduce Fast CI coverage.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

# Required deterministic OCR tests by JUnit classname and base test name.
# Parameterized tests map to the expected number of generated testcases.
REQUIRED_DETERMINISTIC_OCR_TESTS: dict[str, dict[str, int]] = {
    "tests.test_ocr_scaffold": {
        "test_ocr_flag_defaults_off": 1,
        "test_stub_engine_is_explicitly_unavailable": 1,
        "test_adapter_joins_words_and_rewrites_offsets": 1,
        "test_adapter_maps_char_offsets_to_pixel_boxes": 1,
        "test_adapter_delegates_to_the_engine": 1,
        "test_image_handler_is_registered_but_fails_closed": 1,
        "test_file_type_detector_still_identifies_png": 1,
        "test_flag_off_keeps_the_exact_image_rejection": 1,
        "test_flag_off_warn_mode_still_passes_through_with_a_warning": 1,
        "test_flag_on_uses_the_handler_and_fails_closed": 1,
    },
    "tests.test_ocr_pdf": {
        "test_line_breaks_between_ocr_lines_and_spaces_inside": 1,
        "test_bidi_controls_are_stripped_from_ocr_words": 1,
        "test_span_maps_to_whole_words_one_padded_box_per_line": 1,
        "test_padding_is_clamped_to_the_image": 1,
        "test_edit_without_a_word_fails_closed": 1,
        "test_segment_repr_never_shows_text": 1,
        "test_confidence_policy": 1,
        "test_confidence_policy_reads_env": 1,
        "test_digit_guard": 7,
        "test_digit_guard_off_and_line_bound": 1,
        "test_unknown_or_missing_engine_is_unavailable": 1,
        "test_ocr_text_offsets_still_match_after_cleaning": 1,
        "test_flag_off_scanned_pdf_keeps_the_old_blocker": 1,
        "test_scanned_page_is_masked_and_flattened": 1,
        "test_original_image_object_does_not_survive": 1,
        "test_hidden_text_layer_over_a_scan_is_treated_as_scanned": 1,
        "test_verification_blocks_what_is_still_readable": 1,
        "test_verification_runs_every_view": 1,
        "test_low_confidence_page_is_rejected": 1,
        "test_page_without_readable_text_is_rejected": 1,
        "test_missing_engine_keeps_the_scanned_page_blocker": 1,
        "test_too_many_scanned_pages_are_blocked": 1,
        "test_block_image_policy_still_refuses_scans": 1,
        "test_text_pages_next_to_a_scan_keep_character_level_masking": 1,
        "test_page_changed_between_scan_and_write_fails_closed": 1,
    },
}

# Native Tesseract tests must be excluded by the Fast CI marker expression.
NATIVE_OCR_TESTS: dict[str, tuple[str, ...]] = {
    "tests.test_ocr_pdf": ("test_real_tesseract_masks_a_rendered_scan",),
}


class ResultVerificationError(ValueError):
    """The local backend report does not prove the required test contract."""


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def testcase_id(case: ET.Element) -> str:
    classname = case.get("classname", "")
    name = case.get("name", "")
    return f"{classname}.{name}" if classname else name


def _base_test_name(name: str) -> str:
    return name.split("[", 1)[0]


def _required_base_test_name(name: str) -> str:
    if "[" not in name and "]" not in name:
        return name
    if not name.endswith("]") or name.count("[") != 1:
        raise ResultVerificationError(f"local backend JUnit report has an ambiguous test identifier: {name}")
    base, _, parameter = name.partition("[")
    if not base or not parameter[:-1]:
        raise ResultVerificationError(f"local backend JUnit report has an ambiguous test identifier: {name}")
    return base


def _case_status(case: ET.Element) -> str:
    tags = [_local_name(child.tag) for child in case]
    outcome_tags = [tag for tag in tags if tag in ("failure", "error", "skipped")]
    identifier = testcase_id(case)
    if len(outcome_tags) > 1:
        raise ResultVerificationError(
            f"local backend JUnit testcase has conflicting outcomes: {identifier}"
        )
    if "error" in tags:
        return "error"
    if "failure" in tags:
        return "failure"
    if "skipped" in tags:
        return "skipped"
    return "passed"


def _is_collection_error(case: ET.Element) -> bool:
    for child in case:
        if _local_name(child.tag) == "error":
            message = (child.get("message") or "").lower()
            if "collection" in message:
                return True
    return False


def _validate_junit_counters(root: ET.Element) -> None:
    root_name = _local_name(root.tag)
    if root_name not in ("testsuite", "testsuites"):
        raise ResultVerificationError("local backend JUnit report has an unexpected root element")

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
                raise ResultVerificationError(f"local backend JUnit {counter} counter is invalid") from exc
            if declared_count < 0 or declared_count != observed:
                raise ResultVerificationError(
                    f"local backend JUnit {counter} counter is inconsistent: "
                    f"declared={declared_count} observed={observed}"
                )


def _module_name_from_junit(testcase_name: str) -> str:
    normalized = testcase_name.removesuffix(".py").replace("/", ".")
    return normalized


def _required_inventory() -> tuple[int, int]:
    expected_tests = sum(
        count
        for module_tests in REQUIRED_DETERMINISTIC_OCR_TESTS.values()
        for count in module_tests.values()
    )
    excluded_native = sum(len(names) for names in NATIVE_OCR_TESTS.values())
    return expected_tests, excluded_native


def verify_report(
    path: str | Path,
    exit_code: int,
    *,
    timed_out: bool = False,
    cancelled: bool = False,
) -> dict[str, object]:
    report_path = Path(path)

    if timed_out:
        raise ResultVerificationError("local backend test execution timed out")
    if cancelled:
        raise ResultVerificationError("local backend test execution was cancelled")

    if not report_path.is_file():
        raise ResultVerificationError(f"local backend JUnit report is missing: {report_path}")

    try:
        root = ET.parse(report_path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ResultVerificationError(f"local backend JUnit report is malformed: {exc}") from exc

    _validate_junit_counters(root)
    cases = [node for node in root.iter() if _local_name(node.tag) == "testcase"]
    if not cases:
        raise ResultVerificationError("local backend JUnit report contains zero testcases")

    identifiers = [testcase_id(case) for case in cases]
    if any(not identifier for identifier in identifiers):
        raise ResultVerificationError("local backend JUnit report contains a testcase without an identifier")
    duplicates = sorted(identifier for identifier, count in Counter(identifiers).items() if count > 1)
    if duplicates:
        raise ResultVerificationError(
            "local backend JUnit report contains duplicate testcase identifiers: " + ", ".join(duplicates)
        )

    statuses: list[str] = []
    collection_errors: list[str] = []
    errors: list[str] = []
    failures: list[str] = []
    skipped: list[str] = []
    for case in cases:
        identifier = testcase_id(case)
        status = _case_status(case)
        statuses.append(status)
        if status == "error":
            if _is_collection_error(case):
                collection_errors.append(identifier)
            else:
                errors.append(identifier)
        elif status == "failure":
            failures.append(identifier)
        elif status == "skipped":
            skipped.append(identifier)

    if collection_errors:
        raise ResultVerificationError(
            "local backend JUnit report contains collection error(s): " + ", ".join(collection_errors)
        )
    if errors:
        raise ResultVerificationError("local backend JUnit report contains test error(s): " + ", ".join(errors))
    if failures:
        raise ResultVerificationError("local backend JUnit report contains test failure(s): " + ", ".join(failures))

    required_modules = set(REQUIRED_DETERMINISTIC_OCR_TESTS)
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
            "required deterministic OCR test module was skipped at collection: " + ", ".join(sorted(module_skips))
        )

    for case in cases:
        classname = case.get("classname", "")
        base_name = _base_test_name(case.get("name", ""))
        if base_name in NATIVE_OCR_TESTS.get(classname, ()):
            raise ResultVerificationError(
                f"native OCR test was not excluded from Fast CI selection: {testcase_id(case)}"
            )

    module_cases: dict[str, list[ET.Element]] = {module: [] for module in required_modules}
    for case in cases:
        classname = case.get("classname", "")
        if classname in module_cases:
            module_cases[classname].append(case)

    missing_modules = sorted(module for module, members in module_cases.items() if not members)
    if missing_modules:
        raise ResultVerificationError(
            "required deterministic OCR test module(s) missing from JUnit report: " + ", ".join(missing_modules)
        )

    missing_required: list[str] = []
    required_cases: list[ET.Element] = []
    for module, required_tests in REQUIRED_DETERMINISTIC_OCR_TESTS.items():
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
                        f"ambiguous required OCR test {qualified_name}: found {len(matches)} testcases"
                    )
                case = matches[0]
                if case.get("name", "") != test_name:
                    raise ResultVerificationError(
                        f"ambiguous identifier for required OCR test {qualified_name}: {case.get('name', '')}"
                    )
                required_cases.append(case)
                continue

            if len(matches) != expected_count:
                raise ResultVerificationError(
                    f"required parameterized OCR test {qualified_name} has {len(matches)} case(s); "
                    f"expected {expected_count}"
                )
            for case in matches:
                name = case.get("name", "")
                if not name.startswith(f"{test_name}[") or not name.endswith("]"):
                    raise ResultVerificationError(
                        f"ambiguous identifier for parameterized OCR test {qualified_name}: {name}"
                    )
                required_cases.append(case)

    if missing_required:
        raise ResultVerificationError(
            "local backend JUnit report omitted required deterministic OCR test(s): "
            + ", ".join(sorted(missing_required))
        )

    required_ids = {testcase_id(case) for case in required_cases}
    skipped_ocr: list[str] = []
    for case, status in zip(cases, statuses):
        classname = case.get("classname", "")
        if classname in required_modules and status == "skipped":
            skipped_ocr.append(testcase_id(case))
    if skipped_ocr:
        raise ResultVerificationError(
            "required deterministic OCR test(s) were skipped unexpectedly: " + ", ".join(sorted(skipped_ocr))
        )

    if exit_code != 0:
        raise ResultVerificationError(
            f"local backend pytest returned unexpected exit code {exit_code}; expected 0"
        )

    deterministic_cases = [
        case
        for module in sorted(required_modules)
        for case in module_cases[module]
        if _base_test_name(case.get("name", "")) not in NATIVE_OCR_TESTS.get(module, ())
    ]
    deterministic_statuses = [_case_status(case) for case in deterministic_cases]
    deterministic_skipped = deterministic_statuses.count("skipped")
    deterministic_executed = len(deterministic_cases) - deterministic_skipped
    deterministic_passed = deterministic_statuses.count("passed")
    deterministic_failed = deterministic_statuses.count("failure")
    deterministic_errored = deterministic_statuses.count("error")

    total_skipped = statuses.count("skipped")
    unrelated_skipped = [
        identifier
        for identifier, status in zip(identifiers, statuses)
        if status == "skipped" and identifier not in required_ids
    ]
    expected_tests, excluded_native = _required_inventory()
    native_excluded_tests = sorted(
        f"{module}::{name}"
        for module, names in NATIVE_OCR_TESTS.items()
        for name in names
    )

    return {
        "status": "success",
        "verification_result": "success",
        "exit_code": exit_code,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "junit_path": str(report_path),
        "total_test_count": len(cases),
        "total_passed": statuses.count("passed"),
        "total_failed": statuses.count("failure"),
        "total_errors": statuses.count("error"),
        "total_skipped": total_skipped,
        "unrelated_skipped": len(unrelated_skipped),
        "ocr_deterministic_expected": expected_tests,
        "ocr_deterministic_collected": len(deterministic_cases),
        "ocr_deterministic_executed": deterministic_executed,
        "ocr_deterministic_passed": deterministic_passed,
        "ocr_deterministic_failed": deterministic_failed,
        "ocr_deterministic_errored": deterministic_errored,
        "ocr_deterministic_skipped": deterministic_skipped,
        "ocr_native_excluded": excluded_native,
        "ocr_native_excluded_tests": native_excluded_tests,
    }


def write_summary(path: str | None, summary: dict[str, object]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def append_step_summary(summary: dict[str, object]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    lines = [
        "## Local backend OCR test verification",
        "",
        f"- Verification contract: **{summary['verification_result']}**",
        f"- Deterministic OCR tests collected: {summary['ocr_deterministic_collected']}",
        f"- Deterministic OCR tests executed: {summary['ocr_deterministic_executed']}",
        f"- Deterministic OCR tests passed: {summary['ocr_deterministic_passed']}",
        f"- Deterministic OCR tests failed: {summary['ocr_deterministic_failed']}",
        f"- Deterministic OCR tests skipped: {summary['ocr_deterministic_skipped']}",
        f"- Native OCR tests excluded: {summary['ocr_native_excluded']}",
        f"- Total testcases: {summary['total_test_count']} "
        f"(passed={summary['total_passed']}, failed={summary['total_failed']}, "
        f"errors={summary['total_errors']}, skipped={summary['total_skipped']})",
        "",
    ]
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", required=True, help="Path to the local backend JUnit XML report")
    parser.add_argument("--exit-code", required=True, type=int, help="Local backend pytest process exit code")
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
                "error": str(exc),
                "junit_path": args.junit,
            },
        )
        print(f"local backend test verification failed: {exc}", file=sys.stderr)
        return 1

    write_summary(args.summary, summary)
    append_step_summary(summary)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
