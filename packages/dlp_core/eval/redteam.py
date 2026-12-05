"""Red-team campaign skeleton (F7).

F7 will feed synthetic `AttackCase`s through the production masker and report every case whose
output still matches an expected sensitive label. This scaffold defines the report shape and the
seam only. `run_campaign` raises `RedTeamUnavailable` instead of returning a clean report: a
fabricated "0 leaks" result would be worse than an explicit failure.

The mask callable receives text and returns masked text. Neither the input nor the output may be
logged; findings carry the case ID, technique, labels and a fixed detail code only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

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


__all__ = ["LeakFinding", "RedTeamReport", "RedTeamUnavailable", "run_campaign"]
