"""Red-team campaign skeleton (F7).

F7 will feed synthetic `AttackCase`s through the production masker and report every case whose
output still matches an expected sensitive label. This scaffold defines the report shape and the
seam only. `run_campaign` raises `RedTeamUnavailable` instead of returning a clean report: a
fabricated "0 leaks" result would be worse than an explicit failure.

The mask callable receives text and returns masked text. Neither the input nor the output may be
logged; findings carry the case ID, technique, labels and a fixed detail code only.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

from .attacks import AttackCase


class RedTeamUnavailable(RuntimeError):
    """The campaign runner is not implemented/available. Never report a clean run by default."""


@dataclass(frozen=True, slots=True)
class LeakFinding:
    """One case that leaked. No text, no values, no offsets copied from the case."""

    case_id: str
    technique: str
    leaked_labels: tuple[str, ...]
    detail_code: str = "residual_match"


@dataclass(frozen=True, slots=True)
class RedTeamReport:
    """Aggregate result. `leak_rate` is 0 for an empty campaign by definition."""

    total: int
    leaked: int
    findings: tuple[LeakFinding, ...] = ()
    techniques: tuple[str, ...] = ()

    @property
    def leak_rate(self) -> float:
        return self.leaked / self.total if self.total else 0.0


def run_campaign(cases: Iterable[AttackCase],
                 mask: Callable[[str], str]) -> RedTeamReport:
    """F7 replaces this with the real mask-and-score loop. No text is read in the scaffold."""
    raise RedTeamUnavailable("redteam")


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI used by the testing gate.

    The campaign runner and corpus arrive with F7. Until then the command prints an explicit
    skip and exits 0 — the same outcome the gate has when this file does not exist yet. It
    deliberately writes no report: a missing artifact cannot be mistaken for a clean run, while
    a fabricated zero-leak report could. Once F7 lands, this function runs the campaign and
    exits non-zero when `leak_rate > --fail-above`.
    """
    parser = argparse.ArgumentParser(
        prog="python -m dlp_core.eval.redteam",
        description="Run the synthetic red-team campaign (scaffold: unavailable until F7).",
    )
    parser.add_argument("--fail-above", type=float, default=0.0,
                        help="maximum acceptable leak rate, 0.0 to 1.0 (default: 0.0)")
    parser.add_argument("--report", type=Path, default=None,
                        help="write the JSON report here (never written by the scaffold)")
    args = parser.parse_args(argv)
    if not 0.0 <= args.fail_above <= 1.0:
        parser.error("--fail-above must be between 0.0 and 1.0")

    print("redteam: campaign runner is a scaffold (unavailable); skipping, no report written",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["LeakFinding", "RedTeamReport", "RedTeamUnavailable", "main", "run_campaign"]
