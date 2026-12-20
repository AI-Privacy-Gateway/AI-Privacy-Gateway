"""Audit insights routes (F5) — mounted only when CLOUD_INSIGHTS_ENABLED is on.

All routes require the admin API key and filter by the key's organization. They expose stored
metadata only: anomaly scores, weekly summaries, and aggregate query results. There is no route
that returns an audit event's content, and `audit_events_v` omits `conversation_id`.

The scaffold returns stored rows (empty until F5 writes them) and reports 503 for operations
that need the not-yet-implemented agent or query service.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.agents import AgentInputRejected, AgentUnavailable, AuditInsightsAgent, SummarizeWeekInput
from app.auth import require_org
from app.db import AnomalyScore, Organization, WeeklySummary, get_db, log_admin_action
from app.llm import LLMRouter, providers_from_env
from app.services.anomaly import AnomalyUnavailable, detect_anomalies
from app.services.audit_query import AuditQuery, AuditQueryInvalid, AuditQueryUnavailable, query_audit_metadata
from app.timeutils import utc_z, utcnow

router = APIRouter(prefix="/api/insights", tags=["insights"])

_router_sig: Optional[tuple] = None
_router_inst: Optional[LLMRouter] = None


def get_insights_router() -> LLMRouter:
    global _router_sig, _router_inst
    provs = providers_from_env()
    sig = tuple((p.name, p.api_key, p.model) for p in provs)
    if _router_inst is None or sig != _router_sig:
        _router_inst = LLMRouter(provs)
        _router_sig = sig
    return _router_inst


class AgentStatus(BaseModel):
    feature: str
    enabled: bool
    available: bool
    implemented: bool
    reason: Optional[str]
    tools: list[str]


class WeeklySummaryResponse(BaseModel):
    id: int
    org_id: int
    week_start: date
    metrics: dict
    narrative: Optional[str]
    created_at: datetime

    @field_serializer("created_at")
    def _utc(self, value: datetime) -> str:
        return utc_z(value)


class AnomalyResponse(BaseModel):
    id: int
    org_id: int
    window_start: datetime
    window_end: datetime
    score: float
    reason_code: str
    created_at: datetime

    @field_serializer("window_start", "window_end", "created_at")
    def _utc(self, value: datetime) -> str:
        return utc_z(value)


class AuditBucketResponse(BaseModel):
    event_type: str
    events: int
    entities: int
    p95_latency_ms: Optional[int] = None
    window_start: Optional[datetime] = None


class AuditQueryRequest(BaseModel):
    """Bounded filters for the aggregate query. No free-form SQL or text field."""

    model_config = ConfigDict(extra="forbid")
    hours: int = Field(24, ge=1, le=720)
    event_type: Optional[str] = Field(None, pattern=r"^[a-z][a-z0-9_]{0,31}$")
    entity_type: Optional[str] = Field(None, pattern=r"^[A-Z][A-Z0-9_]{0,63}$")


def _status() -> AgentStatus:
    agent = AuditInsightsAgent(router=get_insights_router())
    reason = None if agent.available else "missing_api_key"
    return AgentStatus(
        feature="insights",
        enabled=True,
        available=agent.available,
        implemented=True,
        reason=reason,
        tools=[tool.name for tool in agent.tools],
    )


@router.get("/status", response_model=AgentStatus)
def insights_status(org: Organization = Depends(require_org)):
    """Report whether the insights agent is configured. Never returns the API key."""
    return _status()


@router.get("/weekly", response_model=list[WeeklySummaryResponse])
def list_weekly(limit: int = Query(52, ge=1, le=520),
                org: Organization = Depends(require_org), db=Depends(get_db)):
    """List this organization's stored weekly summaries, newest first."""
    return (db.query(WeeklySummary)
            .filter(WeeklySummary.org_id == org.id)
            .order_by(WeeklySummary.week_start.desc())
            .limit(limit)
            .all())


@router.get("/anomalies", response_model=list[AnomalyResponse])
def list_anomalies(limit: int = Query(100, ge=1, le=1000),
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """List this organization's stored anomaly scores, newest window first."""
    return (db.query(AnomalyScore)
            .filter(AnomalyScore.org_id == org.id)
            .order_by(AnomalyScore.window_start.desc())
            .limit(limit)
            .all())


class AnomalyScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hours: int = Field(1, ge=1, le=168)
    method: Literal["ensemble", "zscore", "mad", "ewma", "jsd", "odd_hour", "iqr"] = "ensemble"


@router.post("/anomalies/scan", response_model=list[AnomalyResponse])
def scan_anomalies(body: AnomalyScanRequest,
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """Score audit metadata for the recent window and persist any detected anomalies."""
    end = utcnow()
    start = end - timedelta(hours=body.hours)
    try:
        found = detect_anomalies(org.id, start, end, db=db, method=body.method, persist=True)
    except AnomalyUnavailable as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    log_admin_action(db, org, "insights.anomaly_scan", f"method={body.method} hours={body.hours} found={len(found)}")
    db.commit()
    if not found:
        return []
    return (db.query(AnomalyScore)
            .filter(AnomalyScore.org_id == org.id, AnomalyScore.window_start == start)
            .order_by(AnomalyScore.id.desc())
            .all())


@router.post("/query", response_model=list[AuditBucketResponse])
def query_metadata(body: AuditQueryRequest,
                   org: Organization = Depends(require_org), db=Depends(get_db)):
    """Run a bounded aggregate query over `audit_events_v` (F5)."""
    query = AuditQuery(hours=body.hours, event_type=body.event_type,
                       entity_type=body.entity_type)
    try:
        return query_audit_metadata(org.id, query, db=db)
    except AuditQueryUnavailable as exc:
        raise HTTPException(status_code=503,
                            detail=f"audit query unavailable: {exc.args[0]}") from None


class AskAuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=2, max_length=500)


class AskAuditResponse(BaseModel):
    answer: str
    sql: str
    rows: list[dict]
    provider: str
    model: str


@router.post("/ask", response_model=AskAuditResponse)
def ask_audit_log(body: AskAuditRequest, org: Organization = Depends(require_org), db=Depends(get_db)):
    """Ask a natural-language question over `audit_events_v` (read-only text-to-SQL)."""
    agent = AuditInsightsAgent(router=get_insights_router())
    try:
        res = agent.ask(body.question, org.id, db=db)
    except (AgentInputRejected, AuditQueryInvalid) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except AgentUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"insights unavailable: {exc.args[0]}") from None
    log_admin_action(db, org, "insights.ask", f"provider={res.provider} rows={len(res.rows)}")
    db.commit()
    return AskAuditResponse(
        answer=res.answer,
        sql=res.sql,
        rows=res.rows,
        provider=res.provider,
        model=res.model,
    )


@router.post("/summarize", response_model=WeeklySummaryResponse)
def summarize_week(body: SummarizeWeekInput, org: Organization = Depends(require_org), db=Depends(get_db)):
    """Generate and persist a metadata-only weekly risk summary for the caller's org."""
    agent = AuditInsightsAgent(router=get_insights_router())
    try:
        summary = agent.summarize(body, org.id, db=db)
    except AgentInputRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except AgentUnavailable as exc:
        raise HTTPException(status_code=503,
                            detail=f"insights unavailable: {exc.args[0]}") from None
    log_admin_action(db, org, "insights.summarize", f"week={body.week_start}")
    db.commit()
    return summary


__all__ = ["router"]
