"""Datetime → JSON helpers shared by the API response models.

Naive datetimes in the database are UTC. Serializing one with `.isoformat()` alone would emit
`2026-01-01T12:00:00` with no zone, and every client would read it as *its own* local time —
so the wire format always carries the zone (`...Z`). The same three lines lived in both
`api/audit.py` and `api/policy.py`; they live here so the two cannot drift apart.
"""
from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC "now" — the shape every `DateTime` column stores (see module docstring).

    `datetime.utcnow()` is deprecated on Python 3.12+ and warns on every call; this is the
    same value without the warning, and it keeps the "columns are naive UTC" rule in one
    place instead of at every call site.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utc_z(v: datetime) -> str:
    """ISO-8601 UTC with a `Z` suffix: `2026-01-01T12:00:00Z`.

    A value that already has a zone is kept as-is (and normalized to `Z`); a naive value is
    assumed to be UTC, because that is what the columns store.
    """
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.isoformat().replace("+00:00", "Z")
