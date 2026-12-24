"""Run report-only Python quality checks and fail on tool/infrastructure errors."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FORMAT_TARGETS = ("local-backend", "cloud-backend", "packages/dlp_core", "scripts")
MYPY_TARGETS = (
    "packages/dlp_core/features.py",
    "packages/dlp_core/span.py",
    "packages/dlp_core/policy.py",
    "packages/dlp_core/tier1/config.py",
    "packages/dlp_core/tier1/validators.py",
)
MYPY_DIAGNOSTIC = re.compile(
    r"^(?P<path>.+?):(?P<line>\d+): (?P<severity>error|note): .*?"
    r"(?:\[(?P<code>[a-zA-Z0-9-]+)\])?$"
)


class ToolFailure(RuntimeError):
    """A check could not produce a trustworthy baseline result."""


def classify_ruff(returncode: int, stdout: str, stderr: str) -> list[dict[str, Any]]:
    if stderr.strip() or returncode not in (0, 1):
        raise ToolFailure(f"Ruff format execution failed (exit {returncode})")
    try:
        diagnostics = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ToolFailure("Ruff format did not return valid JSON diagnostics") from exc
    if not isinstance(diagnostics, list):
        raise ToolFailure("Ruff format diagnostics were not a JSON list")
    for item in diagnostics:
        if (
            not isinstance(item, dict)
            or item.get("code") != "unformatted"
            or item.get("severity") != "error"
            or not isinstance(item.get("filename"), str)
        ):
            raise ToolFailure("Ruff format returned an unexpected diagnostic")
    if (returncode == 0) != (not diagnostics):
        raise ToolFailure("Ruff format exit status did not match its diagnostics")
    return diagnostics


def classify_mypy(returncode: int, stdout: str, stderr: str) -> list[tuple[str, str]]:
    output = "\n".join(part for part in (stdout, stderr) if part).strip()
    if returncode == 0:
        if output:
            raise ToolFailure("mypy returned unexpected output without diagnostics")
        return []
    if returncode != 1 or not output:
        raise ToolFailure(f"mypy execution failed (exit {returncode})")

    diagnostics: list[tuple[str, str]] = []
    for line in output.splitlines():
        match = MYPY_DIAGNOSTIC.fullmatch(line)
        if match is None:
            raise ToolFailure("mypy returned output that was not a type diagnostic")
        if match.group("severity") == "error":
            module = Path(match.group("path")).as_posix()
            code = match.group("code") or "uncategorized"
            diagnostics.append((module, code))
    if not diagnostics:
        raise ToolFailure("mypy exited with diagnostics but no type errors were found")
    return diagnostics


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolFailure(f"Could not complete {Path(command[2]).name} quality check") from exc


def _tracked_python_files() -> int:
    try:
        result = subprocess.run(
            ["git", "ls-files", "--", "*.py"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolFailure("Could not enumerate tracked Python files for Ruff format") from exc
    if result.returncode != 0:
        raise ToolFailure("Could not enumerate tracked Python files for Ruff format")
    return sum(
        line.endswith(".py") and any(line.startswith(f"{target}/") for target in FORMAT_TARGETS)
        for line in result.stdout.splitlines()
    )


def _component(path: str) -> str:
    relative = Path(path).resolve().relative_to(ROOT).as_posix()
    for target in FORMAT_TARGETS:
        if relative.startswith(f"{target}/"):
            return target
    raise ToolFailure("Ruff reported a file outside the requested formatting scope")


def collect_report() -> str:
    ruff = _run(
        [
            sys.executable,
            "-m",
            "ruff",
            "format",
            "--check",
            "--output-format",
            "json",
            *FORMAT_TARGETS,
        ]
    )
    format_diagnostics = classify_ruff(ruff.returncode, ruff.stdout, ruff.stderr)
    total_files = _tracked_python_files()
    component_findings = Counter(_component(item["filename"]) for item in format_diagnostics)

    mypy = _run([sys.executable, "-m", "mypy", "--config-file", ".mypy.ini", "--no-incremental"])
    type_diagnostics = classify_mypy(mypy.returncode, mypy.stdout, mypy.stderr)
    type_codes = Counter(code for _, code in type_diagnostics)

    lines = [
        "## Python quality baseline (report-only)",
        "",
        "| Check | Scope | Result | Policy |",
        "| --- | ---: | ---: | --- |",
        f"| Ruff format | {total_files} files | {len(format_diagnostics)} need formatting | Report-only |",
        f"| mypy | {len(MYPY_TARGETS)} modules | {len(type_diagnostics)} type errors | Report-only |",
        "",
        "| Formatting component | Files needing formatting |",
        "| --- | ---: |",
    ]
    lines.extend(f"| `{target}` | {component_findings[target]} |" for target in FORMAT_TARGETS)
    lines.extend(("", "| mypy error code | Count |", "| --- | ---: |"))
    lines.extend(f"| `{code}` | {count} |" for code, count in sorted(type_codes.items()))
    if not type_codes:
        lines.append("| None | 0 |")
    return "\n".join(lines) + "\n"


def main() -> int:
    try:
        report = collect_report()
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with Path(summary_path).open("a", encoding="utf-8") as summary:
                summary.write(report)
        else:
            print(report, end="")
    except ToolFailure as exc:
        print(f"Python quality reporting failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())