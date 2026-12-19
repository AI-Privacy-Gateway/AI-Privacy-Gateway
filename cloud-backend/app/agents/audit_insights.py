"""Audit insights agent (F5): "Ask your audit log" (text-to-SQL) and weekly summaries.

Metadata-only contract:
  * Never receives prompt text or `conversation_id`.
  * Text-to-SQL only sees the `audit_events_v` schema and runs through `execute_readonly_audit_sql`,
    which enforces single-SELECT, table/column whitelisting, LIMIT <= 100, and tenant-locked `org_id`.
  * `summarize()` stays stubbed until Task 3 (Weekly Risk Summary).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Optional

from app.llm import LLMRouter, LLMUnavailable
from app.services.audit_query import AuditQueryInvalid, execute_readonly_audit_sql
from dlp_core.tier1 import Tier1Engine

from .copilot import AgentDisabled, AgentInputRejected, AgentNotImplemented, AgentUnavailable
from .tools import INSIGHTS_TOOLS, SummarizeWeekInput, ToolSpec

_TIER1 = Tier1Engine()

_SQL_SYSTEM_PROMPT = (
    "You translate an admin's question about DLP audit metadata into ONE read-only SQLite SELECT query.\n"
    "Allowed view: ONLY `audit_events_v` with columns:\n"
    "  id (INT), org_id (INT), endpoint_id (INT), event_type (TEXT: mask|detect|file|fail_closed|demask),\n"
    "  entity_types (JSON text, e.g. '{\"PERSON\": 2}'), entity_count (INT), latency_ms (INT), timestamp (DATETIME).\n"
    "Rules:\n"
    "1. Return ONLY a JSON object: {\"sql\": \"SELECT ... FROM audit_events_v ... LIMIT 50\"}.\n"
    "2. Use ONLY SELECT over `audit_events_v`. Never use UNION, comments, subqueries on other tables, or writes.\n"
    "3. Prefer aggregate queries (COUNT, SUM, AVG, MAX, GROUP BY) over raw rows.\n"
    "4. Always include LIMIT <= 100."
)

_ANSWER_SYSTEM_PROMPT = (
    "You summarize DLP audit metadata query results concisely in 1-3 sentences. "
    "Mention only aggregate counts, event types, latency, or device IDs present in the rows."
)


@dataclass(frozen=True)
class AskAuditResult:
    answer: str
    sql: str
    rows: list[dict[str, Any]]
    provider: str
    model: str


def _extract_sql(raw: Optional[str]) -> str:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = txt.strip("`").lstrip("json").strip()
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict) and isinstance(obj.get("sql"), str):
            return obj["sql"]
    except ValueError:
        pass
    raise AuditQueryInvalid("invalid_sql_json")


class AuditInsightsAgent:
    name = "insights"
    tools: tuple[ToolSpec, ...] = INSIGHTS_TOOLS
    unavailable_reason = "InsightsNotImplemented"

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

        raw_sql = _extract_sql(sql_res.content)
        safe_sql, rows = execute_readonly_audit_sql(org_id, raw_sql, db=db)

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

    def summarize(self, request: SummarizeWeekInput) -> None:
        """Task 3 replaces this with the weekly risk summary."""
        if not self.available:
            raise AgentDisabled("insights_disabled")
        raise AgentNotImplemented(self.unavailable_reason)


__all__ = ["AskAuditResult", "AuditInsightsAgent"]
