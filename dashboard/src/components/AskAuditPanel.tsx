import { useEffect, useState } from "react";
import { api, type AskAuditResponse } from "../api/client";
import { ChevronDown, ChevronUp, Code2, Search, Sparkles } from "lucide-react";

const SAMPLE_QUESTIONS = [
  "How many API_KEY detected?",
  "Events by type in last 24h",
  "Average latency by event type",
  "Any fail_closed events today?",
];

export function AskAuditPanel() {
  const [enabled, setEnabled] = useState(false);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AskAuditResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showTechnical, setShowTechnical] = useState(false);

  useEffect(() => {
    api.insightsStatus().then(() => setEnabled(true)).catch(() => setEnabled(false));
  }, []);

  if (!enabled) return null;

  const ask = async (overrideQuestion?: string) => {
    const q = (overrideQuestion ?? question).trim();
    if (!q || loading) return;
    if (overrideQuestion) setQuestion(overrideQuestion);
    setLoading(true);
    setError(null);
    try {
      const res = await api.askAuditLog(q);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Query failed");
    } finally {
      setLoading(false);
    }
  };

  const columns =
    result && result.rows.length > 0 ? Object.keys(result.rows[0]) : [];

  return (
    <div className="card p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-lg bg-sky-500/10 border border-sky-500/20 flex items-center justify-center">
            <Search className="h-4 w-4 text-sky-400" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-[13.5px] font-semibold text-[var(--ink)]">Ask your audit log</span>
              <span className="text-[10px] mono uppercase tracking-wider px-2 py-0.5 rounded-full border border-emerald-500/25 bg-emerald-500/10 text-emerald-400">
                read-only · metadata only
              </span>
            </div>
            <p className="text-[11.5px] text-[var(--muted)]">
              Ask natural-language questions about entity counts, event types, and latency.
            </p>
          </div>
        </div>
      </div>

      <div className="flex flex-col sm:flex-row gap-2.5">
        <input
          className="input flex-1"
          placeholder='e.g. "How many mask and fail_closed events happened today?"'
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && ask()}
          disabled={loading}
        />
        <button className="btn-primary flex items-center justify-center gap-1.5 flex-shrink-0" onClick={() => ask()} disabled={loading || !question.trim()}>
          <Sparkles className="h-3.5 w-3.5" />
          <span>{loading ? "Querying…" : "Ask"}</span>
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[10.5px] mono text-[var(--muted)] mr-1">Try:</span>
        {SAMPLE_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            disabled={loading}
            onClick={() => ask(q)}
            className="text-[11px] px-2.5 py-1 rounded-full border border-[var(--border)] bg-[var(--subtle)]/40 text-[var(--muted)] hover:text-[var(--ink)] hover:border-sky-500/40 transition-colors"
          >
            {q}
          </button>
        ))}
      </div>

      {error && (
        <div className="p-3 rounded-lg border border-red-500/30 bg-red-500/10 text-[12.5px] text-red-400">
          {error}
        </div>
      )}

      {result && (
        <div className="rounded-lg border border-[var(--border)] bg-[var(--subtle)]/25 p-4 space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="text-[10.5px] mono uppercase tracking-wider text-sky-400 font-semibold">
                Insights Answer
              </span>
              <span className="text-[10.5px] mono px-2 py-0.5 rounded bg-[var(--subtle)] border border-[var(--border)] text-[var(--muted)]">
                {result.provider} · {result.model}
              </span>
            </div>
            {result.sql && (
              <button
                type="button"
                onClick={() => setShowTechnical((v) => !v)}
                className="flex items-center gap-1 text-[11px] mono text-[var(--muted)] hover:text-[var(--ink)] transition-colors"
              >
                <Code2 className="h-3.5 w-3.5" />
                <span>{showTechnical ? "Hide SQL" : "View SQL"}</span>
                {showTechnical ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
            )}
          </div>

          <p className="text-[13.5px] leading-relaxed text-[var(--ink)]">{result.answer}</p>

          {result.rows.length > 0 && (
            <div className="overflow-auto max-h-64 rounded-lg border border-[var(--border)] bg-[var(--bg)]/60">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-[var(--border)] bg-[var(--subtle)]/40">
                    {columns.map((col) => (
                      <th
                        key={col}
                        className="px-3 py-2 text-[10.5px] mono uppercase tracking-wider text-[var(--muted)] font-medium"
                      >
                        {col.replace(/_/g, " ")}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {result.rows.map((row, idx) => (
                    <tr key={idx} className="hover:bg-[var(--subtle)]/20">
                      {columns.map((col) => {
                        const val = row[col];
                        const display =
                          val === null || val === undefined
                            ? "—"
                            : typeof val === "object"
                              ? JSON.stringify(val)
                              : String(val);
                        return (
                          <td key={col} className="px-3 py-2 text-[12.5px] mono text-[var(--ink)]">
                            {display}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {showTechnical && (
            <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)]/80 p-3 space-y-1.5">
              <div className="text-[10px] mono uppercase tracking-wider text-[var(--muted)]">
                Executed Read-Only SQL
              </div>
              <pre className="text-[11px] mono text-sky-300/90 overflow-x-auto whitespace-pre-wrap">
                {result.sql}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
