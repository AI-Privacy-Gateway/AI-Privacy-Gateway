"""Multi-method audit anomaly detection tests: Z-Score, MAD, EWMA, JSD, odd-hour, IQR, isolation."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.db import AuditEvent, Endpoint, get_session, init_db
from app.services.anomaly import AnomalyUnavailable, detect_anomalies


def _seed_events(rows: list[tuple[int, int, str, dict, int, int, datetime]]) -> None:
    s = get_session(init_db())
    try:
        for org_id, ep_id, etype, etypes, count, lat, ts in rows:
            s.add(AuditEvent(
                org_id=org_id,
                endpoint_id=ep_id,
                event_type=etype,
                entity_types=etypes,
                entity_count=count,
                latency_ms=lat,
                conversation_id="conv-secret-must-not-be-read",
                timestamp=ts,
            ))
        s.commit()
    finally:
        s.close()


def _mk_endpoint(org_id: int = 1, hostname: str = "laptop-1") -> int:
    s = get_session(init_db())
    try:
        ep = Endpoint(org_id=org_id, hostname=hostname)
        s.add(ep)
        s.commit()
        return ep.id
    finally:
        s.close()


def test_zscore_and_mad_and_mad_beats_outlier_swamping(client):
    ep = _mk_endpoint(1)
    now = datetime(2026, 12, 10, 14, 0, 0)
    rows = []
    # 9 normal baseline hours: ~3 events/hour (varying slightly 2..4 so MAD > 0)
    for h in range(1, 10):
        cnt = 2 + (h % 3)
        for _ in range(cnt):
            rows.append((1, ep, "mask", {"PERSON": 1}, 1, 12, now - timedelta(hours=h)))
    # 1 extreme historical outlier (100 events in one hour) that inflates std dev
    for _ in range(100):
        rows.append((1, ep, "mask", {"PERSON": 1}, 1, 12, now - timedelta(hours=12)))
    # Current window: 15 events — enough to be anomalous vs normal ~3/hr, but masked for Z-Score by the 100 outlier
    for _ in range(15):
        rows.append((1, ep, "mask", {"PERSON": 1}, 1, 12, now + timedelta(minutes=10)))
    _seed_events(rows)

    z_res = detect_anomalies(1, now, now + timedelta(hours=1), method="zscore")
    mad_res = detect_anomalies(1, now, now + timedelta(hours=1), method="mad")
    assert z_res == []                                         # swamped by the 100-event outlier
    assert [r.reason_code for r in mad_res] == ["volume_spike_mad"]


def test_ewma_catches_gradual_drift(client):
    ep = _mk_endpoint(1)
    now = datetime(2026, 12, 10, 14, 0, 0)
    rows = []
    # Steady baseline ~2/hr for 8 hours, then creeping upward 3 -> 4 -> 5 -> 6, then 14 now
    counts = [2, 2, 2, 2, 2, 2, 3, 4, 5, 6]
    for idx, c in enumerate(counts):
        ts = now - timedelta(hours=len(counts) - idx)
        for _ in range(c):
            rows.append((1, ep, "mask", {"EMAIL": 1}, 1, 10, ts))
    for _ in range(14):
        rows.append((1, ep, "mask", {"EMAIL": 1}, 1, 10, now + timedelta(minutes=5)))
    _seed_events(rows)

    res = detect_anomalies(1, now, now + timedelta(hours=1), method="ewma")
    assert [r.reason_code for r in res] == ["volume_drift_ewma"]


def test_jsd_catches_entity_mix_shift_even_when_volume_is_unchanged(client):
    ep = _mk_endpoint(1)
    now = datetime(2026, 12, 10, 14, 0, 0)
    rows = []
    # Baseline: 5 hours x 4 events of PERSON/EMAIL only
    for h in range(1, 6):
        for _ in range(4):
            rows.append((1, ep, "mask", {"PERSON": 2, "EMAIL": 1}, 3, 15, now - timedelta(hours=h)))
    # Current window: same volume (4 events), but suddenly PRIVATE_KEY & CREDIT_CARD
    for _ in range(4):
        rows.append((1, ep, "mask", {"PRIVATE_KEY": 2, "CREDIT_CARD": 2}, 4, 15, now + timedelta(minutes=5)))
    _seed_events(rows)

    vol = detect_anomalies(1, now, now + timedelta(hours=1), method="zscore")
    mix = detect_anomalies(1, now, now + timedelta(hours=1), method="jsd")
    assert vol == []
    assert [r.reason_code for r in mix] == ["entity_mix_jsd"]
    assert 0.35 <= mix[0].score <= 1.0


def test_odd_hour_profile_flags_off_hours_activity(client):
    ep = _mk_endpoint(1)
    now = datetime(2026, 12, 10, 3, 0, 0)   # 03:00 UTC
    rows = []
    # 25 baseline events all between 10:00-16:00
    for i in range(25):
        ts = datetime(2026, 12, 9, 10 + (i % 6), 15, 0)
        rows.append((1, ep, "mask", {"PERSON": 1}, 1, 10, ts))
    # 3 events at 03:00
    for m in (5, 10, 15):
        rows.append((1, ep, "mask", {"PERSON": 1}, 1, 10, now + timedelta(minutes=m)))
    _seed_events(rows)

    res = detect_anomalies(1, now, now + timedelta(hours=1), method="odd_hour")
    assert [r.reason_code for r in res] == ["odd_hour_activity"]


def test_iqr_flags_fail_closed_and_latency_spikes(client):
    ep = _mk_endpoint(1)
    now = datetime(2026, 12, 10, 14, 0, 0)
    rows = []
    for h in range(1, 7):
        rows.append((1, ep, "mask", {"PERSON": 1}, 1, 10 + (h % 2), now - timedelta(hours=h)))
    # Current window: 4 fail_closed events + 500ms latency
    for m in (1, 2, 3, 4):
        rows.append((1, ep, "fail_closed", {"POLICY_BLOCK": 1}, 1, 500, now + timedelta(minutes=m)))
    _seed_events(rows)

    res = detect_anomalies(1, now, now + timedelta(hours=1), method="iqr")
    codes = {r.reason_code for r in res}
    assert {"fail_closed_spike", "latency_iqr_spike"} <= codes


def test_scan_endpoint_persists_and_is_tenant_isolated(agent_client, A, B):
    ep_a = _mk_endpoint(1, "org-a-dev")
    now = datetime.utcnow()
    rows = []
    for h in range(1, 7):
        for _ in range(2):
            rows.append((1, ep_a, "mask", {"PERSON": 1}, 1, 10, now - timedelta(hours=h)))
    for m in range(12):
        rows.append((1, ep_a, "mask", {"API_KEY": 2}, 2, 10, now - timedelta(minutes=5)))
    _seed_events(rows)

    r = agent_client.post("/api/insights/anomalies/scan", json={"hours": 1, "method": "ensemble"}, headers=A)
    assert r.status_code == 200, r.text
    assert len(r.json()) >= 1
    assert len(agent_client.get("/api/insights/anomalies", headers=A).json()) >= 1
    assert agent_client.get("/api/insights/anomalies", headers=B).json() == []


def test_invalid_window_or_method_raises(client):
    now = datetime(2026, 12, 10, 14, 0, 0)
    with pytest.raises(AnomalyUnavailable):
        detect_anomalies(1, now, now)
    with pytest.raises(AnomalyUnavailable):
        detect_anomalies(1, now, now + timedelta(hours=1), method="bogus")


def test_multi_hour_window_normalizes_hourly_rate(client):
    now = datetime(2026, 12, 10, 14, 0, 0)
    win_start = now - timedelta(hours=6)
    rows = []
    # Consistent rate: 4 events/hour for 10 baseline hours, and 4 events/hour for the 6h window
    for h in range(7, 17):
        for _ in range(4):
            rows.append((1, None, "mask", {"PERSON": 1}, 1, 10, now - timedelta(hours=h)))
    for h in range(1, 7):
        for _ in range(4):
            rows.append((1, None, "mask", {"PERSON": 1}, 1, 10, now - timedelta(hours=h) + timedelta(minutes=10)))
    _seed_events(rows)
    findings = detect_anomalies(1, win_start, now, method="zscore")
    assert findings == []


def test_repeated_scan_does_not_duplicate_scores(agent_client, A):
    ep_a = _mk_endpoint(1, "host-dup")
    now = datetime.utcnow()
    rows = []
    for h in range(1, 7):
        for _ in range(2):
            rows.append((1, ep_a, "mask", {"PERSON": 1}, 1, 10, now - timedelta(hours=h)))
    for _ in range(12):
        rows.append((1, ep_a, "mask", {"API_KEY": 2}, 2, 10, now - timedelta(minutes=5)))
    _seed_events(rows)

    r1 = agent_client.post("/api/insights/anomalies/scan", json={"hours": 1, "method": "zscore"}, headers=A)
    r2 = agent_client.post("/api/insights/anomalies/scan", json={"hours": 1, "method": "zscore"}, headers=A)
    assert r1.status_code == 200 and r2.status_code == 200
    assert len(agent_client.get("/api/insights/anomalies", headers=A).json()) == 1
