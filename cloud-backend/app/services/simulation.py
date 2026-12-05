"""Policy-change simulation scaffold (F4).

`simulate_policy_change` will route a synthetic eval set through `dlp_core.policy` and return
only aggregate outcomes (how many cases changed action, how many would block, and the labels
involved). It never reads audit rows, prompt text or vault values, and it never writes policy.

This scaffold raises `SimulationUnavailable` instead of returning zeros: a zero result would
look like a real simulation that found no impact. The copilot tool calls this service once F4
implements it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


class SimulationUnavailable(RuntimeError):
    """The simulation engine is not implemented/available. Never blocks a policy edit."""


@dataclass(frozen=True, slots=True)
class SimulationResult:
    """Aggregate outcome of one proposed change. Counts and labels only, never case text."""

    entity_type: str
    proposed_action: str
    case_set: str
    cases: int
    changed: int
    blocked: int
    labels: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def simulate_policy_change(entity_type: str, proposed_action: str, case_set: str = "default",
                           *, eval_dir: Optional[str] = None) -> SimulationResult:
    """F4 replaces this with the real simulation. The scaffold must not fabricate a result."""
    raise SimulationUnavailable("simulation")


__all__ = ["SimulationResult", "SimulationUnavailable", "simulate_policy_change"]
