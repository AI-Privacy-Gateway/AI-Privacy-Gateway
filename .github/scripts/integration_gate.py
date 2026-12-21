"""Fail-closed validation for required CI gate needs maps.

Fast CI (`required-checks`) and Integration CI (`integration-required`) both
call this script with their expected upstream job list via `--expected`.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence


def validate_needs(raw: str, expected: Sequence[str], gate_name: str) -> list[str]:
    """Return one failure entry for each expected job that did not succeed."""
    try:
        needs = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{gate_name} could not parse needs JSON: {exc}") from exc

    if not isinstance(needs, dict):
        raise ValueError(f"{gate_name} expected needs to be a JSON object")

    failures: list[str] = []
    for name in expected:
        job = needs.get(name)
        result = job.get("result") if isinstance(job, dict) else None
        print(f"{name}: {result}")
        if result != "success":
            failures.append(f"{name}={result}")
    return failures


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gate-name",
        required=True,
        help="aggregate job name used in diagnostics",
    )
    parser.add_argument(
        "--expected",
        nargs="+",
        required=True,
        metavar="JOB",
        help="upstream job IDs that must all report success",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    raw = os.environ.get("NEEDS_JSON", "")
    try:
        failures = validate_needs(raw, args.expected, args.gate_name)
    except ValueError as exc:
        print(exc)
        return 1

    if failures:
        print("mandatory jobs must all succeed:", ", ".join(failures))
        return 1
    print("all mandatory jobs succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
