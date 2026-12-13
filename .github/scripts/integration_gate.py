"""Fail closed validation for the Integration CI mandatory needs map."""

from __future__ import annotations

import json
import os

EXPECTED = (
    "local-integration",
    "cloud-integration",
    "local-container",
    "cloud-container",
)


def validate_needs(raw: str) -> list[str]:
    try:
        needs = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"integration-required could not parse needs JSON: {exc}") from exc

    if not isinstance(needs, dict):
        raise ValueError("integration-required expected needs to be a JSON object")

    failures: list[str] = []
    for name in EXPECTED:
        job = needs.get(name)
        result = job.get("result") if isinstance(job, dict) else None
        print(f"{name}: {result}")
        if result != "success":
            failures.append(f"{name}={result}")
    return failures


def main() -> int:
    raw = os.environ.get("NEEDS_JSON", "")
    try:
        failures = validate_needs(raw)
    except ValueError as exc:
        print(exc)
        return 1

    if failures:
        print("mandatory integration jobs must all succeed:", ", ".join(failures))
        return 1
    print("all mandatory integration jobs succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
