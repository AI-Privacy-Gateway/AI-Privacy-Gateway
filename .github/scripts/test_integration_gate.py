"""Synthetic fixtures for integration_gate.py."""

from __future__ import annotations

import json
import os
from unittest.mock import patch

from integration_gate import main, validate_needs

FAST_EXPECTED = (
    "code-quality",
    "secret-scanning",
    "local-backend",
    "ocr-multimodal",
    "cloud-backend",
    "extension",
    "dashboard",
    "website",
)

INTEGRATION_EXPECTED = (
    "local-integration",
    "cloud-integration",
    "local-container",
    "cloud-container",
    "ocr-integration",
)


def success_needs(expected: tuple[str, ...]) -> str:
    return json.dumps({name: {"result": "success"} for name in expected})


def expect_fail(raw: str, label: str, expected: tuple[str, ...]) -> None:
    try:
        failures = validate_needs(raw, expected, "test-gate")
    except ValueError:
        print(f"{label}: rejected")
        return
    if not failures:
        raise SystemExit(f"{label}: fixture unexpectedly passed")
    print(f"{label}: rejected ({', '.join(failures)})")


def check_success(expected: tuple[str, ...], label: str) -> None:
    failures = validate_needs(success_needs(expected), expected, "test-gate")
    if failures:
        raise SystemExit(f"{label} success fixture failed: {failures}")
    print(f"{label} success fixture: accepted")


def check_cli(expected: tuple[str, ...], label: str) -> None:
    with patch.dict(os.environ, {"NEEDS_JSON": success_needs(expected)}):
        code = main(["--gate-name", label, "--expected", *expected])
    if code != 0:
        raise SystemExit(f"{label} CLI success fixture failed: {code}")

    with patch.dict(os.environ, {"NEEDS_JSON": success_needs(expected[:-1])}):
        code = main(["--gate-name", label, "--expected", *expected])
    if code == 0:
        raise SystemExit(f"{label} CLI failure fixture unexpectedly passed")
    print(f"{label} CLI fixtures: accepted")


if __name__ == "__main__":
    for expected, label in (
        (FAST_EXPECTED, "fast-gate"),
        (INTEGRATION_EXPECTED, "integration-gate"),
    ):
        check_success(expected, label)
        expect_fail('{"code-quality":', "malformed JSON", expected)
        expect_fail("[]", "non-object needs", expected)
        expect_fail(
            json.dumps({name: {"result": "success"} for name in expected[:-1]}),
            "missing job",
            expected,
        )
        for result in ("failure", "cancelled", "skipped", "neutral"):
            needs = {name: {"result": "success"} for name in expected[:-1]}
            needs[expected[-1]] = {"result": result}
            expect_fail(json.dumps(needs), f"{result} job", expected)
        needs = {name: {"result": "success"} for name in expected[:-1]}
        needs[expected[-1]] = "success"
        expect_fail(json.dumps(needs), "non-object job", expected)
        check_cli(expected, label)

    for expected, ocr_job in (
        (FAST_EXPECTED, "ocr-multimodal"),
        (INTEGRATION_EXPECTED, "ocr-integration"),
    ):
        missing_ocr = {
            name: {"result": "success"} for name in expected if name != ocr_job
        }
        expect_fail(json.dumps(missing_ocr), f"missing {ocr_job} job", expected)
        for result in ("failure", "cancelled", "skipped", "neutral", None):
            needs = {name: {"result": "success"} for name in expected}
            needs[ocr_job] = {"result": result}
            expect_fail(json.dumps(needs), f"{ocr_job} {result} result", expected)
