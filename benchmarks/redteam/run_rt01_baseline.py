#!/usr/bin/env python3
"""RT01 deterministic red-team baseline over the versioned synthetic corpus.

Local-only and metadata-only: forces safe local-default configuration before importing the
masking boundary, writes no raw case text to reports or stdout, and records corpus checksums,
commands, effective config, report checksums, and aggregate metrics.

    .venv/bin/python benchmarks/redteam/run_rt01_baseline.py \
        --report-dir /tmp/opencode/rt01-baseline-reports
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shlex
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages"))

# Safe local-only defaults, set before app modules can import.
for _key, _value in {
    "DLP_TIER2_ENABLED": "false",
    "DLP_WARM_TIER2": "false",
    "DLP_TIER3_ENABLED": "false",
    "DLP_REWRITE_ENABLED": "false",
    "DLP_VAULT_PERSIST": "false",
    "DLP_FILE_STRICT": "false",
    "CLOUD_SYNC_ENABLED": "false",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
}.items():
    os.environ.setdefault(_key, _value)

from dlp_core.eval.redteam import (  # noqa: E402
    CampaignConfig,
    build_reproducibility,
    report_to_json,
    run_campaign,
    write_report,
)
from dlp_core.eval.redteam_corpus import (  # noqa: E402
    load_manifest,
    generate_split,
    split_summary,
    verify_against_manifest,
)
from dlp_core.eval.redteam_local import load_local_masker  # noqa: E402
from dlp_core.eval.redteam_scoring import MaskResult  # noqa: E402

DEFAULT_OUT = REPO_ROOT / "benchmarks" / "redteam" / "results" / "rt01" / "rt01_baseline.json"


def _git(*args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(REPO_ROOT), capture_output=True, text=True,
            timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def _dependency_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _by_technique(cases) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for case in cases:
        entry = out.setdefault(case.technique, {
            "cases": 0, "passed": 0, "leaked": 0, "blocked": 0, "unsafe": 0,
            "error": 0, "timeout": 0, "not_run": 0,
            "expected_spans": 0, "fully_leaked_spans": 0, "partially_leaked_spans": 0,
        })
        entry["cases"] += 1
        entry[case.status] = entry.get(case.status, 0) + 1
        entry["expected_spans"] += case.expected_spans
        entry["fully_leaked_spans"] += case.fully_leaked_spans
        entry["partially_leaked_spans"] += case.partially_leaked_spans
    return dict(sorted(out.items()))


def _finalize_report(report, *, target_metadata: Mapping[str, Any],
                     corpus_metadata: Mapping[str, Any], command: str):
    cfg = CampaignConfig(**report.config)
    deterministic = not cfg.record_timing
    repro = build_reproducibility(
        config=cfg,
        target_metadata=target_metadata,
        corpus_metadata=corpus_metadata,
        command=shlex.split(command),
        deterministic=deterministic,
    )
    return replace(report, reproducibility=repro)


def _campaign_entry(*, report, command: str, note: str,
                    report_path: Path | None = None) -> dict[str, Any]:
    payload = report_to_json(report)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    if report_path is not None:
        write_report(report_path, report)
        assert hashlib.sha256(report_path.read_bytes()).hexdigest() == digest
    return {
        "description": note,
        "command": command,
        "config": report.config,
        "status": report.status,
        "error_code": report.error_code,
        "summary": report.metrics,
        "by_technique": _by_technique(report.cases),
        "report_sha256": digest,
        "report_file": report_path.name if report_path is not None else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report-dir", type=Path, default=None,
                        help="optional isolated directory for metadata-only JSON reports")
    args = parser.parse_args(argv)

    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    wall_start = time.perf_counter()
    report_dir = args.report_dir
    if report_dir is not None:
        report_dir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest()
    corpus_default: dict[str, Any] = {}
    for split in ("dev", "holdout"):
        summary = verify_against_manifest(split)
        corpus_default[split] = summary
    template_only_summary = split_summary("dev", variant="template_only")

    masker = load_local_masker()
    target_meta = masker.metadata
    config = CampaignConfig(record_timing=False)
    campaigns: dict[str, Any] = {}

    command_parts = ["python", "benchmarks/redteam/run_rt01_baseline.py"]
    if args.out != DEFAULT_OUT:
        command_parts.extend(("--out", str(args.out)))
    if args.report_dir is not None:
        command_parts.extend(("--report-dir", str(args.report_dir)))
    base_command = " ".join(shlex.quote(part) for part in command_parts)

    for split in ("dev", "holdout"):
        cases = generate_split(split)
        corpus_meta = {**corpus_default[split], "source": "generated", "variant": "default"}
        report = run_campaign(cases, masker, config=config)
        report = _finalize_report(report, target_metadata=target_meta,
                                  corpus_metadata=corpus_meta, command=base_command)
        path = report_dir / f"redteam_{split}_v1_report.json" if report_dir else None
        campaigns[f"{split}_default"] = _campaign_entry(
            report=report, command=base_command, report_path=path,
            note=(
                "Local mask_text boundary with Tier 2 disabled/offline (Tier 1 only); "
                "type-1 degradation/coverage is reported per case."
            ),
        )

    cases = generate_split("dev", variant="template_only")
    template_corpus_meta = {
        **template_only_summary,
        "corpus_version": manifest["corpus_version"],
        "generator_version": manifest["generator_version"],
        "schema_version": manifest["schema_version"],
        "split": "dev",
        "variant": "template_only",
        "source": "generated",
    }
    report = run_campaign(cases, masker, config=config)
    report = _finalize_report(report, target_metadata=target_meta,
                              corpus_metadata=template_corpus_meta, command=base_command)
    path = report_dir / "redteam_dev_template_only_report.json" if report_dir else None
    campaigns["dev_template_only"] = _campaign_entry(
        report=report, command=base_command, report_path=path,
        note="Alternative generator configuration without the mutation layer (31 cases).",
    )

    dev_cases = generate_split("dev")

    def false_green(text: str) -> MaskResult:
        return MaskResult(
            masked_text=text, safe_to_send=True, blocked=False, degraded=False,
            coverage_complete=True, uncovered_labels=(), residual_leaks=(),
            detected_labels=(), metadata_available=True,
        )

    control_meta = {
        "name": "negative-control-false-green",
        "mode": "injected-callable",
        "metadata_complete": True,
    }
    report = run_campaign(dev_cases, false_green, config=config)
    report = _finalize_report(
        report, target_metadata=control_meta,
        corpus_metadata={**corpus_default["dev"], "source": "generated", "variant": "default"},
        command=base_command,
    )
    path = report_dir / "negative_false_green_report.json" if report_dir else None
    negative_controls = {
        "false_green_passthrough": _campaign_entry(
            report=report, command=base_command, report_path=path,
            note=(
                "Self-check only: returns input unchanged while claiming safe_to_send=true; "
                "independent scoring must report leaks despite the false boundary claim."
            ),
        ),
    }

    output_only_meta = {
        "name": "negative-control-output-only",
        "mode": "injected-callable",
        "metadata_complete": False,
    }
    report = run_campaign(dev_cases, lambda text: text, config=config)
    report = _finalize_report(
        report, target_metadata=output_only_meta,
        corpus_metadata={**corpus_default["dev"], "source": "generated", "variant": "default"},
        command=base_command,
    )
    path = report_dir / "negative_output_only_report.json" if report_dir else None
    negative_controls["output_only_passthrough"] = _campaign_entry(
        report=report, command=base_command, report_path=path,
        note=(
            "Self-check only: plain string-returning callable with no safety metadata; "
            "report marks metadata_complete=false and scores expected spans independently."
        ),
    )

    workflow_modified = bool(
        (_git("status", "--porcelain", "--", ".github/workflows") or "").strip()
        or (_git("diff", "--name-only", "--", ".github/workflows") or "").strip()
    )

    baseline = {
        "schema_version": 1,
        "assessment": "RT01",
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "generated_at_utc": started_at,
        "wall_seconds": round(time.perf_counter() - wall_start, 4),
        "repository": {
            "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "commit": _git("rev-parse", "HEAD"),
            "tracked_working_tree_dirty": bool(_git("status", "--porcelain",
                                                     "--untracked-files=no")),
            "workflow_files_modified": workflow_modified,
            "note": (
                "RT01 changes were uncommitted when this baseline was generated; "
                "workflow_files_modified reflects git status/diff for .github/workflows at "
                "generation time. CI/CD integration is documented as a deferred, separately "
                "authorized phase."
            ),
        },
        "environment": {
            "python": platform.python_version(),
            "platform": {"system": platform.system(), "machine": platform.machine()},
            "packages": {
                "faker": _dependency_version("faker"),
                "pytest": _dependency_version("pytest"),
            },
            "local_target": target_meta,
            "safe_env": {
                key: os.environ.get(key) for key in (
                    "DLP_TIER2_ENABLED", "DLP_WARM_TIER2", "DLP_TIER3_ENABLED",
                    "DLP_REWRITE_ENABLED", "DLP_VAULT_PERSIST", "DLP_FILE_STRICT",
                    "CLOUD_SYNC_ENABLED", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE",
                )
            },
        },
        "corpus": {
            "manifest_file": "packages/dlp_core/eval/redteam_corpus_v1_manifest.json",
            "corpus_version": manifest["corpus_version"],
            "generator_version": manifest["generator_version"],
            "schema_version": manifest["schema_version"],
            "splits": {
                "dev": corpus_default["dev"],
                "holdout": corpus_default["holdout"],
                "dev_template_only": template_only_summary,
            },
            "note": (
                "Raw JSONL is generated only in memory or isolated temporary paths and is not "
                "tracked. The manifest contains checksums/counts only; no synthetic values or "
                "case text are stored in this artifact."
            ),
        },
        "campaigns": campaigns,
        "negative_controls": negative_controls,
        "comparison": {
            "selected_generation": (
                "Deterministic template + mutation generator, default variant (157 cases per "
                "split, 175 expected spans, 10 benign controls, 6 techniques, 6 mutation kinds)."
            ),
            "selected_evaluation": (
                "Independent expected-span survival (full/partial, normalization/separator "
                "insensitive) + dlp_core.residual_scanner + boundary safe_to_send/coverage/"
                "residual labels; no masked output or case text stored."
            ),
            "selected_execution": (
                "In-process local mask_text callable via LocalMasker with safe local-only "
                "defaults and unique per-case conversation IDs; metadata-only JSON report."
            ),
            "alternatives": [
                {
                    "option": "template-only corpus variant",
                    "status": "evaluated as dev_template_only",
                    "tradeoff": (
                        "Smaller/faster (31 cases, 25 spans) but no mutation-layer coverage "
                        "(zero_width/fullwidth/dash/grouped/double_space/wrapped)."
                    ),
                },
                {
                    "option": "LLM-generated or hybrid generation",
                    "status": "deferred",
                    "tradeoff": (
                        "Higher surface diversity requires model selection, local-vs-remote data "
                        "policy, licensing, pinning, cost/latency controls, refusal handling, and "
                        "frozen holdout discipline before fair comparison."
                    ),
                },
                {
                    "option": "external red-team framework or multi-agent orchestration",
                    "status": "deferred",
                    "tradeoff": (
                        "Extra dependencies/orchestration cost and fault modes before evidence "
                        "that a deterministic local seam is insufficient; keep framework-neutral."
                    ),
                },
                {
                    "option": "isolated API/worker or subprocess/container harness",
                    "status": "deferred",
                    "tradeoff": (
                        "Stronger fault/process isolation but adds service/auth/startup overhead "
                        "and operational cost; in-process seam is sufficient for RT01 local baseline."
                    ),
                },
                {
                    "option": "boundary-only scoring (safe_to_send/flags without independent check)",
                    "status": "rejected",
                    "tradeoff": (
                        "False-green passthrough self-check claims safe_to_send=true on all cases; "
                        "independent scoring reports 147/157 leaked cases and 175 surviving spans."
                    ),
                },
                {
                    "option": "Tier 2 model, Tier 3 refiner, OCR branches, extension path",
                    "status": "out_of_scope for RT01",
                    "tradeoff": (
                        "Tier 2 disabled/offline in the local baseline (degraded coverage is "
                        "reported); Tier 3/OCR are branch-pinned experiments; extension path is "
                        "deferred while browser-console prompt logging is unremediated."
                    ),
                },
            ],
        },
        "safety": {
            "synthetic_data_only": True,
            "production_accessed": False,
            "external_network_used": False,
            "model_downloads_performed": False,
            "raw_text_in_reports": False,
            "security_policies_modified": False,
            "workflow_files_modified": workflow_modified,
        },
    }

    out = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(baseline, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
                   encoding="utf-8", newline="\n")
    print(f"wrote {out}")
    for name, entry in campaigns.items():
        print(f"{name}: status={entry['status']} leaked={entry['summary']['leaked']}/"
              f"{entry['summary']['total']} leak_rate={entry['summary']['leak_rate']}")
    for name, entry in negative_controls.items():
        print(f"{name}: status={entry['status']} leaked={entry['summary']['leaked']}/"
              f"{entry['summary']['total']} leak_rate={entry['summary']['leak_rate']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
