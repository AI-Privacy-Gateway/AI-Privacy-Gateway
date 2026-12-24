"""Fail-closed verification of deterministic OCR and visual tests in local backend JUnit XML.

Fast CI installs the Python OCR extra and excludes tests marked ``ocr_native``.
This verifier checks the required deterministic OCR/visual inventory against the
actual JUnit report so missing dependencies, skipped tests, collection errors or an
unexpected native-engine test cannot silently reduce Fast CI coverage.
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
    base_test_name,
    case_status,
    ensure_zero_exit,
    parse_junit_report,
    testcase_id,
    write_json_summary,
)

LABEL = "local backend"

# Required deterministic OCR/visual tests by JUnit classname and base test name.
# Parameterized tests map to the expected number of generated testcases.
REQUIRED_DETERMINISTIC_OCR_TESTS: dict[str, dict[str, int]] = {
    "tests.test_ocr_scaffold": {
        "test_ocr_flag_defaults_off": 1,
        "test_stub_engine_is_explicitly_unavailable": 1,
        "test_adapter_joins_words_and_rewrites_offsets": 1,
        "test_adapter_maps_char_offsets_to_pixel_boxes": 1,
        "test_adapter_delegates_to_the_engine": 1,
        "test_image_handler_is_registered_and_refuses_when_the_flag_is_off": 1,
        "test_file_type_detector_still_identifies_png": 1,
        "test_flag_off_keeps_the_exact_image_rejection": 1,
        "test_flag_off_warn_mode_still_passes_through_with_a_warning": 1,
        "test_flag_on_without_an_ocr_engine_fails_closed": 1,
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
    "tests.test_ocr_failclosed": {
        "test_verify_blocker_timeout_during_verification_fails_closed": 1,
        "test_verify_blocker_engine_unavailable_during_verification_fails_closed": 1,
        "test_verify_blocker_engine_error_during_verification_fails_closed": 1,
        "test_verify_blocker_checked_before_residual_scan": 1,
        "test_verify_without_blockers_still_passes": 1,
        "test_verify_page_with_text_but_no_words_is_unverified": 1,
        "test_verify_fully_redacted_page_is_blank_and_passes": 1,
        "test_blank_scanned_page_passes_as_blank": 1,
        "test_page_with_ink_but_no_words_is_still_rejected_when_masking": 1,
        "test_verify_ocr_segments_without_page_status_fail_closed": 1,
        "test_verify_scanned_page_missing_from_report_fails_closed": 1,
        "test_strict_mode_masking_passes_with_full_coverage": 1,
        "test_strict_mode_degraded_detection_during_verification_blocks": 1,
        "test_non_strict_degraded_verification_is_reported_not_hidden": 1,
        "test_critical_detector_failure_during_verification_blocks": 1,
        "test_ink_coverage_finds_text_like_region_with_no_word": 1,
        "test_ink_coverage_ignores_rules_dust_and_counts_graphics_separately": 1,
        "test_ink_coverage_blank_and_redaction_fill_are_not_ink": 1,
        "test_region_labelling_matches_a_flood_fill": 1,
        "test_partly_recognised_page_with_a_large_miss_is_rejected": 1,
        "test_partly_recognised_page_with_a_small_miss_is_redacted": 1,
        "test_verify_text_region_no_view_reads_blocks": 1,
        "test_region_reread_recovers_text_the_page_pass_dropped_when_masking": 1,
        "test_region_reread_recovers_text_no_verification_view_read": 1,
        "test_region_reread_text_goes_through_the_detectors": 1,
        "test_verify_region_read_by_any_view_counts_as_verified": 1,
        "test_page_timeout_is_passed_to_the_engine_and_blocks": 1,
        "test_in_process_engine_overrunning_its_page_timeout_blocks": 1,
        "test_document_budget_stops_a_long_document": 1,
        "test_document_budget_is_shared_by_masking_and_verification": 1,
        "test_nested_budget_never_extends_the_outer_one": 1,
        "test_tesseract_temp_dir_is_private_and_removed_on_success": 1,
        "test_tesseract_temp_dir_removed_on_engine_error": 1,
        "test_tesseract_timeout_kills_the_process_and_removes_the_temp_dir": 1,
        "test_tesseract_page_timeout_comes_from_config": 1,
        "test_tesseract_temp_dir_removed_when_the_call_is_interrupted": 1,
        "test_tesseract_timeout_in_the_pipeline_releases_nothing": 1,
        "test_tesseract_output_must_parse": 1,
        "test_experimental_engine_is_refused_by_default": 1,
        "test_experimental_engine_needs_an_explicit_opt_in": 1,
        "test_unvalidated_engine_configured_for_the_pipeline_blocks": 1,
        "test_strict_mode_refuses_an_opted_in_experimental_engine": 1,
        "test_non_strict_mode_warns_about_an_experimental_engine": 1,
    },
    "tests.test_multimodal": {
        "test_text_short_values_and_substrings_untouched": 1,
        "test_text_encoding_and_line_endings_preserved": 3,
        "test_clean_text_unchanged": 1,
        "test_word_masks_across_runs_keeps_formatting_and_untouched_text": 1,
        "test_word_hyperlink_target_and_text_masked": 1,
        "test_word_tracked_deletion_and_comments_block": 1,
        "test_word_image_only_blocks_but_image_plus_text_warns": 1,
        "test_corrupt_docx_fails_closed": 1,
        "test_excel_masks_strings_formulas_comments_hidden_sheets_keeps_numbers": 1,
        "test_excel_sheet_name_with_sensitive_data_blocks": 1,
        "test_pdf_masks_only_detected_characters_and_removes_original_text": 1,
        "test_pdf_scanned_and_empty_block": 1,
        "test_pdf_link_target_with_sensitive_data_is_removed": 1,
        "test_strict_mode_blocks_degraded_coverage": 1,
        "test_critical_detector_failure_blocks_and_leaves_no_output": 1,
        "test_unknown_and_missing_inputs": 1,
        "test_same_person_same_fake_across_files_in_one_conversation": 1,
        "test_image_card_and_email_are_painted_and_the_output_is_verified": 1,
        "test_image_with_a_blind_verifier_is_not_released": 1,
        "test_low_confidence_image_is_rejected_not_masked": 1,
        "test_no_ocr_engine_blocks_the_image": 1,
        "test_missing_visual_detectors_block_a_standalone_image": 1,
        "test_faces_are_painted_over": 1,
        "test_a_face_still_visible_in_the_output_blocks_the_file": 1,
        "test_qr_payload_with_pii_is_masked_and_the_code_painted": 1,
        "test_qr_without_pii_is_left_readable": 1,
        "test_undecodable_codes_are_always_painted": 1,
        "test_unmappable_span_blocks_the_write": 1,
        "test_image_changed_between_scan_and_write_fails_closed": 1,
        "test_jpeg_output_drops_exif": 1,
        "test_webp_is_detected_by_content_and_round_trips": 1,
        "test_oversized_image_is_refused_from_the_header": 1,
        "test_other_raster_formats_fail_closed": 1,
        "test_block_policy_still_refuses_images_with_ocr_on": 1,
        "test_scanned_pdf_pages_now_get_visual_detection": 1,
        "test_scanned_pdf_without_visual_detectors_keeps_the_warning": 1,
        "test_signature_next_to_a_cue_is_found_and_a_bare_rule_is_not": 1,
        "test_arabic_signature_cue_is_recognised": 1,
        "test_f3_metrics_are_recorded_without_content": 1,
        "test_a_lone_qr_code_on_a_large_page_is_found": 1,
        "test_an_image_that_is_only_a_harmless_qr_code_passes": 1,
        "test_a_photo_with_no_text_passes_with_only_the_face_painted": 1,
        "test_text_the_engine_cannot_read_at_all_still_blocks_an_image": 1,
    },
    "tests.test_ooxml_and_images": {
        "test_metadata_is_scrubbed_from_docx": 1,
        "test_tracked_change_author_names_are_removed": 1,
        "test_reviewer_list_part_is_dropped_with_its_relationship": 1,
        "test_uninspectable_parts_block_by_default_and_warn_when_configured": 3,
        "test_warn_mode_still_blocks_hard_evidence_inside_the_unscanned_part": 1,
        "test_custom_xml_with_text_blocks": 1,
        "test_alt_text_and_picture_names_are_masked": 1,
        "test_xlsx_metadata_is_scrubbed": 1,
        "test_standalone_image_default_blocks_and_warn_passes_it_through_unchanged": 1,
        "test_images_inside_documents_follow_the_policy": 1,
        "test_image_policy_comes_from_the_cloud_tenant_config": 1,
        "test_parts_policy_env_defaults_to_block": 1,
        "test_docx_picture_is_ocred_masked_and_verified": 1,
        "test_docx_picture_with_a_blind_verifier_is_not_released": 1,
        "test_docx_picture_without_findings_is_left_byte_identical": 1,
        "test_block_policy_still_blocks_documents_with_pictures": 1,
        "test_docx_picture_that_cannot_be_inspected_follows_the_policy": 1,
        "test_docx_pictures_fall_back_to_the_policy_without_an_ocr_engine": 1,
        "test_docx_pictures_fall_back_to_the_policy_without_visual_detectors": 1,
        "test_xlsx_pictures_are_ocred_and_redacted_when_openpyxl_keeps_them": 1,
        "test_xlsx_pictures_without_ocr_keep_the_pre_f3_policy": 1,
    },
    "tests.test_visual_types": {
        "test_visual_region_normalises_label_and_bbox": 1,
        "test_ocr_word_keeps_text_and_offsets": 1,
        "test_invalid_visual_regions_are_rejected": 6,
        "test_invalid_ocr_words_are_rejected": 5,
        "test_types_are_frozen": 1,
    },
}

# Native Tesseract/YuNet tests must be excluded by the Fast CI marker expression.
NATIVE_OCR_TESTS: dict[str, tuple[str, ...]] = {
    "tests.test_ocr_pdf": (
        "test_real_tesseract_masks_a_rendered_scan",
        "test_real_tesseract_arabic_scan_end_to_end",
    ),
    "tests.test_ocr_failclosed": (
        "test_real_tesseract_writes_nothing_to_the_temp_dir",
        "test_real_tesseract_timeout_raises",
    ),
    "tests.test_multimodal": (
        "test_real_tesseract_and_yunet_mask_a_rendered_card",
    ),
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
    report = parse_junit_report(
        path,
        label=LABEL,
        timed_out=timed_out,
        cancelled=cancelled,
    )
    cases = list(report.cases)
    identifiers = list(report.identifiers)
    statuses = list(report.statuses)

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
        base_name = base_test_name(case.get("name", ""))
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

    ensure_zero_exit(exit_code, label=LABEL)

    deterministic_cases = [
        case
        for module in sorted(required_modules)
        for case in module_cases[module]
        if base_test_name(case.get("name", "")) not in NATIVE_OCR_TESTS.get(module, ())
    ]
    deterministic_statuses = [case_status(case, label=LABEL) for case in deterministic_cases]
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
        "junit_path": str(report.path),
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
    write_json_summary(path, summary)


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
