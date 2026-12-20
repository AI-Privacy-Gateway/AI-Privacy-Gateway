import { Fragment, useEffect, useState } from "react";
import { api, type WeeklySummary } from "../api/client";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  Clock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

function currentWeekMonday(): string {
  const now = new Date();
  const day = now.getUTCDay();
  const diff = day === 0 ? -6 : 1 - day;
  const monday = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + diff));
  return monday.toISOString().slice(0, 10);
}

/** Render inline **bold** segments safely without raw markdown asterisks. */
function renderNarrative(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-semibold text-[var(--ink)]">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    )
  );
}

export function WeeklySummaryCard() {
  const [enabled, setEnabled] = useState(false);
  const [summary, setSummary] = useState<WeeklySummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.insightsStatus()
      .then(async () => {
        setEnabled(true);
        const list = await api.listWeeklySummaries(1);
        if (list.length > 0) setSummary(list[0]);
      })
      .catch(() => setEnabled(false));
  }, []);

  if (!enabled) return null;

  const generate = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.summarizeWeek(currentWeekMonday());
      setSummary(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to generate weekly summary");
    } finally {
      setLoading(false);
    }
  };

  const events = summary?.metrics.total_events ?? 0;
  const entities = summary?.metrics.total_entities ?? 0;
  const failClosed = summary?.metrics.fail_closed_events ?? 0;
  const anomalies = summary?.metrics.anomaly_count ?? 0;
  const avgLat = summary?.metrics.avg_latency_ms;
  const topEntities = Object.entries(summary?.metrics.top_entity_types ?? {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);

  const elevated = anomalies > 0 || failClosed > 0;

  return (
    <div className="card overflow-hidden">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-4 border-b border-[var(--border)] bg-[var(--subtle)]/40">
        <div className="flex items-center gap-3 flex-wrap">
          <div className="h-8 w-8 rounded-lg flex items-center justify-center bg-sky-500/10 border border-sky-500/20">
            <ShieldAlert className="h-4 w-4 text-sky-400" />
          </div>
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h2 className="text-[14px] font-semibold text-[var(--ink)]">Weekly Risk Summary</h2>
              {summary && (
                <span
                  className={`text-[10px] mono uppercase tracking-wider px-2 py-0.5 rounded border ${
                    elevated
                      ? "bg-amber-500/10 text-amber-400 border-amber-500/25"
                      : "bg-emerald-500/10 text-emerald-400 border-emerald-500/25"
                  }`}
                >
                  {elevated ? "Elevated Risk" : "Normal Posture"}
                </span>
              )}
            </div>
            {summary && (
              <div className="flex items-center gap-2 text-[11px] mono text-[var(--muted)] mt-0.5">
                <span>Week of {summary.week_start}</span>
                {avgLat != null && (
                  <>
                    <span>·</span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" />
                      {avgLat} ms avg
                    </span>
                  </>
                )}
              </div>
            )}
          </div>
        </div>

        <button
          type="button"
          onClick={generate}
          disabled={loading}
          className="btn-secondary flex items-center gap-1.5 text-[12px]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>{loading ? "Generating…" : summary ? "Refresh" : "Generate"}</span>
        </button>
      </div>

      {/* Body */}
      <div className="p-6 space-y-5">
        {error && (
          <div className="p-3 rounded-lg border border-red-500/30 bg-red-500/10 text-[12.5px] text-red-400">
            {error}
          </div>
        )}

        {summary ? (
          <>
            <p className="text-[13.5px] text-[var(--body)] leading-relaxed">
              {renderNarrative(summary.narrative || "")}
            </p>

            {/* 4-column metric tiles */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="rounded-lg border border-[var(--border)] bg-[var(--subtle)]/30 p-3.5">
                <div className="flex items-center justify-between text-[10.5px] mono uppercase tracking-wider text-[var(--muted)]">
                  <span>Events</span>
                  <Activity className="h-3.5 w-3.5" />
                </div>
                <div className="mt-1.5 text-[22px] font-semibold serif text-[var(--ink)]">
                  {events}
                </div>
              </div>

              <div className="rounded-lg border border-[var(--border)] bg-[var(--subtle)]/30 p-3.5">
                <div className="flex items-center justify-between text-[10.5px] mono uppercase tracking-wider text-[var(--muted)]">
                  <span>Entities</span>
                  <ShieldCheck className="h-3.5 w-3.5 text-sky-400" />
                </div>
                <div className="mt-1.5 text-[22px] font-semibold serif text-[var(--ink)]">
                  {entities}
                </div>
              </div>

              <div className="rounded-lg border border-[var(--border)] bg-[var(--subtle)]/30 p-3.5">
                <div className="flex items-center justify-between text-[10.5px] mono uppercase tracking-wider text-[var(--muted)]">
                  <span>Fail-Closed</span>
                  <AlertOctagon className={`h-3.5 w-3.5 ${failClosed > 0 ? "text-red-400" : "text-[var(--muted)]"}`} />
                </div>
                <div className={`mt-1.5 text-[22px] font-semibold serif ${failClosed > 0 ? "text-red-400" : "text-[var(--ink)]"}`}>
                  {failClosed}
                </div>
              </div>

              <div className="rounded-lg border border-[var(--border)] bg-[var(--subtle)]/30 p-3.5">
                <div className="flex items-center justify-between text-[10.5px] mono uppercase tracking-wider text-[var(--muted)]">
                  <span>Anomalies</span>
                  <AlertTriangle className={`h-3.5 w-3.5 ${anomalies > 0 ? "text-amber-400" : "text-[var(--muted)]"}`} />
                </div>
                <div className={`mt-1.5 text-[22px] font-semibold serif ${anomalies > 0 ? "text-amber-400" : "text-[var(--ink)]"}`}>
                  {anomalies}
                </div>
              </div>
            </div>

            {topEntities.length > 0 && (
              <div className="flex items-center gap-2 flex-wrap pt-1">
                <span className="text-[10.5px] mono uppercase tracking-wider text-[var(--muted)]">
                  Top entities:
                </span>
                {topEntities.map(([label, count]) => (
                  <span
                    key={label}
                    className="text-[11px] mono px-2 py-0.5 rounded border border-[var(--border)] bg-[var(--subtle)]/40 text-[var(--ink)]"
                  >
                    {label} · <span className="text-[var(--muted)]">{count}</span>
                  </span>
                ))}
              </div>
            )}
          </>
        ) : (
          <p className="text-[13px] text-[var(--muted)]">
            No weekly summary generated yet. Click <strong>Generate</strong> to summarize this week&apos;s audit metadata and anomalies.
          </p>
        )}
      </div>
    </div>
  );
}
