# Audit Insights (F5) — Design, Methods & Security

## Overview

**Audit Insights** (`CLOUD_INSIGHTS_ENABLED=1`) gives organization admins three metadata-only capabilities over `audit_events_v` and `anomaly_scores`:

1. **Multi-Method Anomaly Detection (`app/services/anomaly.py`, `POST /api/insights/anomalies/scan`):**
   - Scores per-device (`endpoint_id`) activity against a 7-day rolling baseline (`168` hours):
     - `volume_spike_zscore` — Standard Z-Score on hourly volume ($z > 3$).
     - `volume_spike_mad` — Modified Z-Score (Median + MAD, threshold `3.5`); resists outlier swamping.
     - `volume_drift_ewma` — EWMA control chart for gradual behavioral drift.
     - `entity_mix_jsd` — Jensen-Shannon Divergence ($[0, 1]$) on `entity_types` mix (handles unseen labels cleanly).
     - `odd_hour_activity` — Per-device empirical 24h profile (falls back to `00:00–05:00` UTC).
     - `fail_closed_spike` & `latency_iqr_spike` — Non-parametric Tukey IQR upper fence ($Q_3 + 1.5 \cdot \text{IQR}$).

2. **Ask Your Audit Log (`app/services/audit_query.py`, `POST /api/insights/ask` & `POST /api/insights/query`):**
   - Uses `LLMRouter` (Groq → Gemini → OpenRouter) to translate plain-English questions into a single read-only `SELECT` over `audit_events_v` (which omits `conversation_id`).
   - Enforces a strict security whitelist: rejects writes/DDL/PRAGMA, `UNION`, comments, multi-statements, `conversation_id`, and any table other than `audit_events_v`, clamps `LIMIT <= 100`, and locks `org_id` via a bound subquery.
   - Dashboard panel: **Ask your audit log** on `http://localhost:5173/audit`.

3. **Weekly Risk Summary (`app/agents/audit_insights.py`, `POST /api/insights/summarize` & `GET /api/insights/weekly`):**
   - Aggregates 7-day counts, top entity types, `fail_closed` totals, average latency, and anomaly counts, generates an executive narrative via `LLMRouter`, and upserts `weekly_summaries`.
   - Dashboard card: **Weekly Risk Summary** on `http://localhost:5173/` (`Overview.tsx`).

## Running Locally (PowerShell)

```powershell
cd E:\My-Github\AI_Privacy_Gateway\AI_Privacy_Gateway_new-repo\cloud-backend
$env:CLOUD_ADMIN_API_KEY    = "demo-admin-key-at-least-24-chars"
$env:CLOUD_ENROLL_KEY       = "demo-enroll-key-at-least-24-chars"
$env:CLOUD_COPILOT_ENABLED  = "1"
$env:CLOUD_INSIGHTS_ENABLED = "1"
$env:GROQ_API_KEY           = "<your-groq-key>"
$env:GEMINI_API_KEY         = "<your-gemini-key>"
$env:OPENROUTER_API_KEY     = "<your-openrouter-key>"
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```
