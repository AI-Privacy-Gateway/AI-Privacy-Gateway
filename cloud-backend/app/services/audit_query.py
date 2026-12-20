"""Read-only audit query engine + strict text-to-SQL guard (F5).

Security & privacy contract:
  * Only reads `audit_events_v` (the view that omits `conversation_id` and any prompt content).
  * Every query is tenant-scoped by wrapping `audit_events_v` in a bound `WHERE org_id = :tenant_org_id`
    subquery — tenant isolation is NEVER delegated to the LLM.
  * Rejects multi-statements, comments, UNION, writes/DDL/PRAGMA, disallowed tables, and `conversation_id`.
  * Enforces a hard row limit (`MAX_ROWS = 100`).
"""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import text

from app.db import get_session, init_db
from app.timeutils import utcnow

MAX_ROWS = 100
ALLOWED_COLUMNS = frozenset({
    "id", "org_id", "endpoint_id", "event_type", "entity_types",
    "entity_count", "latency_ms", "timestamp",
})
_FORBIDDEN_KEYWORDS = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|"
    r"VACUUM|REINDEX|EXEC|EXECUTE|CALL|GRANT|REVOKE|UNION|INTO|OUTFILE|DUMPFILE|"
    r"LOAD_EXTENSION|SQLITE_MASTER|SQLITE_SCHEMA|INFORMATION_SCHEMA|PG_CATALOG)\b",
    re.I,
)
_TABLE_REF_RE = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_.]*)", re.I)
_FROM_CLAUSE_RE = re.compile(
    r"\bFROM\s+(.+?)(?=\b(?:WHERE|GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT|OFFSET)\b|\)|$)",
    re.I | re.S,
)
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\b", re.I)


class AuditQueryUnavailable(RuntimeError):
    """The query engine cannot run."""


class AuditQueryInvalid(ValueError):
    """SQL rejected by the read-only security whitelist (fixed reason code)."""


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


def _p95(values: list[int]) -> Optional[int]:
    if not values:
        return None
    s = sorted(values)
    idx = max(0, math.ceil(0.95 * len(s)) - 1)
    return int(s[idx])


def query_audit_metadata(org_id: int, query: AuditQuery, *, db=None) -> list[AuditBucket]:
    """Run a bounded aggregate query over `audit_events_v` scoped to `org_id`."""
    since = utcnow() - timedelta(hours=query.hours)
    own = db is None
    session = get_session(init_db()) if own else db
    try:
        sql = (
            "SELECT event_type, entity_types, entity_count, latency_ms, timestamp "
            "FROM audit_events_v WHERE org_id = :org_id AND timestamp >= :since"
        )
        params: dict[str, Any] = {"org_id": org_id, "since": since}
        if query.event_type:
            sql += " AND event_type = :event_type"
            params["event_type"] = query.event_type

        rows = session.execute(text(sql), params).fetchall()
        grouped: dict[str, list[tuple[int, Optional[int], Optional[datetime]]]] = defaultdict(list)

        for etype, raw_types, ecount, lat, ts in rows:
            types_map = json.loads(raw_types) if isinstance(raw_types, str) else (raw_types or {})
            if query.entity_type:
                cnt = int(types_map.get(query.entity_type, 0))
                if cnt <= 0:
                    continue
                ent_val = cnt
            else:
                ent_val = int(ecount or 0)
            grouped[str(etype)].append((ent_val, int(lat) if lat is not None else None, ts))

        out: list[AuditBucket] = []
        for etype, items in sorted(grouped.items()):
            lats = [lat for _, lat, _ in items if lat is not None]
            timestamps = [ts for _, _, ts in items if ts is not None]
            win = min(timestamps) if timestamps else None
            if isinstance(win, str):
                win = datetime.fromisoformat(win)
            out.append(AuditBucket(
                event_type=etype,
                events=len(items),
                entities=sum(e for e, _, _ in items),
                p95_latency_ms=_p95(lats),
                window_start=win,
            ))
        return out
    finally:
        if own:
            session.close()


def validate_readonly_sql(raw_sql: str) -> str:
    """Validate and normalize a single SELECT over `audit_events_v` with a hard LIMIT <= 100."""
    sql = (raw_sql or "").strip()
    if sql.endswith(";"):
        sql = sql[:-1].strip()
    if not sql or ";" in sql:
        raise AuditQueryInvalid("multi_statement_or_empty")
    if "--" in sql or "/*" in sql or "*/" in sql:
        raise AuditQueryInvalid("comments_not_allowed")
    if not re.match(r"^\s*SELECT\b", sql, re.I):
        raise AuditQueryInvalid("only_select_allowed")
    if _FORBIDDEN_KEYWORDS.search(sql):
        raise AuditQueryInvalid("forbidden_keyword")
    if re.search(r"\bconversation_id\b", sql, re.I):
        raise AuditQueryInvalid("forbidden_column")

    tables = _TABLE_REF_RE.findall(sql)
    if not tables or any(t.lower() != "audit_events_v" for t in tables):
        raise AuditQueryInvalid("disallowed_table")
    for clause in _FROM_CLAUSE_RE.findall(sql):
        if "," in clause or re.search(r"\bJOIN\b", clause, re.I):
            raise AuditQueryInvalid("disallowed_table")

    # Enforce row limit <= MAX_ROWS
    m = _LIMIT_RE.search(sql)
    if m:
        lim = min(MAX_ROWS, max(1, int(m.group(1))))
        sql = _LIMIT_RE.sub(f"LIMIT {lim}", sql, count=1)
    else:
        sql = f"{sql} LIMIT {MAX_ROWS}"
    return sql


def execute_readonly_audit_sql(org_id: int, raw_sql: str, *, db=None) -> tuple[str, list[dict[str, Any]]]:
    """Execute a validated SELECT over a tenant-scoped `audit_events_v` subquery."""
    safe_sql = validate_readonly_sql(raw_sql)
    # Replace bare `audit_events_v` table reference with a tenant-locked subquery so org_id
    # isolation holds regardless of WHERE clauses generated by an LLM.
    scoped_sql = re.sub(
        r"\b(FROM|JOIN)\s+audit_events_v\b",
        r"\1 (SELECT id, org_id, endpoint_id, event_type, entity_types, entity_count, latency_ms, timestamp "
        r"FROM audit_events_v WHERE org_id = :_tenant_org_id) AS audit_events_v",
        safe_sql,
        flags=re.I,
    )

    own = db is None
    session = get_session(init_db()) if own else db
    try:
        res = session.execute(text(scoped_sql), {"_tenant_org_id": org_id})
        cols = list(res.keys())
        rows = [
            {col: (val.isoformat() if isinstance(val, datetime) else val) for col, val in zip(cols, r)}
            for r in res.fetchmany(MAX_ROWS)
        ]
        return safe_sql, rows
    except AuditQueryInvalid:
        raise
    except Exception:
        raise AuditQueryInvalid("sql_execution_failed") from None
    finally:
        if own:
            session.close()


__all__ = [
    "ALLOWED_COLUMNS",
    "AuditBucket",
    "AuditQuery",
    "AuditQueryInvalid",
    "AuditQueryUnavailable",
    "MAX_ROWS",
    "execute_readonly_audit_sql",
    "query_audit_metadata",
    "validate_readonly_sql",
]
