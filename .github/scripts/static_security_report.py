"""Run Bandit and publish a report-only static-security baseline."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCAN_TARGETS = (
    "local-backend",
    "cloud-backend",
    "packages/dlp_core",
    "scripts",
    ".github/scripts",
)


class ScanFailure(RuntimeError):
    """A static-security scan did not produce a trustworthy result."""


def component_for(path: str) -> str:
    path = path.replace("\\", "/")
    if path.startswith("./"):
        path = path[2:]
    if path.startswith(".github/"):
        return "ci-tooling"
    if "/eval/" in path or path.startswith("packages/dlp_core/eval/"):
        return "evaluation-red-team"
    if (
        "/tests/" in path
        or "/test_" in path
        or Path(path).name.startswith("test_")
        or path.endswith("/test_tier1.py")
    ):
        return "test-related"
    if path.startswith("local-backend/app/"):
        return "local-production"
    if path.startswith("cloud-backend/app/"):
        return "cloud-production"
    if path.startswith("packages/dlp_core/"):
        return "dlp-core-production"
    if path.startswith("scripts/"):
        return "scripts"
    if path.startswith("local-backend/"):
        return "local-utilities"
    if path.startswith("cloud-backend/"):
        return "cloud-utilities"
    return "other"


def classify_bandit(returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
    if returncode == 124:
        raise ScanFailure("timeout")
    if not stdout.strip():
        lower = stderr.lower()
        if "timed out" in lower or "timeout" in lower:
            raise ScanFailure("timeout")
        if "no such file" in lower or "not found" in lower:
            raise ScanFailure("scanner installation or missing target failure")
        if returncode not in (0, 1):
            raise ScanFailure(f"unexpected exit code {returncode}")
        raise ScanFailure("malformed or empty JSON output")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        lower = "\n".join((stdout, stderr)).lower()
        if "timeout" in lower or "timed out" in lower:
            raise ScanFailure("timeout") from exc
        raise ScanFailure("malformed or invalid JSON output") from exc
    if not isinstance(data, dict):
        raise ScanFailure("malformed Bandit JSON output")
    results = data.get("results")
    metrics = data.get("metrics")
    errors = data.get("errors")
    if not isinstance(results, list) or not isinstance(metrics, dict) or not isinstance(errors, list):
        raise ScanFailure("invalid Bandit JSON structure")
    if errors:
        raise ScanFailure("Bandit reported scan errors")
    if returncode not in (0, 1):
        raise ScanFailure(f"unexpected exit code {returncode}")

    valid_results: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            raise ScanFailure("invalid Bandit finding entry")
        required = (
            "filename", "line_number", "issue_severity", "issue_confidence",
            "test_id", "issue_text", "issue_cwe",
        )
        if any(key not in item for key in required):
            raise ScanFailure("invalid Bandit finding entry")
        if item["issue_severity"] not in ("LOW", "MEDIUM", "HIGH", "UNDEFINED"):
            raise ScanFailure("unexpected finding severity")
        if item["issue_confidence"] not in ("LOW", "MEDIUM", "HIGH", "UNDEFINED"):
            raise ScanFailure("unexpected finding confidence")
        cwe = item["issue_cwe"]
        if cwe is not None and not isinstance(cwe, dict):
            raise ScanFailure("invalid CWE metadata")
        valid_results.append(item)

    finding_count = len(valid_results)
    if (returncode == 0) != (finding_count == 0):
        raise ScanFailure("Bandit exit status did not match JSON findings")

    severities = Counter(str(item["issue_severity"]) for item in valid_results)
    confidences = Counter(str(item["issue_confidence"]) for item in valid_results)
    rules = Counter(str(item["test_id"]) for item in valid_results)
    components = Counter(component_for(str(item["filename"])) for item in valid_results)
    cwes = Counter()
    for item in valid_results:
        cwe = item["issue_cwe"]
        if isinstance(cwe, dict) and cwe.get("id") is not None:
            cwes[str(cwe["id"])] += 1

    files_scanned = sum(
        1 for key, value in metrics.items()
        if key != "_totals" and isinstance(value, dict)
    )
    high_priority = [
        item for item in valid_results
        if item["issue_severity"] == "HIGH" or item["issue_confidence"] == "HIGH"
    ]
    return {
        "status": "findings" if finding_count else "clean",
        "files_scanned": files_scanned,
        "finding_count": finding_count,
        "severities": dict(severities),
        "confidences": dict(confidences),
        "rules": dict(rules),
        "components": dict(components),
        "cwes": dict(cwes),
        "high_priority_count": len(high_priority),
    }


def run_bandit(timeout: int) -> dict[str, Any]:
    if shutil.which(sys.executable) is None:
        raise ScanFailure("scanner installation failure")
    missing = [target for target in SCAN_TARGETS if not (ROOT / target).exists()]
    if missing:
        raise ScanFailure("missing scan target: " + ", ".join(missing))
    try:
        result = subprocess.run(
            [sys.executable, "-m", "bandit", "-r", *SCAN_TARGETS, "-f", "json", "-q"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise ScanFailure("scanner installation failure") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanFailure("timeout") from exc
    return classify_bandit(result.returncode, result.stdout, result.stderr)


def _bandit_version() -> str:
    try:
        return version("bandit")
    except PackageNotFoundError:
        return "unknown"


def render_summary(result: dict[str, Any]) -> str:
    lines = [
        "## Python static security — Bandit baseline",
        "",
        f"- Scanner: `bandit=={_bandit_version()}`",
        f"- Result: **{result['status']}**",
        f"- Files scanned: {result['files_scanned']}",
        f"- Findings: {result['finding_count']}",
        "",
        "| Severity | Count |",
        "| --- | ---: |",
    ]
    for severity in ("HIGH", "MEDIUM", "LOW", "UNDEFINED"):
        lines.append(f"| {severity} | {result['severities'].get(severity, 0)} |")
    lines.extend(("", "| Confidence | Count |", "| --- | ---: |"))
    for confidence in ("HIGH", "MEDIUM", "LOW", "UNDEFINED"):
        lines.append(f"| {confidence} | {result['confidences'].get(confidence, 0)} |")
    lines.extend(("", "| Component | Findings |", "| --- | ---: |"))
    for component, count in sorted(result["components"].items(), key=lambda pair: (-pair[1], pair[0])):
        lines.append(f"| `{component}` | {count} |")
    lines.extend(("", "| Rule | Findings |", "| --- | ---: |"))
    for rule, count in sorted(result["rules"].items(), key=lambda pair: (-pair[1], pair[0])):
        lines.append(f"| `{rule}` | {count} |")
    lines.extend(("", f"- High-severity or high-confidence findings: {result['high_priority_count']}", "- Policy: report-only; historical findings are not blocked.", ""))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        result = run_bandit(args.timeout)
    except ScanFailure as exc:
        print(f"Static security scan incomplete: {exc}", file=sys.stderr)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with Path(summary_path).open("a", encoding="utf-8") as summary:
                summary.write("## Python static security — Bandit baseline\n\n- Result: **incomplete — " + str(exc).replace("\n", " ") + "**\n\n")
        return 2
    report = render_summary(result)
    print(report)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            summary.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
