"""Report Hadolint and Trivy container security results without blocking findings."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HADOLINT_TARGETS = ("local-backend/Dockerfile", "cloud-backend/Dockerfile")
TRIVY_DB_FAILURE_TERMS = (
    "database",
    "db error",
    "db download",
    "db repository",
    "vulnerability db",
)
TRIVY_NETWORK_FAILURE_TERMS = ("network", "proxy", "dns", "tls", "ssl", "connection refused")


class ScanFailure(RuntimeError):
    """A container scan did not produce a trustworthy result."""


def scanner_version(env_name: str, default: str) -> str:
    return os.environ.get(env_name) or default


def classify_trivy_failure(
    stdout: str, stderr: str, returncode: int, malformed_message: str,
) -> ScanFailure:
    lower = "\n".join((stdout, stderr)).lower()
    if "timeout" in lower or "timed out" in lower:
        return ScanFailure("timeout")
    if any(term in lower for term in TRIVY_DB_FAILURE_TERMS):
        return ScanFailure("vulnerability database failure")
    if any(term in lower for term in TRIVY_NETWORK_FAILURE_TERMS):
        return ScanFailure("vulnerability database or network failure")
    if returncode not in (0, 1):
        return ScanFailure(f"unexpected exit code {returncode}")
    return ScanFailure(malformed_message)


def classify_hadolint(returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
    if returncode == 124:
        raise ScanFailure("timeout")
    if not stdout.strip():
        lower = stderr.lower()
        if "timeout" in lower or "timed out" in lower:
            raise ScanFailure("timeout")
        if "not found" in lower or "no such file" in lower:
            raise ScanFailure("scanner installation or missing target failure")
        if returncode not in (0, 1):
            raise ScanFailure(f"unexpected exit code {returncode}")
        raise ScanFailure("malformed or empty Hadolint JSON output")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ScanFailure("malformed or invalid JSON output") from exc
    if not isinstance(data, list):
        raise ScanFailure("invalid Hadolint JSON structure")
    findings = []
    for item in data:
        if not isinstance(item, dict):
            raise ScanFailure("invalid Hadolint finding entry")
        required = ("code", "column", "file", "level", "line", "message")
        if any(key not in item for key in required):
            raise ScanFailure("invalid Hadolint finding entry")
        findings.append(item)
    if returncode not in (0, 1):
        raise ScanFailure(f"unexpected exit code {returncode}")
    if (returncode == 0) != (not findings):
        raise ScanFailure("Hadolint exit status did not match JSON findings")
    return {"status": "findings" if findings else "clean", "findings": findings}


def classify_trivy_json(data: Any, returncode: int, image_id: str = "") -> dict[str, Any]:
    if returncode == 124:
        raise ScanFailure("timeout")
    if not isinstance(data, dict):
        raise ScanFailure("malformed or invalid Trivy JSON output")
    results = data.get("Results")
    if not isinstance(results, list):
        raise ScanFailure("invalid Trivy JSON structure")
    findings = []
    for result in results:
        if not isinstance(result, dict):
            raise ScanFailure("invalid Trivy result entry")
        vulns = result.get("Vulnerabilities")
        if vulns is None:
            continue
        if not isinstance(vulns, list):
            raise ScanFailure("invalid Trivy vulnerability list")
        for vuln in vulns:
            if not isinstance(vuln, dict):
                raise ScanFailure("invalid Trivy vulnerability entry")
            required = ("PkgName", "InstalledVersion", "VulnerabilityID", "Severity")
            if any(key not in vuln for key in required):
                raise ScanFailure("invalid Trivy vulnerability entry")
            findings.append({
                "class": result.get("Class", "unknown"),
                "type": result.get("Type", "unknown"),
                "package": vuln["PkgName"],
                "installed": vuln["InstalledVersion"],
                "id": vuln["VulnerabilityID"],
                "severity": vuln["Severity"],
                "fixed": vuln.get("FixedVersion") or "",
                "reference": vuln.get("PrimaryURL") or "",
            })
    if returncode not in (0, 1):
        raise ScanFailure(f"unexpected exit code {returncode}")
    severities = Counter(str(item["severity"]) for item in findings)
    ecosystems = Counter(str(item["type"]) for item in findings)
    classes = Counter(str(item["class"]) for item in findings)
    fixed_count = sum(bool(item["fixed"]) for item in findings)
    unique_packages = len({(item["package"], item["installed"], item["type"]) for item in findings})
    unique_advisories = len({item["id"] for item in findings})
    return {
        "status": "findings" if findings else "clean",
        "findings": findings,
        "image_id": image_id,
        "severities": dict(severities),
        "ecosystems": dict(ecosystems),
        "classes": dict(classes),
        "fixed_count": fixed_count,
        "unfixed_count": len(findings) - fixed_count,
        "unique_packages": unique_packages,
        "unique_advisories": unique_advisories,
    }


def run_hadolint(timeout: int) -> dict[str, Any]:
    executable = shutil.which("hadolint")
    if executable is None:
        raise ScanFailure("scanner installation failure")
    missing = [target for target in HADOLINT_TARGETS if not (ROOT / target).is_file()]
    if missing:
        raise ScanFailure("missing scan target: " + ", ".join(missing))
    try:
        result = subprocess.run(
            [executable, "--format=json", *HADOLINT_TARGETS], cwd=ROOT,
            capture_output=True, text=True, check=False, timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise ScanFailure("scanner installation failure") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanFailure("timeout") from exc
    return classify_hadolint(result.returncode, result.stdout, result.stderr)


def build_trivy_version_command(executable: str) -> list[str]:
    return [executable, "--version"]


def verify_trivy_version(executable: str, expected_version: str) -> str:
    try:
        result = subprocess.run(
            build_trivy_version_command(executable), cwd=ROOT, capture_output=True,
            text=True, check=False, timeout=30,
        )
    except FileNotFoundError as exc:
        raise ScanFailure("scanner installation failure") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanFailure("timeout verifying Trivy version") from exc
    if result.returncode != 0:
        raise ScanFailure(f"Trivy version probe exited with code {result.returncode}")
    output = result.stdout.strip()
    if f"Version: {expected_version}" not in output:
        raise ScanFailure("unexpected Trivy version")
    return output


def build_trivy_image_command(
    executable: str, image: str, timeout: int, cache_dir: str, db_repository: str,
) -> list[str]:
    return [
        executable, "image", "--cache-dir", cache_dir, "--db-repository", db_repository,
        "--scanners", "vuln", "--format", "json", "--timeout", f"{timeout}s", image,
    ]


def run_trivy(image: str, timeout: int, cache_dir: str, db_repository: str) -> dict[str, Any]:
    executable = shutil.which("trivy")
    if executable is None:
        raise ScanFailure("scanner installation failure")
    try:
        inspected = subprocess.run(["docker", "image", "inspect", image, "--format", "{{.Id}}"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30)
    except FileNotFoundError as exc:
        raise ScanFailure("missing Docker image or Docker runtime") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanFailure("timeout inspecting Docker image") from exc
    if inspected.returncode != 0 or not inspected.stdout.strip():
        raise ScanFailure("missing Docker image: " + image)
    image_id = inspected.stdout.strip()
    cache = Path(cache_dir).expanduser()
    cache.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["TRIVY_CACHE_DIR"] = str(cache)
    command = build_trivy_image_command(executable, image, timeout, str(cache), db_repository)
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=timeout + 60, env=env)
    except FileNotFoundError as exc:
        raise ScanFailure("scanner installation failure") from exc
    except subprocess.TimeoutExpired as exc:
        raise ScanFailure("timeout") from exc
    if not result.stdout.strip():
        raise classify_trivy_failure(
            result.stdout, result.stderr, result.returncode,
            "malformed or empty Trivy JSON output",
        )
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise classify_trivy_failure(
            result.stdout, result.stderr, result.returncode,
            "malformed or invalid Trivy JSON output",
        ) from exc
    return classify_trivy_json(data, result.returncode, image_id)


def render_hadolint_summary(result: dict[str, Any]) -> str:
    findings = result["findings"]
    severities = Counter(str(item["level"]) for item in findings)
    rules = Counter(str(item["code"]) for item in findings)
    files = Counter(str(item["file"]) for item in findings)
    lines = ["## Dockerfile static security — Hadolint baseline", "", f"- Scanner: `hadolint=={scanner_version('HADOLINT_VERSION', '2.16.1')}`", f"- Result: **{result['status']}**", f"- Findings: {len(findings)}", "", "| Dockerfile | Findings |", "| --- | ---: |"]
    for target in HADOLINT_TARGETS:
        lines.append(f"| `{target}` | {files.get(target, files.get('./' + target, 0))} |")
    lines.extend(["", "| Severity | Count |", "| --- | ---: |"])
    for severity in ("error", "warning", "info", "style", "ignore"):
        lines.append(f"| {severity} | {severities.get(severity, 0)} |")
    lines.extend(["", "| Rule | Findings |", "| --- | ---: |"])
    for rule, count in sorted(rules.items(), key=lambda pair: (-pair[1], pair[0])):
        lines.append(f"| `{rule}` | {count} |")
    lines.extend(["", "- Policy: findings are report-only; historical findings are not blocked.", ""])
    return "\n".join(lines)


def render_trivy_summary(image: str, result: dict[str, Any]) -> str:
    findings = result["findings"]
    lines = [f"## Container vulnerabilities — `{image}`", "", f"- Scanner: `trivy=={scanner_version('TRIVY_VERSION', '0.77.0')}`", f"- Image ID: `{result['image_id']}`", f"- Result: **{result['status']}**", f"- Vulnerability findings: {len(findings)}", f"- Unique advisories: {result['unique_advisories']}", f"- Unique affected package tuples: {result['unique_packages']}", f"- Findings with fixed versions: {result['fixed_count']}", f"- Findings without fixed versions: {result['unfixed_count']}", "", "| Severity | Count |", "| --- | ---: |"]
    for severity in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"):
        lines.append(f"| {severity} | {result['severities'].get(severity, 0)} |")
    lines.extend(["", "| Ecosystem | Findings |", "| --- | ---: |"])
    for ecosystem, count in sorted(result["ecosystems"].items(), key=lambda pair: (-pair[1], pair[0])):
        lines.append(f"| `{ecosystem}` | {count} |")
    lines.extend(["", "- Policy: findings are report-only; infrastructure/database failures block this job.", ""])
    return "\n".join(lines)


def publish(report: str) -> None:
    print(report, end="")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as handle:
            handle.write(report)


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="kind", required=True)
    version = sub.add_parser("verify-trivy")
    version.add_argument("--executable", required=True)
    version.add_argument("--expected-version", required=True)
    hadolint = sub.add_parser("hadolint")
    hadolint.add_argument("--timeout", type=int, default=300)
    trivy = sub.add_parser("trivy")
    trivy.add_argument("--image", required=True)
    trivy.add_argument("--timeout", type=int, default=900)
    trivy.add_argument("--cache-dir", default=str(Path.home() / ".cache" / "trivy"))
    trivy.add_argument("--db-repository", default="ghcr.io/aquasecurity/trivy-db:2")
    trivy.add_argument("--json-fixture")
    args = parser.parse_args()
    try:
        if args.kind == "verify-trivy":
            print(verify_trivy_version(args.executable, args.expected_version))
            return 0
        if args.kind == "hadolint":
            result = run_hadolint(args.timeout)
            report = render_hadolint_summary(result)
        else:
            if args.json_fixture:
                with open(args.json_fixture, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                result = classify_trivy_json(data, 0)
            else:
                result = run_trivy(args.image, args.timeout, args.cache_dir, args.db_repository)
            report = render_trivy_summary(args.image, result)
    except (ScanFailure, json.JSONDecodeError) as exc:
        label = "Hadolint" if args.kind == "hadolint" else "Trivy"
        print(f"{label} scan incomplete: {exc}", file=sys.stderr)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with Path(summary_path).open("a", encoding="utf-8") as handle:
                handle.write(f"## {label} container security\n\n- Result: **incomplete — {exc}**\n\n")
        return 2
    publish(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
