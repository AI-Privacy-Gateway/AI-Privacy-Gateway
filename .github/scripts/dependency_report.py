"""Run and classify pip-audit/npm audit results for CI reporting."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


class ScanFailure(RuntimeError):
    """A dependency scan did not produce a trustworthy result."""


def classify_pip_audit(returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
    if not stdout.strip():
        lower = stderr.lower()
        if returncode == 124 or "timeout" in lower or "timed out" in lower:
            raise ScanFailure("timeout")
        if any(term in lower for term in ("network", "proxy", "dns", "tls", "ssl", "connect")):
            raise ScanFailure("advisory service or network failure")
        if any(term in lower for term in ("resolution", "resolver", "could not find", "no matching")):
            raise ScanFailure("dependency resolution failure")
        if "no module named" in lower or "not found" in lower:
            raise ScanFailure("scanner installation failure")
        if returncode not in (0, 1):
            raise ScanFailure(f"unexpected exit code {returncode}")
        raise ScanFailure("invalid or empty scanner output")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        if returncode == 124:
            raise ScanFailure("timeout") from exc
        if stderr:
            lower = stderr.lower()
            if any(term in lower for term in ("timeout", "timed out")):
                raise ScanFailure("timeout") from exc
            if any(term in lower for term in ("network", "proxy", "dns", "tls", "ssl", "connect")):
                raise ScanFailure("advisory service or network failure") from exc
        raise ScanFailure("invalid or malformed scanner output") from exc
    if not isinstance(data, dict) or not isinstance(data.get("dependencies"), list):
        raise ScanFailure("invalid or malformed scanner output")
    dependencies = data["dependencies"]
    audited: list[dict[str, Any]] = []
    for item in dependencies:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]:
            raise ScanFailure("invalid or malformed scanner output")
        if "skip_reason" in item:
            if not isinstance(item["skip_reason"], str) or not item["skip_reason"] or item.get("vulns"):
                raise ScanFailure("invalid or malformed scanner output")
            continue
        if (
            not isinstance(item.get("version"), str)
            or not item["version"]
            or not isinstance(item.get("vulns"), list)
        ):
            raise ScanFailure("invalid or malformed scanner output")
        for vuln in item["vulns"]:
            if not isinstance(vuln, dict) or not isinstance(vuln.get("id"), str) or not vuln["id"]:
                raise ScanFailure("invalid or malformed scanner output")
        audited.append(item)
    vulnerable = [item for item in audited if item["vulns"]]
    if returncode not in (0, 1):
        raise ScanFailure(f"unexpected exit code {returncode}")
    if (returncode == 0) != (not vulnerable):
        raise ScanFailure("pip-audit exit status did not match vulnerability output")
    if vulnerable:
        return {"status": "vulnerabilities", "dependencies": len(dependencies), "vulnerable": vulnerable}
    return {"status": "clean", "dependencies": len(dependencies), "vulnerable": []}


def classify_npm_audit(returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
    if returncode == 124:
        raise ScanFailure("timeout")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        lower = "\n".join((stdout, stderr)).lower()
        if any(term in lower for term in ("timeout", "timed out")):
            raise ScanFailure("timeout") from exc
        if any(term in lower for term in ("enotfound", "eai_again", "network", "proxy", "tls", "ssl", "certificate")):
            raise ScanFailure("advisory service or network failure") from exc
        raise ScanFailure("invalid or malformed scanner output") from exc
    if not isinstance(data, dict):
        raise ScanFailure("invalid or malformed scanner output")
    if "error" in data:
        raise ScanFailure("advisory service or network failure")
    metadata = data.get("metadata")
    vulnerabilities = data.get("vulnerabilities")
    if not isinstance(metadata, dict) or not isinstance(vulnerabilities, dict):
        raise ScanFailure("invalid or malformed scanner output")
    counts = metadata.get("vulnerabilities")
    if not isinstance(counts, dict) or "total" not in counts:
        raise ScanFailure("invalid or malformed scanner output")
    for key, value in counts.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ScanFailure("invalid or malformed scanner output")
    total = sum(value for key, value in counts.items() if key != "total")
    if total != counts["total"]:
        raise ScanFailure("invalid or malformed scanner output")
    for value in vulnerabilities.values():
        if not isinstance(value, dict):
            raise ScanFailure("invalid or malformed scanner output")
    listed = len(vulnerabilities)
    if returncode not in (0, 1):
        raise ScanFailure(f"unexpected exit code {returncode}")
    if (returncode == 0) != (total == 0 and listed == 0):
        raise ScanFailure("npm audit exit status did not match vulnerability output")
    return {"status": "vulnerabilities" if total else "clean", "metadata": counts, "vulnerabilities": vulnerabilities}


def run_scan(kind: str, component: str, timeout: int, path: str | None) -> dict[str, Any]:
    executable = "pip-audit" if kind == "pip-audit" else "npm"
    if shutil.which(executable) is None:
        raise ScanFailure("scanner installation failure")
    if kind == "pip-audit":
        command = [executable, "--format=json", "--progress-spinner=off"]
        if path:
            command.extend(["--path", path])
    else:
        command = [executable, "audit", "--json", "--omit=optional"]
    try:
        result = subprocess.run(command, cwd=ROOT if kind == "pip-audit" else ROOT / component,
                                capture_output=True, text=True, check=False, timeout=timeout)
    except FileNotFoundError as exc:
        raise ScanFailure("scanner installation failure") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanFailure("timeout") from exc
    if kind == "pip-audit":
        return classify_pip_audit(result.returncode, result.stdout, result.stderr)
    return classify_npm_audit(result.returncode, result.stdout, result.stderr)


def severity_counts(result: dict[str, Any]) -> dict[str, int]:
    if "metadata" in result:
        counts = result["metadata"]
        return {name: int(counts[name]) for name in ("critical", "high", "moderate", "low", "info") if isinstance(counts.get(name), int)}
    return {}


def render_summary(component: str, kind: str, result: dict[str, Any]) -> str:
    status = result["status"]
    lines = [f"## Dependency audit — `{component}`", "", f"- Scanner: `{kind}`", f"- Result: **{status}**"]
    if kind == "pip-audit":
        lines.append(f"- Resolved dependencies: {result['dependencies']}")
        lines.append(f"- Vulnerable packages: {len(result['vulnerable'])}")
    else:
        counts = severity_counts(result)
        lines.append("- Severity: " + (", ".join(f"{key}={value}" for key, value in counts.items()) or "none"))
    lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("pip-audit", "npm-audit"))
    parser.add_argument("--component", required=True)
    parser.add_argument("--path")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--json-report", help="Optional path for the complete scanner result as JSON")
    args = parser.parse_args(argv)
    try:
        result = run_scan(args.kind, args.component, args.timeout, args.path)
    except ScanFailure as exc:
        print(f"Dependency scan incomplete ({args.component}, {args.kind}): {exc}", file=sys.stderr)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with Path(summary_path).open("a", encoding="utf-8") as summary:
                summary.write(f"## Dependency audit — `{args.component}`\n\n- Scanner: `{args.kind}`\n- Result: **incomplete — {exc}**\n\n")
        return 2
    if args.json_report:
        try:
            report_path = Path(args.json_report)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(
                json.dumps(
                    {
                        "component": args.component,
                        "kind": args.kind,
                        "status": result["status"],
                        "dependencies": result.get("dependencies"),
                        "vulnerable": result.get("vulnerable", []),
                    },
                    indent=2,
                    sort_keys=True,
                ) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"Could not write dependency JSON report: {exc}", file=sys.stderr)
            return 2
    report = render_summary(args.component, args.kind, result)
    print(report, end="")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            summary.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
