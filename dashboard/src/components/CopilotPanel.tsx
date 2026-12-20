import { useEffect, useState } from "react";
import {
  api,
  type CopilotChatResponse,
  type CopilotProposal,
  type CopilotStatus,
} from "../api/client";
import { Check, ChevronDown, ChevronUp, Sparkles, X, AlertTriangle } from "lucide-react";

interface Props {
  onApproved: () => Promise<void> | void;
}

function formatWarning(code: string): string {
  const [kind, label] = code.split(":", 2);
  switch (kind) {
    case "exposes":
      return `${label ?? "Label"} is high/critical risk and would be exposed (kept) if approved.`;
    case "no_cases_for_label":
      return `No synthetic eval cases exist for ${label ?? "this label"}; impact is unmeasured.`;
    case "no_op":
      return `${label ?? "Label"} already uses this action (no-op).`;
    case "value_dependent_label":
      return `${label ?? "IP label"} routing depends on public/private IP value at runtime.`;
    case "unmeasured_static_eval":
      return `Impact for ${label ?? "this rule"} is unmeasured by static eval cases; affects matching live traffic.`;
    default:
      return code;
  }
}

export function CopilotPanel({ onApproved }: Props) {
  const [status, setStatus] = useState<CopilotStatus | null>(null);
  const [open, setOpen] = useState(true);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [actingId, setActingId] = useState<number | null>(null);
  const [reply, setReply] = useState<CopilotChatResponse | null>(null);
  const [pending, setPending] = useState<CopilotProposal[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadState = async () => {
    try {
      const s = await api.copilotStatus();
      setStatus(s);
      const all = await api.copilotProposals(10);
      setPending(all.filter((p) => p.status === "proposed"));
    } catch {
      // 404 when CLOUD_COPILOT_ENABLED is off -> keep panel hidden
      setStatus(null);
    }
  };

  useEffect(() => {
    loadState();
  }, []);

  if (!status || !status.enabled) return null;

  const send = async () => {
    const msg = input.trim();
    if (!msg || sending) return;
    setSending(true);
    setError(null);
    try {
      const res = await api.copilotChat(msg);
      setReply(res);
      setInput("");
      if (res.proposal) {
        setPending((prev) => [res.proposal!, ...prev.filter((p) => p.id !== res.proposal!.id)]);
      }
      const s = await api.copilotStatus();
      setStatus(s);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Copilot request failed");
    } finally {
      setSending(false);
    }
  };

  const handleDecision = async (id: number, decision: "approve" | "reject") => {
    setActingId(id);
    setError(null);
    try {
      if (decision === "approve") {
        await api.approveProposal(id);
        await onApproved();
      } else {
        await api.rejectProposal(id);
      }
      setPending((prev) => prev.filter((p) => p.id !== id));
      if (reply?.proposal?.id === id) {
        setReply(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : `Failed to ${decision} proposal`);
    } finally {
      setActingId(null);
    }
  };

  const activeProvider = status.providers.find((p) => p.available);

  return (
    <div className="card overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between px-5 py-3.5 bg-[var(--subtle)]/50 hover:bg-[var(--subtle)] transition-colors text-left"
      >
        <div className="flex items-center gap-2.5">
          <Sparkles className="h-4 w-4 text-sky-400" />
          <span className="text-[13px] font-medium text-[var(--ink)]">Policy Copilot</span>
          {activeProvider ? (
            <span className="text-[10.5px] mono px-2 py-0.5 rounded bg-sky-500/10 text-sky-400 border border-sky-500/20">
              {activeProvider.provider} · {activeProvider.model}
            </span>
          ) : (
            <span className="text-[10.5px] mono px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 border border-amber-500/20">
              no provider ready
            </span>
          )}
          {pending.length > 0 && (
            <span className="text-[10.5px] mono px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400">
              {pending.length} pending
            </span>
          )}
        </div>
        {open ? <ChevronUp className="h-4 w-4 text-[var(--muted)]" /> : <ChevronDown className="h-4 w-4 text-[var(--muted)]" />}
      </button>

      {open && (
        <div className="p-5 space-y-4 border-t border-[var(--border)]">
          {!status.available && (
            <p className="text-[12.5px] text-amber-400">
              Configure <code>GROQ_API_KEY</code>, <code>GEMINI_API_KEY</code>, or{" "}
              <code>OPENROUTER_API_KEY</code> on the cloud backend to enable chat.
            </p>
          )}

          <div className="flex flex-col sm:flex-row gap-2.5">
            <input
              className="input flex-1"
              placeholder='Ask Copilot, e.g. "Redact all URLs" or "Add deny term \"Project Falcon\""'
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && send()}
              disabled={!status.available || sending}
            />
            <button
              className="btn-primary flex-shrink-0"
              onClick={send}
              disabled={!status.available || sending || !input.trim()}
            >
              {sending ? "Thinking…" : "Ask Copilot"}
            </button>
          </div>

          {error && (
            <div className="p-3 rounded border border-red-500/30 bg-red-500/10 text-[12.5px] text-red-400">
              {error}
            </div>
          )}

          {reply && (
            <div className="p-3.5 rounded border border-[var(--border)] bg-[var(--subtle)]/30 space-y-1.5">
              <div className="flex items-center justify-between text-[10.5px] mono text-[var(--muted)]">
                <span>COPILOT REPLY</span>
                <span>{reply.provider} · {reply.model}</span>
              </div>
              <p className="text-[13px] text-[var(--ink)] whitespace-pre-wrap">{reply.reply}</p>
            </div>
          )}

          {pending.map((p) => (
            <div key={p.id} className="p-4 rounded border border-[var(--border)] bg-[var(--subtle)]/40 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="eyebrow">Proposal #{p.id} · awaiting approval</span>
                {p.provider && (
                  <span className="text-[10.5px] mono text-[var(--muted)]">via {p.provider}</span>
                )}
              </div>

              {p.deny_terms ? (
                <div className="text-[13px] text-[var(--ink)]">
                  Deny terms ({p.deny_terms.operation}):{" "}
                  <span className="mono">{p.deny_terms.terms.join(", ")}</span>
                </div>
              ) : p.internal_domains ? (
                <div className="text-[13px] text-[var(--ink)]">
                  Internal domains ({p.internal_domains.operation}):{" "}
                  <span className="mono">{p.internal_domains.domains.join(", ")}</span>
                </div>
              ) : p.semantic_label ? (
                <div className="text-[13px] text-[var(--ink)] space-y-1">
                  <div>
                    Semantic AI label ({p.semantic_label.operation}):{" "}
                    <span className="mono font-medium">{p.semantic_label.label}</span>
                    {p.semantic_label.action && (
                      <span className="ml-2 mono text-sky-400">→ {p.semantic_label.action}</span>
                    )}
                  </div>
                  <div className="text-[12px] text-[var(--muted)]">
                    GLiNER2 description: “{p.semantic_label.description}”
                  </div>
                </div>
              ) : (
                <div className="space-y-1.5">
                  {p.changes.map((c) => (
                    <div key={c.entity_type} className="flex items-center gap-2 text-[12.5px] mono">
                      <span className="text-[var(--ink)] font-medium">{c.entity_type}</span>
                      <span className="text-[var(--muted)]">{c.current_action ?? "(new)"}</span>
                      <span className="text-[var(--muted)]">→</span>
                      <span className="text-sky-400 font-medium">{c.proposed_action}</span>
                    </div>
                  ))}
                </div>
              )}

              {p.simulation && (
                <div className="text-[12px] text-[var(--muted)] space-y-1.5 pt-1 border-t border-[var(--border)]">
                  <div>
                    Simulation ({p.simulation.cases} synthetic cases):{" "}
                    <strong className="text-[var(--ink)]">{p.simulation.changed}</strong> changed
                    {" · "}redacted +{p.simulation.newly_redacted}
                    {" · "}faked +{p.simulation.newly_faked}
                    {" · "}kept +{p.simulation.newly_kept}
                    {" · "}blocked +{p.simulation.newly_blocked}
                  </div>
                  {p.simulation.warnings.length > 0 && (
                    <div className="flex items-start gap-1.5 text-amber-400">
                      <AlertTriangle className="h-3.5 w-3.5 flex-shrink-0 mt-0.5" />
                      <span className="text-[11px] leading-snug">
                        {p.simulation.warnings.map(formatWarning).join(" ")}
                      </span>
                    </div>
                  )}
                </div>
              )}

              <div className="flex items-center gap-2 pt-1">
                <button
                  className="btn-primary flex items-center gap-1.5 text-[12px]"
                  disabled={actingId === p.id}
                  onClick={() => handleDecision(p.id, "approve")}
                >
                  <Check className="h-3.5 w-3.5" />
                  <span>{actingId === p.id ? "Applying…" : "Approve"}</span>
                </button>
                <button
                  className="btn-secondary flex items-center gap-1.5 text-[12px]"
                  disabled={actingId === p.id}
                  onClick={() => handleDecision(p.id, "reject")}
                >
                  <X className="h-3.5 w-3.5" />
                  <span>Reject</span>
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
