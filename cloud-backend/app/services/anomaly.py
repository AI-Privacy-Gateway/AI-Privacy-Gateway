"""Multi-method audit anomaly detection (F5): metadata-only behavioral scoring.

Combines the baseline statistical methods with robust, non-parametric and information-theoretic
detectors in pure Python (no heavy ML dependencies):

  1. zscore    — Standard Z-Score on per-device hourly volume (mean + std).
  2. mad       — Modified Z-Score (Median + MAD, Iglewicz-Hoaglin): resistant to outlier swamping.
  3. ewma      — Exponentially Weighted Moving Average for gradual volume drift.
  4. jsd       — Jensen-Shannon Divergence (bounded [0, 1]) on entity_types mix (handles unseen labels).
  5. odd_hour  — Per-device empirical 24h activity profile (falls back to 00:00-05:00 UTC).
  6. iqr       — Tukey IQR upper fence (Q3 + 1.5*IQR) for fail_closed bursts and latency_ms tails.

Privacy contract: NEVER queries `conversation_id`, prompt text, or any free-form field. Only
aggregate counts, entity_types maps, latency_ms, endpoint_id, and timestamps are read.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Optional

from app.db import AnomalyScore, AuditEvent, get_session, init_db

VALID_METHODS = frozenset({"ensemble", "zscore", "mad", "ewma", "jsd", "odd_hour", "iqr"})
BASELINE_HOURS = 168  # 7 days prior to window_start


class AnomalyUnavailable(RuntimeError):
    """Raised when the scorer cannot run (e.g. invalid window or method)."""


@dataclass(frozen=True, slots=True)
class AnomalyWindow:
    """One scored window. `reason_code` is a fixed vocabulary, never free text."""

    window_start: datetime
    window_end: datetime
    score: float
    reason_code: str


# ------------------------------------------------------------------ pure math helpers

def _zscore(baseline: list[float], current: float) -> Optional[float]:
    if len(baseline) < 3:
        return None
    mu = statistics.mean(baseline)
    sigma = statistics.pstdev(baseline)
    if sigma == 0.0:
        return 10.0 if current > mu and current >= 5 else None
    z = (current - mu) / sigma
    return round(z, 3) if z > 3.0 else None


def _modified_zscore(baseline: list[float], current: float) -> Optional[float]:
    """Iglewicz-Hoaglin Modified Z-Score using Median & MAD (threshold 3.5)."""
    if len(baseline) < 3:
        return None
    med = statistics.median(baseline)
    devs = [abs(x - med) for x in baseline]
    mad = statistics.median(devs)
    if mad == 0.0:
        return 10.0 if current > med and current >= max(5.0, med * 2.0) else None
    m_score = 0.6745 * (current - med) / mad
    return round(m_score, 3) if m_score > 3.5 else None


def _ewma_drift(ordered_series: list[float], current: float, alpha: float = 0.3) -> Optional[float]:
    """EWMA control chart: flags upward drift exceeding ewma + 3 * ewma_std."""
    if len(ordered_series) < 3:
        return None
    s = ordered_series[0]
    residuals: list[float] = []
    for x in ordered_series[1:]:
        residuals.append(x - s)
        s = alpha * x + (1.0 - alpha) * s
    std = statistics.pstdev(residuals) if len(residuals) >= 2 else 0.0
    limit = s + max(3.0 * std, max(3.0, 0.5 * s))
    if current > limit and current >= 5:
        ratio = (current - s) / max(std, 1.0)
        return round(ratio, 3)
    return None


def _jsd(baseline_counts: Counter[str], current_counts: Counter[str]) -> Optional[float]:
    """Jensen-Shannon Divergence (base 2, bounded [0, 1]) between baseline and current entity mix."""
    b_total = sum(baseline_counts.values())
    c_total = sum(current_counts.values())
    if b_total < 5 or c_total < 3:
        return None
    vocab = set(baseline_counts) | set(current_counts)
    k = len(vocab)
    # Laplace smoothing (+0.5) avoids zero-division while preserving sensitivity to unseen labels
    p = {lbl: (current_counts[lbl] + 0.5) / (c_total + 0.5 * k) for lbl in vocab}
    q = {lbl: (baseline_counts[lbl] + 0.5) / (b_total + 0.5 * k) for lbl in vocab}
    m = {lbl: 0.5 * (p[lbl] + q[lbl]) for lbl in vocab}
    kl_pm = sum(p[lbl] * math.log2(p[lbl] / m[lbl]) for lbl in vocab)
    kl_qm = sum(q[lbl] * math.log2(q[lbl] / m[lbl]) for lbl in vocab)
    jsd_val = 0.5 * (kl_pm + kl_qm)
    return round(jsd_val, 3) if jsd_val >= 0.35 else None


def _iqr_upper_fence(baseline: list[float], current: float, min_abs: float = 3.0) -> Optional[float]:
    """Tukey IQR upper fence (Q3 + 1.5 * IQR). Returns normalized exceedance score."""
    if len(baseline) < 4 or current < min_abs:
        return None
    qs = statistics.quantiles(baseline, n=4, method="inclusive")
    q1, q3 = qs[0], qs[2]
    iqr = q3 - q1
    fence = q3 + 1.5 * iqr
    if current > fence:
        scale = max(iqr, 1.0)
        return round((current - fence) / scale + 1.5, 3)
    return None


def _odd_hour_score(baseline_hours: Counter[int], current_hours: Counter[int]) -> Optional[float]:
    """Flag activity in hours with <2% of device's baseline traffic (or 00:00-05:00 if sparse)."""
    c_total = sum(current_hours.values())
    if c_total == 0:
        return None
    b_total = sum(baseline_hours.values())
    if b_total >= 20:
        odd_hits = sum(cnt for hr, cnt in current_hours.items() if (baseline_hours[hr] / b_total) < 0.02)
    else:
        odd_hits = sum(cnt for hr, cnt in current_hours.items() if 0 <= hr <= 5)
    frac = odd_hits / c_total
    if odd_hits >= 2 and frac >= 0.5:
        return round(frac * 5.0, 3)
    return None


# ------------------------------------------------------------------ public API

def _hour_bucket(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def detect_anomalies(
    org_id: int,
    window_start: datetime,
    window_end: datetime,
    *,
    db=None,
    method: str = "ensemble",
    persist: bool = False,
) -> list[AnomalyWindow]:
    """Score per-device audit activity in [window_start, window_end) against the prior 7d baseline.

    Never selects `conversation_id` or prompt content.
    """
    if window_end <= window_start:
        raise AnomalyUnavailable("invalid_window")
    if method not in VALID_METHODS:
        raise AnomalyUnavailable("invalid_method")

    baseline_start = window_start - timedelta(hours=BASELINE_HOURS)
    own_session = db is None
    session = get_session(init_db()) if own_session else db
    try:
        rows = (
            session.query(
                AuditEvent.endpoint_id,
                AuditEvent.event_type,
                AuditEvent.entity_types,
                AuditEvent.entity_count,
                AuditEvent.latency_ms,
                AuditEvent.timestamp,
            )
            .filter(
                AuditEvent.org_id == org_id,
                AuditEvent.timestamp >= baseline_start,
                AuditEvent.timestamp < window_end,
            )
            .all()
        )

        # Group events per device (endpoint_id or 0 for unscoped)
        by_device: dict[int, list] = defaultdict(list)
        for r in rows:
            by_device[r.endpoint_id or 0].append(r)

        findings: list[AnomalyWindow] = []
        want: Iterable[str] = (
            ("zscore", "mad", "ewma", "jsd", "odd_hour", "iqr")
            if method == "ensemble"
            else (method,)
        )
        want_set = set(want)

        for _, dev_rows in sorted(by_device.items()):
            base_rows = [r for r in dev_rows if r.timestamp < window_start]
            cur_rows = [r for r in dev_rows if r.timestamp >= window_start]
            if not cur_rows:
                continue

            # Hourly volume buckets for baseline
            base_hourly: dict[datetime, float] = defaultdict(float)
            base_fail_hourly: dict[datetime, float] = defaultdict(float)
            base_latencies: list[float] = []
            base_types: Counter[str] = Counter()
            base_hours: Counter[int] = Counter()

            for r in base_rows:
                hk = _hour_bucket(r.timestamp)
                base_hourly[hk] += 1.0
                if r.event_type == "fail_closed":
                    base_fail_hourly[hk] += 1.0
                if r.latency_ms is not None:
                    base_latencies.append(float(r.latency_ms))
                for lbl, cnt in (r.entity_types or {}).items():
                    base_types[str(lbl).upper()] += int(cnt)
                base_hours[r.timestamp.hour] += 1

            ordered_hours = sorted(base_hourly)
            base_vol_series = [base_hourly[h] for h in ordered_hours]
            base_fail_series = [base_fail_hourly[h] for h in ordered_hours]

            window_hours = max(1.0, (window_end - window_start).total_seconds() / 3600.0)
            cur_vol = float(len(cur_rows)) / window_hours
            cur_fail = float(sum(1 for r in cur_rows if r.event_type == "fail_closed")) / window_hours
            cur_latencies = [float(r.latency_ms) for r in cur_rows if r.latency_ms is not None]
            cur_types: Counter[str] = Counter()
            cur_hours: Counter[int] = Counter()
            for r in cur_rows:
                for lbl, cnt in (r.entity_types or {}).items():
                    cur_types[str(lbl).upper()] += int(cnt)
                cur_hours[r.timestamp.hour] += 1

            def _emit(score: Optional[float], code: str) -> None:
                if score is not None:
                    findings.append(AnomalyWindow(window_start, window_end, score, code))

            if "zscore" in want_set:
                _emit(_zscore(base_vol_series, cur_vol), "volume_spike_zscore")
            if "mad" in want_set:
                _emit(_modified_zscore(base_vol_series, cur_vol), "volume_spike_mad")
            if "ewma" in want_set:
                _emit(_ewma_drift(base_vol_series, cur_vol), "volume_drift_ewma")
            if "jsd" in want_set:
                _emit(_jsd(base_types, cur_types), "entity_mix_jsd")
            if "odd_hour" in want_set:
                _emit(_odd_hour_score(base_hours, cur_hours), "odd_hour_activity")
            if "iqr" in want_set:
                _emit(_iqr_upper_fence(base_fail_series, cur_fail, min_abs=3.0), "fail_closed_spike")
                if cur_latencies:
                    _emit(_iqr_upper_fence(base_latencies, max(cur_latencies), min_abs=50.0), "latency_iqr_spike")

        if persist and findings:
            existing_rows = (
                session.query(AnomalyScore)
                .filter(
                    AnomalyScore.org_id == org_id,
                    AnomalyScore.window_end > window_start,
                    AnomalyScore.window_start < window_end,
                )
                .all()
            )
            by_reason = {row.reason_code: row for row in existing_rows}
            for item in findings:
                cur = by_reason.get(item.reason_code)
                if cur is not None:
                    cur.window_start = item.window_start
                    cur.window_end = item.window_end
                    if item.score > cur.score:
                        cur.score = item.score
                else:
                    row = AnomalyScore(
                        org_id=org_id,
                        window_start=item.window_start,
                        window_end=item.window_end,
                        score=item.score,
                        reason_code=item.reason_code,
                    )
                    session.add(row)
                    by_reason[item.reason_code] = row
            session.commit()

        return findings
    finally:
        if own_session:
            session.close()


__all__ = ["AnomalyUnavailable", "AnomalyWindow", "VALID_METHODS", "detect_anomalies"]
