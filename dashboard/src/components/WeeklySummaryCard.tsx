import { useEffect, useState } from "react";
import { api, type WeeklySummary } from "../api/client";
import { ShieldAlert, RefreshCw } from "lucide-react";

function currentWeekMonday(): string {
  const now = new Date();
  const day = now.getUTCDay();
  const diff = (day === 0 ? -6 : 1 - day);
  const monday = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + diff));
  return monday.toISOString().slice(0, 10);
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

  return (
    <div className="card p-5 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-sky-400" />
          <span className="text-[13px] font-medium text-[var(--ink)]">Weekly Risk Summary</span>
          {summary && (
            <span className="text-[10.5px] mono text-[var(--muted)]">
              week of {summary.week_start}
            </span>
          )}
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

      {error && (
        <div className="p-3 rounded border border-red-500/30 bg-red-500/10 text-[12.5px] text-red-400">
          {error}
        </div>
      )}

      {summary ? (
        <div className="space-y-2.5">
          <p className="text-[13px] text-[var(--ink)] leading-relaxed">{summary.narrative}</p>
          <div className="flex flex-wrap gap-3 text-[11.5px] mono text-[var(--muted)] pt-1 border-t border-[var(--border)]">
            <span>events: <strong className="text-[var(--ink)]">{summary.metrics.total_events ?? 0}</strong></span>
            <span>entities: <strong className="text-[var(--ink)]">{summary.metrics.total_entities ?? 0}</strong></span>
            <span>fail_closed: <strong className="text-[var(--ink)]">{summary.metrics.fail_closed_events ?? 0}</strong></span>
            <span>anomalies: <strong className="text-[var(--ink)]">{summary.metrics.anomaly_count ?? 0}</strong></span>
          </div>
        </div>
      ) : (
        <p className="text-[12.5px] text-[var(--muted)]">
          No weekly summary generated yet. Click <strong>Generate</strong> to summarize this week&apos;s audit metadata and anomalies.
        </p>
      )}
    </div>
  );
}
