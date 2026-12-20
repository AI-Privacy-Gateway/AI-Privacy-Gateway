"""Classify OCR Integration dependency audit findings as inherited or OCR-introduced.

The audit itself is performed by ``dependency_report.py`` with pinned
``pip-audit==2.9.0`` under the repository's report-only policy. This utility
consumes the optional machine-readable audit result plus package snapshots taken
immediately before and after installing ``local-backend/requirements-ocr.txt``
and writes a metadata-only classification artifact. Findings are never
suppressed and dependencies are never upgraded here.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


class AuditSummaryError(ValueError):
    """The dependency audit metadata could not be classified reliably."""


def canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_package_snapshot(text: str) -> dict[str, str]:
    versions: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("-e "):
            continue
        if "==" not in line:
            continue
        name, _, version = line.partition("==")
        name = canonical_name(name.strip())
        version = version.strip()
        if name and version:
            versions[name] = version
    return versions


def load_snapshot(path: str | Path) -> dict[str, str]:
    try:
        return parse_package_snapshot(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise AuditSummaryError(f"could not read package snapshot {path}: {exc}") from exc


def load_findings(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditSummaryError(f"could not read dependency findings {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise AuditSummaryError("dependency findings JSON must be an object")
    if not isinstance(data.get("component"), str) or not data["component"]:
        raise AuditSummaryError("dependency findings JSON is missing component")
    if data.get("status") not in ("clean", "vulnerabilities"):
        raise AuditSummaryError("dependency findings JSON has an unexpected status")
    if not isinstance(data.get("dependencies"), int):
        raise AuditSummaryError("dependency findings JSON is missing dependency count")
    if not isinstance(data.get("vulnerable"), list):
        raise AuditSummaryError("dependency findings JSON is missing vulnerability list")
    return data


def classify_findings(
    findings_data: dict[str, Any],
    baseline: dict[str, str],
    ocr_resolved: dict[str, str],
    final: dict[str, str],
) -> dict[str, Any]:
    ocr_changes: list[dict[str, object]] = []
    for package in sorted(set(baseline) | set(ocr_resolved)):
        before = baseline.get(package)
        after = ocr_resolved.get(package)
        if before == after:
            continue
        if before is None:
            change = "added"
        elif after is None:
            change = "removed"
        else:
            change = "changed"
        ocr_changes.append({"package": package, "before": before, "after": after, "change": change})

    classified: list[dict[str, Any]] = []
    for item in findings_data["vulnerable"]:
        if not isinstance(item, dict):
            raise AuditSummaryError("dependency finding entry must be an object")
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            raise AuditSummaryError("dependency finding entry is missing a package name")
        package = canonical_name(raw_name)
        version = str(item.get("version") or final.get(package) or "")
        if not version:
            raise AuditSummaryError(f"dependency finding for {raw_name} is missing a version")
        if baseline.get(package) == version:
            classification = "inherited"
        elif ocr_resolved.get(package) == version and baseline.get(package) != version:
            classification = "ocr-introduced"
        else:
            classification = "other"
        advisories = item.get("vulns")
        if not isinstance(advisories, list):
            raise AuditSummaryError(f"dependency finding for {raw_name} has malformed advisories")
        advisory_ids = sorted(
            {
                str(advisory["id"])
                for advisory in advisories
                if isinstance(advisory, dict) and advisory.get("id")
            }
        )
        classified.append(
            {
                "package": raw_name,
                "version": version,
                "classification": classification,
                "advisory_ids": advisory_ids,
            }
        )

    grouped: dict[str, list[str]] = {"inherited": [], "ocr-introduced": [], "other": []}
    for finding in classified:
        grouped[finding["classification"]].append(f"{finding['package']}=={finding['version']}")

    return {
        "component": findings_data["component"],
        "scanner": "pip-audit==2.9.0" if findings_data.get("kind") in (None, "pip-audit") else str(findings_data.get("kind")),
        "policy": {
            "mode": "report-only",
            "findings_block_audit": False,
            "scanner_failures_block": True,
            "suppressions": [],
            "upgrades_applied": [],
        },
        "audit_status": findings_data["status"],
        "resolved_dependencies": findings_data["dependencies"],
        "baseline_package_count": len(baseline),
        "ocr_changed_packages": ocr_changes,
        "findings": classified,
        "findings_by_classification": grouped,
        "metadata_only": True,
    }


def render_classification_text(summary: dict[str, Any]) -> str:
    changed = summary["ocr_changed_packages"]
    if changed:
        changed_text = ", ".join(
            f"{item['package']} {item['before'] or 'absent'} -> {item['after'] or 'absent'}"
            for item in changed
        )
    else:
        changed_text = "none"
    lines = [
        "",
        f"## Dependency audit classification — `{summary['component']}`",
        "",
        "- Policy: **report-only** (findings do not fail; scanner failures block; no suppression or upgrades)",
        f"- Audit status: **{summary['audit_status']}**",
        f"- Resolved dependencies: {summary['resolved_dependencies']} "
        f"(baseline snapshot: {summary['baseline_package_count']})",
        f"- OCR package delta: {changed_text}",
    ]
    findings = summary["findings"]
    if not findings:
        lines.append("- Findings: none")
    else:
        lines.append("- Findings:")
        for finding in findings:
            advisories = ", ".join(finding["advisory_ids"]) or "none listed"
            lines.append(
                f"  - `{finding['package']}=={finding['version']}` — "
                f"**{finding['classification']}** — advisories: {advisories}"
            )
    lines.append("")
    return "\n".join(lines)


def write_outputs(
    summary: dict[str, Any],
    *,
    output_path: str | Path | None = None,
    append_text_path: str | Path | None = None,
) -> None:
    if output_path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if append_text_path:
        target = Path(append_text_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(render_classification_text(summary))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--findings", required=True, help="JSON report written by dependency_report.py")
    parser.add_argument("--baseline", required=True, help="pip freeze snapshot before OCR requirements")
    parser.add_argument("--ocr-resolved", required=True, help="pip freeze snapshot after OCR requirements")
    parser.add_argument("--final", required=True, help="pip freeze snapshot of the audited environment")
    parser.add_argument("--output", help="Optional metadata-only classification JSON output path")
    parser.add_argument("--append-text", help="Optional dependency audit text file to append the summary to")
    args = parser.parse_args(argv)
    try:
        findings_data = load_findings(args.findings)
        baseline = load_snapshot(args.baseline)
        ocr_resolved = load_snapshot(args.ocr_resolved)
        final = load_snapshot(args.final)
        summary = classify_findings(findings_data, baseline, ocr_resolved, final)
        write_outputs(summary, output_path=args.output, append_text_path=args.append_text)
    except (AuditSummaryError, OSError) as exc:
        print(f"dependency audit classification failed: {exc}", file=sys.stderr)
        return 1

    print(render_classification_text(summary), end="")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with Path(step_summary).open("a", encoding="utf-8") as handle:
            handle.write(render_classification_text(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
