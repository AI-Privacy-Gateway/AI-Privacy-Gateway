"""Audit insights agent (F5): "Ask your audit log" (text-to-SQL) and weekly risk summaries.

Metadata-only contract:
  * Never receives prompt text or `conversation_id`.
  * Text-to-SQL only sees the `audit_events_v` schema and runs through `execute_readonly_audit_sql`,
    which enforces single-SELECT, table/column whitelisting, LIMIT <= 100, and tenant-locked `org_id`.
  * `summarize()` aggregates 7-day counts from `audit_events_v` and `anomaly_scores`, generates an
    executive risk narrative via `LLMRouter`, and upserts `weekly_summaries`.
"""
from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Optional

from sqlalchemy import text

from app.db import AnomalyScore, WeeklySummary, get_session, init_db
from app.llm import LLMRouter, LLMUnavailable
from app.services.audit_query import AuditQueryInvalid, execute_readonly_audit_sql
from dlp_core.tier1 import Tier1Engine

from .copilot import AgentDisabled, AgentInputRejected, AgentUnavailable
from .tools import INSIGHTS_TOOLS, SummarizeWeekInput, ToolSpec

_TIER1 = Tier1Engine()

_SQL_SYSTEM_PROMPT = (
    "You translate an admin's question about DLP audit metadata into ONE read-only SQLite SELECT query.\n"
    "Allowed view: ONLY `audit_events_v` with columns:\n"
    "  id (INT), org_id (INT), endpoint_id (INT), event_type (TEXT: mask|detect|file|fail_closed|demask),\n"
    "  entity_types (JSON text, e.g. '{\"PERSON\": 2}'), entity_count (INT), latency_ms (INT), timestamp (DATETIME).\n"
    "Rules:\n"
    "1. If the input is a greeting or not a question about audit logs, return {\"reply\": \"Ask a question about your audit logs, such as event counts, entity types, or latency.\"}.\n"
    "2. Otherwise return ONLY a JSON object: {\"sql\": \"SELECT ... FROM audit_events_v ... LIMIT 50\"}.\n"
    "3. Use ONLY SELECT over `audit_events_v`. Never use UNION, comments, subqueries on other tables, or writes.\n"
    "4. Prefer aggregate queries (COUNT, SUM, AVG, MAX, GROUP BY) over raw rows.\n"
    "5. Always include LIMIT <= 100."
)

_ANSWER_SYSTEM_PROMPT = (
    "You summarize DLP audit metadata query results concisely in 1-3 sentences. "
    "Mention only aggregate counts, event types, latency, or device IDs present in the rows."
)

_WEEKLY_SYSTEM_PROMPT = (
    "You are a security analyst writing a concise weekly DLP risk summary (2-4 sentences) for an organization admin.\n"
    "You receive ONLY aggregate metadata (event counts, top entity types, fail-closed blocks, latency, and anomaly counts).\n"
    "Highlight key risks (high fail_closed counts, sensitive entity spikes, or anomalies) and recommend next checks if needed."
)


@dataclass(frozen=True)
class AskAuditResult:
    answer: str
    sql: str
    rows: list[dict[str, Any]]
    provider: str
    model: str


def _extract_sql_or_reply(raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = txt.strip("`").lstrip("json").strip()
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            if isinstance(obj.get("sql"), str) and obj["sql"].strip():
                return obj["sql"], None
            if isinstance(obj.get("reply"), str) and obj["reply"].strip():
                return None, obj["reply"].strip()
    except ValueError:
        pass
    raise AuditQueryInvalid("invalid_sql_json")


class AuditInsightsAgent:
    name = "insights"
    tools: tuple[ToolSpec, ...] = INSIGHTS_TOOLS

    def __init__(self, api_key: Optional[str] = None, router: Optional[LLMRouter] = None) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY")
        self._router = router if router is not None else LLMRouter()

    @property
    def available(self) -> bool:
        return self._router.configured or bool(self._api_key and self._api_key.strip())

    def ask(self, question: str, org_id: int, *, db=None) -> AskAuditResult:
        """Translate a natural-language question into a safe read-only SQL query and summarize."""
        if not self._router.configured:
            raise AgentDisabled("insights_disabled")
        q = (question or "").strip()
        if not q:
            raise AgentInputRejected("empty_question")
        if _TIER1.scan(q):
            raise AgentInputRejected("input_contains_pii")

        try:
            sql_res = self._router.chat(
                [{"role": "system", "content": _SQL_SYSTEM_PROMPT}, {"role": "user", "content": q}],
                json_mode=True,
            )
        except LLMUnavailable as exc:
            raise AgentUnavailable(exc.code) from None

        raw_sql, direct_reply = _extract_sql_or_reply(sql_res.content)
        if direct_reply is not None:
            return AskAuditResult(
                answer=direct_reply,
                sql="",
                rows=[],
                provider=sql_res.provider,
                model=sql_res.model,
            )
        safe_sql, rows = execute_readonly_audit_sql(org_id, raw_sql or "", db=db)

        try:
            ans_res = self._router.chat([
                {"role": "system", "content": _ANSWER_SYSTEM_PROMPT},
                {"role": "user", "content": f"Question: {q}\nRows ({len(rows)}): {json.dumps(rows[:30])}"},
            ])
            answer = (ans_res.content or "").strip() or f"Returned {len(rows)} row(s)."
            provider, model = ans_res.provider, ans_res.model
        except LLMUnavailable:
            answer = f"Returned {len(rows)} row(s)."
            provider, model = sql_res.provider, sql_res.model

        return AskAuditResult(answer=answer, sql=safe_sql, rows=rows, provider=provider, model=model)

    def summarize(self, request: SummarizeWeekInput, org_id: Optional[int] = None, *, db=None) -> WeeklySummary:
        """Aggregate 7 days of metadata from `audit_events_v` + `anomaly_scores` and generate a risk summary."""
        if not self._router.configured:
            raise AgentDisabled("insights_disabled")
        if org_id is None:
            raise AgentInputRejected("org_context_required")

        start_dt = datetime.combine(request.week_start, time.min)
        end_dt = start_dt + timedelta(days=7)

        own = db is None
        session = get_session(init_db()) if own else db
        try:
            rows = session.execute(
                text(
                    "SELECT event_type, entity_types, entity_count, latency_ms "
                    "FROM audit_events_v WHERE org_id = :org_id AND timestamp >= :start AND timestamp < :end"
                ),
                {"org_id": org_id, "start": start_dt, "end": end_dt},
            ).fetchall()

            by_event: Counter[str] = Counter()
            by_entity: Counter[str] = Counter()
            total_entities = 0
            latencies: list[int] = []

            for etype, raw_types, ecount, lat in rows:
                by_event[str(etype)] += 1
                total_entities += int(ecount or 0)
                if lat is not None:
                    latencies.append(int(lat))
                tmap = json.loads(raw_types) if isinstance(raw_types, str) else (raw_types or {})
                for lbl, cnt in tmap.items():
                    by_entity[str(lbl).upper()] += int(cnt)

            anomalies = (
                session.query(AnomalyScore.reason_code)
                .filter(
                    AnomalyScore.org_id == org_id,
                    AnomalyScore.window_start >= start_dt,
                    AnomalyScore.window_start < end_dt,
                )
                .all()
            )
            anomaly_reasons = Counter(r.reason_code for r in anomalies)

            metrics: dict[str, Any] = {
                "week_start": request.week_start.isoformat(),
                "total_events": len(rows),
                "total_entities": total_entities,
                "fail_closed_events": by_event.get("fail_closed", 0),
                "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
                "by_event_type": dict(by_event),
                "top_entity_types": dict(by_entity.most_common(10)),
                "anomaly_count": len(anomalies),
                "anomaly_reasons": dict(anomaly_reasons),
            }

            try:
                res = self._router.chat([
                    {"role": "system", "content": _WEEKLY_SYSTEM_PROMPT},
                    {"role": "user", "content": f"Weekly metadata: {json.dumps(metrics)}"},
                ])
                narrative = (res.content or "").strip() or "No summary generated."
            except LLMUnavailable as exc:
                raise AgentUnavailable(exc.code) from None

            existing = (
                session.query(WeeklySummary)
                .filter(WeeklySummary.org_id == org_id, WeeklySummary.week_start == request.week_start)
                .first()
            )
            if existing is None:
                existing = WeeklySummary(
                    org_id=org_id,
                    week_start=request.week_start,
                    metrics=metrics,
                    narrative=narrative,
                )
                session.add(existing)
            else:
                existing.metrics = metrics
                existing.narrative = narrative
            session.commit()
            session.refresh(existing)
            return existing
        finally:
            if own:
                session.close()


__all__ = ["AskAuditResult", "AuditInsightsAgent"]
