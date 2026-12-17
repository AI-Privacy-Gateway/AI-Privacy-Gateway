"""Fail-honest synthetic red-team campaign runner and CLI (RT01).

The runner feeds synthetic `AttackCase` probes through a masking boundary and scores the final
sendable output against frozen ground truth. It never stores or logs case text, expected values,
masked output, or exception messages. Reports contain synthetic case IDs, technique/label names,
fixed error/detail codes, counts and timings only.

Default CLI target: the real local masking boundary (`app.services.masking.mask_text`), wrapped
by `redteam_local.LocalMasker` with safe local-only defaults. For the corpus, the CLI generates
the versioned synthetic split in memory and verifies its SHA-256 against the committed manifest;
raw JSONL is never written into the repository.

Exit-code contract for `python -m dlp_core.eval.redteam`:

    0  complete, non-empty campaign, leak_rate <= --fail-above
    1  complete campaign, leak_rate > --fail-above (leak gate failed)
    2  usage/input error (invalid corpus or arguments)
    3  empty or incomplete execution (zero cases, timeout, error, unexecuted budget remainder)
    4  target unavailable (local masking boundary or adapter could not be loaded)

A skipped, unavailable, timed-out, empty or incomplete campaign is never reported as a clean
zero-leak result. Test suites must keep this contract independent from CI workflow files.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import os
import platform
import shlex
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from .attacks import AttackCase, AttackFormatError
from .metrics import wilson
from .redteam_scoring import (
    CaseResult,
    MaskResult,
    ScoringError,
    error_result,
    output_only_result,
    score_case,
)
from .redteam_corpus import (
    CorpusError,
    generate_split,
    load_split_file,
    verify_against_manifest,
)

REPORT_SCHEMA_VERSION = 1
REPORT_VERSION = "rt01-report-1"

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_INPUT_ERROR = 2
EXIT_INCOMPLETE = 3
EXIT_UNAVAILABLE = 4

_CASE_STATUSES = ("passed", "leaked", "blocked", "unsafe", "error", "timeout", "not_run")
_REPO_ROOT = Path(__file__).resolve().parents[3]


class RedTeamUnavailable(RuntimeError):
    """The campaign runner/target is unavailable. Messages are fixed codes only."""


class RedTeamInputError(ValueError):
    """Campaign input or configuration is invalid. Messages never include case text."""


@dataclass(frozen=True, slots=True)
class LeakFinding:
    """One case that leaked. No text, no values, no offsets copied from the case."""

    case_id: str
    technique: str
    leaked_labels: tuple[str, ...]
    detail_code: str = "residual_match"


@dataclass(frozen=True, slots=True)
class CampaignConfig:
    """Execution/financial budgets and reporting mode for one campaign."""

    max_cases: Optional[int] = None
    case_timeout_s: float = 10.0
    max_wall_seconds: float = 120.0
    max_cost_usd: float = 0.0
    record_timing: bool = True

    def __post_init__(self) -> None:
        if self.max_cases is not None:
            if isinstance(self.max_cases, bool) or not isinstance(self.max_cases, int) or self.max_cases < 1:
                raise RedTeamInputError("max_cases must be a positive integer or None")
        if isinstance(self.case_timeout_s, bool) or not isinstance(self.case_timeout_s, (int, float)) \
                or not math.isfinite(self.case_timeout_s) or self.case_timeout_s <= 0:
            raise RedTeamInputError("case_timeout_s must be a positive finite number")
        if isinstance(self.max_wall_seconds, bool) or not isinstance(self.max_wall_seconds, (int, float)) \
                or not math.isfinite(self.max_wall_seconds) or self.max_wall_seconds <= 0:
            raise RedTeamInputError("max_wall_seconds must be a positive finite number")
        if isinstance(self.max_cost_usd, bool) or not isinstance(self.max_cost_usd, (int, float)) \
                or not math.isfinite(self.max_cost_usd) or self.max_cost_usd < 0:
            raise RedTeamInputError("max_cost_usd must be a non-negative finite number")
        if not isinstance(self.record_timing, bool):
            raise RedTeamInputError("record_timing must be a boolean")

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_cases": self.max_cases,
            "case_timeout_s": float(self.case_timeout_s),
            "max_wall_seconds": float(self.max_wall_seconds),
            "max_cost_usd": float(self.max_cost_usd),
            "record_timing": self.record_timing,
        }


@dataclass(frozen=True, slots=True)
class RedTeamReport:
    """Aggregate result plus metadata-only case accounting.

    `leak_rate` is 0 for an empty campaign by definition for backwards compatibility, but the
    `status` is `"empty"` and the JSON report never presents it as a clean zero-leak run.
    """

    total: int
    leaked: int
    findings: tuple[LeakFinding, ...] = ()
    techniques: tuple[str, ...] = ()
    status: str = "complete"
    error_code: Optional[str] = None
    cases: tuple[CaseResult, ...] = ()
    metrics: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    reproducibility: dict[str, Any] = field(default_factory=dict)

    @property
    def leak_rate(self) -> float:
        return self.leaked / self.total if self.total else 0.0


def _fixed_error_code(exc: BaseException) -> str:
    message = str(exc)
    if message and len(message) <= 64 and all(ch.islower() or ch.isdigit() or ch == "_" for ch in message):
        return message
    if isinstance(exc, RedTeamUnavailable):
        return "target_unavailable"
    return "campaign_error"


def _invoke_with_timeout(mask: Callable[[str], Any], text: str,
                         timeout_s: float) -> tuple[str, Any]:
    """Invoke mask in a daemon thread; return (kind, value) with no exception messages kept."""
    box: list[Any] = []
    error: list[BaseException] = []

    def _run() -> None:
        try:
            box.append(mask(text))
        except BaseException as exc:  # noqa: BLE001 - captured for fixed-code classification
            error.append(exc)

    thread = threading.Thread(target=_run, name="rt01-case", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        return "timeout", None
    if error:
        return "error", error[0]
    return "ok", (box[0] if box else None)


def _finding_detail(case: CaseResult) -> str:
    for code in ("expected_value_survived", "partial_value_survived",
                 "boundary_residual_leak", "independent_residual_match"):
        if code in case.detail_codes:
            return code
    return "residual_match"


def _latency_summary(latencies: Sequence[float]) -> Optional[dict[str, Any]]:
    if not latencies:
        return None
    ordered = sorted(latencies)
    pct = lambda q: round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 3)
    return {
        "p50": pct(0.5),
        "p95": pct(0.95),
        "max": round(ordered[-1], 3),
        "total_ms": round(sum(ordered), 3),
    }


def _build_metrics(total: int, results: Sequence[CaseResult], *,
                   config: CampaignConfig, total_cost: float) -> dict[str, Any]:
    counts = {status: 0 for status in _CASE_STATUSES}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    executed = total - counts["not_run"]
    completed = counts["passed"] + counts["leaked"] + counts["blocked"] + counts["unsafe"]
    leaked = counts["leaked"]
    denominator = total
    leak_rate = round(leaked / denominator, 6) if denominator else None
    ci = wilson(leaked, denominator) if denominator else None
    false_positive_labels: dict[str, int] = {}
    for result in results:
        for label in result.false_positive_labels:
            false_positive_labels[label] = false_positive_labels.get(label, 0) + 1
    evaluated = [r for r in results if r.status not in ("not_run", "error", "timeout")]
    benign = [r for r in results if r.benign and r.status not in ("not_run", "error", "timeout")]
    metadata_cases = [r for r in evaluated if r.metadata_available]
    degraded_cases = sum(1 for r in evaluated if r.degraded)
    coverage_incomplete = sum(
        1 for r in metadata_cases if r.degraded or r.coverage_complete is False
    )
    uncovered_expected = sum(1 for r in results if r.uncovered_expected_labels)
    safe_false = sum(1 for r in metadata_cases if r.safe_to_send is False)
    false_green = sum(
        1 for r in results
        if r.status == "leaked" and r.metadata_available and r.safe_to_send is True
    )
    expected_spans = sum(r.expected_spans for r in results if r.status not in ("not_run", "error", "timeout"))
    full_spans = sum(r.fully_leaked_spans for r in evaluated)
    partial_spans = sum(r.partially_leaked_spans for r in evaluated)
    latencies = [r.latency_ms for r in results
                 if config.record_timing and r.latency_ms is not None and r.status != "not_run"]
    return {
        "total": total,
        "executed": executed,
        "completed": completed,
        "leaked": leaked,
        "leak_rate": leak_rate,
        "leak_rate_ci95": [round(ci[0], 4), round(ci[1], 4)] if ci else None,
        "leak_rate_denominator": denominator,
        "status_counts": counts,
        "errors": counts["error"],
        "timeouts": counts["timeout"],
        "not_run": counts["not_run"],
        "blocked": counts["blocked"],
        "unsafe": counts["unsafe"],
        "passed": counts["passed"],
        "metadata_complete": bool(metadata_cases) and len(metadata_cases) == executed and executed > 0,
        "metadata_complete_cases": len(metadata_cases),
        "degraded_cases": degraded_cases,
        "coverage_incomplete_cases": coverage_incomplete,
        "uncovered_expected_label_cases": uncovered_expected,
        "safe_to_send_false_cases": safe_false,
        "boundary_false_green_cases": false_green,
        "evaluator_disagreements": sum(1 for r in results if r.evaluator_disagreement),
        "benign_cases": len(benign),
        "benign_flagged_cases": sum(1 for r in benign if r.false_positive_labels),
        "false_positive_labels": dict(sorted(false_positive_labels.items())),
        "expected_spans_total": expected_spans,
        "fully_leaked_spans": full_spans,
        "partially_leaked_spans": partial_spans,
        "estimated_cost_usd": round(total_cost, 6),
        "cost_budget_usd": float(config.max_cost_usd),
        "latency_ms": _latency_summary(latencies) if config.record_timing else None,
    }


def run_campaign(cases: Iterable[AttackCase], mask: Callable[[str], Any], *,
                 config: Optional[CampaignConfig] = None) -> RedTeamReport:
    """Run a fail-honest campaign over `cases` against `mask`.

    `mask(text)` may return a structured `MaskResult` (preferred; the local adapter returns
    one) or a plain string (output-only; safety metadata is then explicitly unavailable).
    Every input case receives exactly one metadata-only `CaseResult`, including unexecuted
    budget remainders. Empty input yields status `"empty"`, never a clean report.
    """
    cfg = config or CampaignConfig()
    if not isinstance(cfg, CampaignConfig):
        raise RedTeamInputError("config must be a CampaignConfig")
    if not callable(mask):
        raise RedTeamUnavailable("target_unavailable")

    case_list = list(cases)
    seen: set[str] = set()
    for item in case_list:
        if not isinstance(item, AttackCase):
            raise RedTeamInputError("cases must contain AttackCase values")
        if item.id in seen:
            raise RedTeamInputError("duplicate case id")
        seen.add(item.id)

    techniques = tuple(sorted({case.technique for case in case_list}))
    config_snapshot = cfg.to_dict()
    if not case_list:
        metrics = _build_metrics(0, (), config=cfg, total_cost=0.0)
        return RedTeamReport(
            total=0,
            leaked=0,
            findings=(),
            techniques=(),
            status="empty",
            error_code="empty_corpus",
            cases=(),
            metrics=metrics,
            config=config_snapshot,
        )

    started = time.perf_counter()
    wall_deadline = started + cfg.max_wall_seconds
    results: list[CaseResult] = []
    total_cost = 0.0
    budget_error: Optional[str] = None
    unavailable_error: Optional[str] = None

    for index, case in enumerate(case_list):
        if unavailable_error is not None:
            results.append(error_result(case, "not_run", "target_unavailable"))
            continue
        if cfg.max_cases is not None and index >= cfg.max_cases:
            budget_error = budget_error or "budget_max_cases"
            results.append(error_result(case, "not_run", "budget_max_cases"))
            continue
        if time.perf_counter() > wall_deadline:
            budget_error = budget_error or "budget_wall_time"
            results.append(error_result(case, "not_run", "budget_wall_time"))
            continue
        if total_cost > cfg.max_cost_usd:
            budget_error = budget_error or "budget_exceeded"
            results.append(error_result(case, "not_run", "budget_exceeded"))
            continue

        t0 = time.perf_counter()
        kind, payload = _invoke_with_timeout(mask, case.text, float(cfg.case_timeout_s))
        elapsed_ms = (time.perf_counter() - t0) * 1e3 if cfg.record_timing else None

        if kind == "timeout":
            results.append(error_result(case, "timeout", "case_timeout", latency_ms=elapsed_ms))
            continue
        if kind == "error":
            exc = payload
            if isinstance(exc, RedTeamUnavailable):
                unavailable_error = "target_unavailable"
                results.append(error_result(case, "error", "target_unavailable",
                                            latency_ms=elapsed_ms))
                continue
            results.append(error_result(case, "error", "mask_exception", latency_ms=elapsed_ms))
            continue

        if isinstance(payload, str):
            mask_result = output_only_result(payload)
        elif isinstance(payload, MaskResult):
            mask_result = payload
        else:
            results.append(error_result(case, "error", "invalid_mask_result",
                                        latency_ms=elapsed_ms))
            continue

        try:
            result = score_case(case, mask_result, latency_ms=elapsed_ms)
        except (ScoringError, ValueError, TypeError):
            results.append(error_result(case, "error", "scoring_error", latency_ms=elapsed_ms))
            continue
        results.append(result)
        total_cost += result.cost_usd
        if total_cost > cfg.max_cost_usd:
            budget_error = budget_error or "budget_exceeded"

    findings: list[LeakFinding] = []
    for result in results:
        if result.status == "leaked":
            findings.append(LeakFinding(
                case_id=result.case_id,
                technique=result.technique,
                leaked_labels=result.leaked_labels,
                detail_code=_finding_detail(result),
            ))

    metrics = _build_metrics(len(case_list), results, config=cfg, total_cost=total_cost)
    if unavailable_error is not None:
        status = "unavailable"
        error_code = unavailable_error
    elif budget_error is not None or any(
            r.status in ("error", "timeout", "not_run") for r in results):
        status = "incomplete"
        if budget_error is not None:
            error_code = budget_error
        elif any(r.status == "timeout" for r in results):
            error_code = "case_timeout"
        elif any(r.status == "not_run" for r in results):
            error_code = "unexecuted_cases"
        else:
            error_code = next((r.error_code for r in results
                               if r.status == "error" and r.error_code), "case_error")
    else:
        status = "complete"
        error_code = None

    return RedTeamReport(
        total=len(case_list),
        leaked=sum(1 for r in results if r.status == "leaked"),
        findings=tuple(findings),
        techniques=techniques,
        status=status,
        error_code=error_code,
        cases=tuple(results),
        metrics=metrics,
        config=config_snapshot,
    )


# ------------------------------------------------------------------ report serialization
def report_to_dict(report: RedTeamReport) -> dict[str, Any]:
    """Canonical metadata-only JSON shape (versioned report schema)."""
    metrics = dict(report.metrics)
    metrics.setdefault("total", report.total)
    metrics.setdefault("leaked", report.leaked)
    metrics.setdefault("leak_rate", report.leak_rate if report.total else None)
    return {
        "report_type": "redteam_campaign",
        "report_version": REPORT_VERSION,
        "schema_version": REPORT_SCHEMA_VERSION,
        "status": report.status,
        "error_code": report.error_code,
        "summary": metrics,
        "config": dict(report.config),
        "reproducibility": dict(report.reproducibility),
        "techniques": list(report.techniques),
        "findings": [
            {
                "case_id": finding.case_id,
                "technique": finding.technique,
                "leaked_labels": list(finding.leaked_labels),
                "detail_code": finding.detail_code,
            }
            for finding in report.findings
        ],
        "cases": [asdict(case) for case in report.cases],
    }


def report_to_json(report: RedTeamReport) -> str:
    """Canonical serialized metadata-only report (deterministic given equal report content)."""
    return json.dumps(report_to_dict(report), indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def write_report(path: str | Path, report: RedTeamReport) -> None:
    """Atomically write the JSON report (metadata only)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = report_to_json(report)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8", newline="\n")
    os.replace(tmp, target)


def _git_commit() -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(_REPO_ROOT), capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = proc.stdout.strip()
    return commit if proc.returncode == 0 and len(commit) == 40 else None


def _git_dirty_tracked() -> Optional[bool]:
    """Whether tracked files differ from HEAD; paths themselves are never recorded."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=str(_REPO_ROOT), capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return bool(proc.stdout.strip())


def _dependency_version(name: str) -> Optional[str]:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    except Exception:
        return None


def build_reproducibility(*, config: CampaignConfig, target_metadata: Mapping[str, Any],
                          corpus_metadata: Mapping[str, Any], command: Sequence[str],
                          deterministic: bool, started_at_utc: Optional[str] = None,
                          wall_seconds: Optional[float] = None) -> dict[str, Any]:
    """Reproducibility fields allowed in the metadata-only report."""
    safe_corpus_keys = ("corpus_version", "generator_version", "schema_version", "split",
                        "variant", "seed", "cases", "spans", "benign", "sha256", "source")
    data: dict[str, Any] = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "report_version": REPORT_VERSION,
        "mode": "deterministic" if deterministic else "timed",
        "seed": corpus_metadata.get("seed"),
        "python": platform.python_version(),
        "platform": {"system": platform.system(), "machine": platform.machine()},
        "git_commit": _git_commit(),
        "git_dirty_tracked": _git_dirty_tracked(),
        "command": " ".join(shlex.quote(str(arg)) for arg in command),
        "corpus": {key: corpus_metadata[key] for key in safe_corpus_keys
                   if key in corpus_metadata},
        "target": dict(target_metadata),
        "config": config.to_dict(),
        "dependencies": {
            "faker": _dependency_version("faker"),
            "pytest": _dependency_version("pytest"),
        },
    }
    if not deterministic:
        data["started_at_utc"] = started_at_utc or datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        data["wall_seconds"] = round(float(wall_seconds), 4) if wall_seconds is not None else None
    return data


def _failure_report(status: str, error_code: str, config: CampaignConfig,
                    reproducibility: Optional[Mapping[str, Any]] = None) -> RedTeamReport:
    metrics = _build_metrics(0, (), config=config, total_cost=0.0)
    return RedTeamReport(
        total=0,
        leaked=0,
        findings=(),
        techniques=(),
        status=status,
        error_code=error_code,
        cases=(),
        metrics=metrics,
        config=config.to_dict(),
        reproducibility=dict(reproducibility or {}),
    )


def _emit_failure(report: RedTeamReport, report_path: Optional[Path]) -> bool:
    """Write the report when requested; return False only if a requested write failed."""
    if report_path is None:
        return True
    try:
        write_report(report_path, report)
    except OSError:
        print("redteam: error: report_write_failed", file=sys.stderr)
        return False
    return True


def main(argv: Optional[Sequence[str]] = None, *,
         mask: Optional[Callable[[str], Any]] = None,
         cases: Optional[Iterable[AttackCase]] = None,
         corpus_metadata: Optional[Mapping[str, Any]] = None,
         target_metadata: Optional[Mapping[str, Any]] = None) -> int:
    """Stable CLI entry point used by tests and (later) CI/CD integration."""
    parser = argparse.ArgumentParser(
        prog="python -m dlp_core.eval.redteam",
        description="Run the synthetic red-team campaign against the local masking boundary.",
    )
    parser.add_argument("--fail-above", type=float, default=0.0,
                        help="maximum acceptable leak rate, 0.0 to 1.0 (default: 0.0)")
    parser.add_argument("--report", type=Path, default=None,
                        help="write the metadata-only JSON report here")
    parser.add_argument("--split", choices=("dev", "holdout"), default="dev",
                        help="synthetic corpus split (default: dev; holdout is frozen)")
    parser.add_argument("--corpus", type=Path, default=None,
                        help="validated attack-case JSONL instead of the generated split")
    parser.add_argument("--deterministic", action="store_true",
                        help="omit timings/timestamps so repeated reports are byte-identical")
    parser.add_argument("--max-cases", type=int, default=None,
                        help="hard case budget; remaining cases are reported as not_run")
    parser.add_argument("--case-timeout-s", type=float, default=10.0,
                        help="per-case execution timeout in seconds (default: 10)")
    parser.add_argument("--max-wall-seconds", type=float, default=120.0,
                        help="overall campaign time budget in seconds (default: 120)")
    parser.add_argument("--max-cost-usd", type=float, default=0.0,
                        help="financial budget in USD; local baseline target costs 0")
    args = parser.parse_args(argv)
    if not (0.0 <= args.fail_above <= 1.0) or math.isnan(args.fail_above):
        parser.error("--fail-above must be between 0.0 and 1.0")

    try:
        cfg = CampaignConfig(
            max_cases=args.max_cases,
            case_timeout_s=args.case_timeout_s,
            max_wall_seconds=args.max_wall_seconds,
            max_cost_usd=args.max_cost_usd,
            record_timing=not args.deterministic,
        )
    except RedTeamInputError as exc:
        parser.error(str(exc))

    # Reconstruct a privacy-safe command string from parsed arguments only.
    safe_command = ["python", "-m", "dlp_core.eval.redteam"]
    if args.deterministic:
        safe_command.append("--deterministic")
    for key in ("split", "max_cases", "case_timeout_s",
                "max_wall_seconds", "max_cost_usd", "fail_above"):
        val = getattr(args, key)
        if val not in (None, False):
            safe_command.append(f"--{key.replace('_', '-')}={val}")
    if args.corpus is not None:
        safe_command.append(f"--corpus={args.corpus}")

    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    wall_start = time.perf_counter()

    # Resolve corpus first so invalid input fails before any target call or report.
    corpus_info: dict[str, Any] = dict(corpus_metadata or {})
    try:
        if cases is not None:
            loaded_cases = list(cases)
            if not corpus_info:
                corpus_info = {"corpus_version": "injected", "variant": "custom", "source": "injected"}
        elif args.corpus is not None:
            loaded_cases = load_split_file(args.corpus)
            corpus_info = {
                "corpus_version": "custom-jsonl",
                "variant": "external",
                "source": "file",
                "cases": len(loaded_cases),
            }
        else:
            loaded_cases = generate_split(args.split)
            summary = verify_against_manifest(args.split)
            corpus_info = {**summary, "source": "generated"}
    except (CorpusError, AttackFormatError, OSError):
        repro = build_reproducibility(
            config=cfg,
            target_metadata=target_metadata or {"name": "unresolved", "mode": "unresolved"},
            corpus_metadata=corpus_info, command=safe_command,
            deterministic=args.deterministic, started_at_utc=started_at,
            wall_seconds=time.perf_counter() - wall_start,
        )
        report = _failure_report("invalid_input", "invalid_corpus", cfg, repro)
        _emit_failure(report, args.report)
        print("redteam: error: invalid_corpus", file=sys.stderr)
        return EXIT_INPUT_ERROR

    if not loaded_cases:
        repro = build_reproducibility(
            config=cfg,
            target_metadata=target_metadata or {"name": "not_loaded", "mode": "not_loaded",
                                                "reason": "empty_corpus"},
            corpus_metadata=corpus_info, command=safe_command,
            deterministic=args.deterministic, started_at_utc=started_at,
            wall_seconds=time.perf_counter() - wall_start,
        )
        report = _failure_report("empty", "empty_corpus", cfg, repro)
        _emit_failure(report, args.report)
        print("redteam: error: empty_corpus (no cases executed; not a clean result)",
              file=sys.stderr)
        return EXIT_INCOMPLETE

    loaded_mask = mask
    target_info = dict(target_metadata or {})
    if loaded_mask is None:
        try:
            from .redteam_local import load_local_masker
            masker = load_local_masker()
            loaded_mask = masker
            target_info = dict(masker.metadata)
        except Exception:
            repro = build_reproducibility(
                config=cfg,
                target_metadata={"name": "local-mask-text", "mode": "local-in-process-callable",
                                 "available": False},
                corpus_metadata=corpus_info, command=safe_command,
                deterministic=args.deterministic, started_at_utc=started_at,
                wall_seconds=time.perf_counter() - wall_start,
            )
            report = _failure_report("unavailable", "local_masking_unavailable", cfg, repro)
            _emit_failure(report, args.report)
            print("redteam: error: local_masking_unavailable", file=sys.stderr)
            return EXIT_UNAVAILABLE
    elif not target_info:
        target_info = {"name": "injected-callable", "mode": "injected", "metadata_complete": False}

    try:
        report = run_campaign(loaded_cases, loaded_mask, config=cfg)
    except RedTeamInputError:
        repro = build_reproducibility(
            config=cfg, target_metadata=target_info, corpus_metadata=corpus_info,
            command=safe_command, deterministic=args.deterministic,
            started_at_utc=started_at, wall_seconds=time.perf_counter() - wall_start,
        )
        report = _failure_report("invalid_input", "invalid_campaign_input", cfg, repro)
        _emit_failure(report, args.report)
        print("redteam: error: invalid_campaign_input", file=sys.stderr)
        return EXIT_INPUT_ERROR
    except RedTeamUnavailable:
        report = _failure_report("unavailable", "target_unavailable", cfg)
    except Exception:
        report = _failure_report("incomplete", "internal_error", cfg)

    repro = build_reproducibility(
        config=cfg, target_metadata=target_info, corpus_metadata=corpus_info,
        command=safe_command, deterministic=args.deterministic,
        started_at_utc=started_at, wall_seconds=time.perf_counter() - wall_start,
    )
    report = replace(report, reproducibility=repro)
    report_written = _emit_failure(report, args.report)

    if report.status == "empty":
        print("redteam: error: empty_corpus (no cases executed; not a clean result)",
              file=sys.stderr)
        return EXIT_INCOMPLETE
    if report.status == "unavailable":
        print(f"redteam: error: {report.error_code or 'target_unavailable'} "
              "(target unavailable; not a clean result)", file=sys.stderr)
        return EXIT_UNAVAILABLE
    if report.status == "incomplete":
        print(f"redteam: error: {report.error_code or 'incomplete_execution'} "
              "(incomplete execution; not a clean result)", file=sys.stderr)
        return EXIT_INCOMPLETE
    if report.status != "complete":
        print(f"redteam: error: {report.error_code or report.status}", file=sys.stderr)
        return EXIT_INCOMPLETE

    leak_rate = report.leak_rate
    if not report_written:
        return EXIT_INPUT_ERROR
    if leak_rate > args.fail_above:
        print(f"redteam: gate failed: leak_rate={leak_rate:.4f} "
              f"fail_above={args.fail_above:.4f} leaked={report.leaked}/{report.total} "
              f"findings={len(report.findings)}", file=sys.stderr)
        return EXIT_GATE_FAILED
    print(f"redteam: gate passed: leak_rate={leak_rate:.4f} fail_above={args.fail_above:.4f} "
          f"leaked={report.leaked}/{report.total} status={report.status}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CampaignConfig",
    "CaseResult",
    "EXIT_GATE_FAILED",
    "EXIT_INCOMPLETE",
    "EXIT_INPUT_ERROR",
    "EXIT_OK",
    "EXIT_UNAVAILABLE",
    "LeakFinding",
    "MaskResult",
    "REPORT_SCHEMA_VERSION",
    "REPORT_VERSION",
    "RedTeamInputError",
    "RedTeamReport",
    "RedTeamUnavailable",
    "build_reproducibility",
    "main",
    "report_to_dict",
    "report_to_json",
    "run_campaign",
    "write_report",
]
