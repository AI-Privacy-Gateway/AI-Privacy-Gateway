"""Read-only audit query scaffold (F5).

The insights agent needs a narrow, auditable query surface over the `audit_events_v` view.
This module defines the request/response shapes and the failure mode. F5 implements the
query builder (or a vetted read-only SQL generator) here; it must:

  * filter by `org_id` first, always (tenant isolation is not delegated to the model);
  * read only `audit_events_v`, which excludes `conversation_id` and any content field;
  * return aggregate rows (counts, latency, labels), never event payloads;
  * reject anything that is not a single SELECT.

The scaffold raises `AuditQueryUnavailable` rather than returning an empty result, so the
caller can distinguish "not implemented" from "no matching events".
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


class AuditQueryUnavailable(RuntimeError):
    """The query engine is not implemented/available. Never blocks the audit API."""


@dataclass(frozen=True, slots=True)
class AuditQuery:
    """A bounded metadata query. Times are UTC; `hours` is capped by the router schema."""

    hours: int = 24
    event_type: Optional[str] = None
    entity_type: Optional[str] = None


@dataclass(frozen=True, slots=True)
class AuditBucket:
    """One aggregate row: counts and timing only."""

    event_type: str
    events: int
    entities: int
    p95_latency_ms: Optional[int] = None
    window_start: Optional[datetime] = None


def query_audit_metadata(org_id: int, query: AuditQuery) -> list[AuditBucket]:
    """F5 replaces this with the real read-only query. The scaffold must not fabricate rows."""
    raise AuditQueryUnavailable("audit_query")


__all__ = [
    "AuditBucket",
    "AuditQuery",
    "AuditQueryUnavailable",
    "query_audit_metadata",
]
