import { useEffect, useState } from "react";
import { api, type AskAuditResponse } from "../api/client";
import { Search } from "lucide-react";

export function AskAuditPanel() {
  const [enabled, setEnabled] = useState(false);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AskAuditResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.insightsStatus().then(() => setEnabled(true)).catch(() => setEnabled(false));
  }, []);

  if (!enabled) return null;

  const ask = async () => {
    const q = question.trim();
    if (!q || loading) return;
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

  return (
    <div className="card p-5 space-y-3">
      <div className="flex items-center gap-2">
        <Search className="h-4 w-4 text-sky-400" />
        <span className="text-[13px] font-medium text-[var(--ink)]">Ask your audit log</span>
        <span className="text-[10.5px] mono text-[var(--muted)]">read-only · metadata only</span>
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
        <button className="btn-primary flex-shrink-0" onClick={ask} disabled={loading || !question.trim()}>
          {loading ? "Querying…" : "Ask"}
        </button>
      </div>

      {error && (
        <div className="p-3 rounded border border-red-500/30 bg-red-500/10 text-[12.5px] text-red-400">
          {error}
        </div>
      )}

      {result && (
        <div className="p-3.5 rounded border border-[var(--border)] bg-[var(--subtle)]/30 space-y-2">
          <div className="flex items-center justify-between text-[10.5px] mono text-[var(--muted)]">
            <span>INSIGHTS ANSWER</span>
            <span>{result.provider} · {result.model}</span>
          </div>
          <p className="text-[13px] text-[var(--ink)]">{result.answer}</p>
          <pre className="text-[11px] mono text-[var(--muted)] overflow-x-auto">{result.sql}</pre>
          {result.rows.length > 0 && (
            <pre className="text-[11px] mono text-[var(--body)] overflow-x-auto max-h-40">
              {JSON.stringify(result.rows, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
