"""Audit anomaly scoring scaffold (F5).

Anomaly detection compares aggregate counts (events, entities, latency) across time windows.
Inputs are metadata only; the service must never select `conversation_id`, prompt text or any
other free-form field. Scores are stored in `anomaly_scores` with a fixed reason code so the
dashboard can explain a spike without exposing the underlying events.

The scaffold raises `AnomalyUnavailable` rather than returning an empty list, so "no anomalies"
always means the scorer actually ran.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


class AnomalyUnavailable(RuntimeError):
    """The scorer is not implemented/available. Never blocks audit ingestion."""


@dataclass(frozen=True, slots=True)
class AnomalyWindow:
    """One scored window. `reason_code` is a fixed vocabulary, never free text."""

    window_start: datetime
    window_end: datetime
    score: float
    reason_code: str


def detect_anomalies(org_id: int, window_start: datetime,
                     window_end: datetime) -> list[AnomalyWindow]:
    """F5 replaces this with real scoring. The scaffold must not fabricate scores."""
    raise AnomalyUnavailable("anomaly")


__all__ = ["AnomalyUnavailable", "AnomalyWindow", "detect_anomalies"]
