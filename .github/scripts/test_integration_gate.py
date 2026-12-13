"""Synthetic fixtures for integration_gate.py."""

from __future__ import annotations

import json

from integration_gate import EXPECTED, validate_needs


def success_needs() -> str:
    return json.dumps({name: {"result": "success"} for name in EXPECTED})


def expect_fail(raw: str, label: str) -> None:
    try:
        failures = validate_needs(raw)
    except ValueError:
        print(f"{label}: rejected")
        return
    if not failures:
        raise SystemExit(f"{label}: fixture unexpectedly passed")
    print(f"{label}: rejected ({', '.join(failures)})")


if __name__ == "__main__":
    success_failures = validate_needs(success_needs())
    if success_failures:
        raise SystemExit(f"success fixture failed: {success_failures}")
    print("success fixture: accepted")

    expect_fail('{"local-integration":', "malformed JSON")
    expect_fail("[]", "non-object needs")
    expect_fail(json.dumps({name: {"result": "success"} for name in EXPECTED[:-1]}), "missing job")
    expect_fail(json.dumps({name: {"result": "success"} for name in EXPECTED[:-1]} | {"cloud-container": {"result": "skipped"}}), "skipped job")
    expect_fail(json.dumps({name: {"result": "success"} for name in EXPECTED[:-1]} | {"cloud-container": {"result": "cancelled"}}), "cancelled job")
    expect_fail(json.dumps({name: {"result": "success"} for name in EXPECTED[:-1]} | {"cloud-container": {"result": "failure"}}), "failed job")
