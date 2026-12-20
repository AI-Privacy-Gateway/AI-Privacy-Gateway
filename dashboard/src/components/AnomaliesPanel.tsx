import { useEffect, useState } from "react";
import { api, type AnomalyItem } from "../api/client";
import { formatRelative } from "../lib/utils";
import { AlertTriangle, Radar } from "lucide-react";

const METHODS = [
  { value: "ensemble", label: "All methods (ensemble)" },
  { value: "mad", label: "Modified Z-Score (MAD)" },
  { value: "zscore", label: "Z-Score" },
  { value: "ewma", label: "EWMA drift" },
  { value: "jsd", label: "Entity mix (JSD)" },
  { value: "odd_hour", label: "Odd-hour activity" },
  { value: "iqr", label: "Tukey IQR (fail/latency)" },
];

const REASON_LABELS: Record<string, string> = {
  volume_spike_zscore: "Volume spike (Z-Score)",
  volume_spike_mad: "Volume spike (MAD)",
  volume_drift_ewma: "Volume drift (EWMA)",
  entity_mix_jsd: "Entity mix shift (JSD)",
  odd_hour_activity: "Odd-hour activity",
  fail_closed_spike: "Fail-closed spike (IQR)",
  latency_iqr_spike: "Latency tail spike (IQR)",
};

export function AnomaliesPanel() {
  const [enabled, setEnabled] = useState(false);
  const [items, setItems] = useState<AnomalyItem[]>([]);
  const [method, setMethod] = useState("ensemble");
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.insightsStatus()
      .then(async () => {
        setEnabled(true);
        const rows = await api.listAnomalies(20);
        setItems(rows);
      })
      .catch(() => setEnabled(false));
  }, []);

  if (!enabled) return null;

  const scan = async () => {
    setScanning(true);
    setError(null);
    try {
      await api.scanAnomalies(1, method);
      const rows = await api.listAnomalies(20);
      setItems(rows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Anomaly scan failed");
    } finally {
      setScanning(false);
    }
  };

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-[var(--border)] bg-[var(--subtle)]/40">
        <div className="flex items-center gap-2.5">
          <AlertTriangle className="h-4 w-4 text-amber-400" />
          <span className="text-[13px] font-medium text-[var(--ink)]">Audit Anomalies</span>
          <span className="text-[10.5px] mono px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 border border-amber-500/20">
            {items.length} recent
          </span>
        </div>

        <div className="flex items-center gap-2">
          <select
            className="input text-[12px] py-1.5"
            value={method}
            onChange={(e) => setMethod(e.target.value)}
            disabled={scanning}
          >
            {METHODS.map((m) => (
              <option key={m.value} value={m.value}>{m.label}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={scan}
            disabled={scanning}
            className="btn-secondary flex items-center gap-1.5 text-[12px]"
          >
            <Radar className={`h-3.5 w-3.5 ${scanning ? "animate-pulse" : ""}`} />
            <span>{scanning ? "Scanning…" : "Scan now"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="m-4 p-3 rounded border border-red-500/30 bg-red-500/10 text-[12.5px] text-red-400">
          {error}
        </div>
      )}

      {items.length === 0 ? (
        <div className="p-5 text-[12.5px] text-[var(--muted)]">
          No anomalies recorded yet. Click <strong>Scan now</strong> to score the latest hour against your 7-day baseline.
        </div>
      ) : (
        <div className="divide-y divide-[var(--border)] max-h-[280px] overflow-y-auto">
          {items.map((a) => (
            <div key={a.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-[12.5px]">
              <div className="flex items-center gap-2.5 min-w-0">
                <span className="text-[var(--ink)] font-medium">
                  {REASON_LABELS[a.reason_code] ?? a.reason_code}
                </span>
                <span className="mono text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--subtle)] text-[var(--muted)]">
                  {a.reason_code}
                </span>
              </div>
              <div className="flex items-center gap-3 mono text-[11.5px]">
                <span className="text-amber-400">score {a.score.toFixed(2)}</span>
                <span className="text-[var(--muted)]">{formatRelative(a.created_at)}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
