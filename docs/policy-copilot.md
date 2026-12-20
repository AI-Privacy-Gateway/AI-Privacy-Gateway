# Policy Copilot (F4) — Design & Configuration

## Overview

The Policy Copilot lets organization admins describe policy or deny-term changes in plain language on `http://localhost:5173/policies`, simulates their impact on synthetic cases, and queues a proposal for explicit **Approve / Reject** review.

**Trust Boundary & Privacy Guarantees**
- **Two-tier trust boundary:**
  - **`cloud-backend` (Trusted Control Plane):** Stores org-scoped policies, `deny_terms`, `tenant_domains`, and `custom_labels` so it can distribute them to enrolled `local-backend` devices. End-user prompts, file contents, vault mappings, and `conversation_id` are never sent to or stored in `cloud-backend`.
  - **External LLM Providers (Untrusted Third Parties):** Groq, Gemini, and OpenRouter never receive raw `deny_terms`, `tenant_domains`, non-canonical custom policy labels, Tier 1 PII/secrets, or unquoted confidential business terms.
- **Centralized outbound validation:** `LLMRouter.chat()` runs `_validate_outbound_payload()` before **every** external HTTP request (initial turn, assistant messages, tool arguments, and tool outputs) and blocks (`LLMOutboundBlocked`) if any PII, org term/domain, or custom label appears.
- **Custom label aliasing:** Non-canonical policy labels (not in `ROUTING_TABLE`) are aliased to opaque `CUSTOM_LABEL_N` identifiers inside tool outputs (`get_active_policy`, `simulate_policy`) and resolved locally.
- **Deny-term & hostname scrubbing:** Quoted terms and unquoted hostnames in admin chat messages are replaced with `{TERM_N}` placeholders before any LLM call; unquoted org `deny_terms`, `tenant_domains`, and confidentiality-cue business secrets are rejected (`400`).
- **Approval cannot be skipped:** `apply_policy` is not exposed as a model tool. Changes only take effect via `POST /api/copilot/proposals/{id}/approve`, which re-checks `IMMUTABLE_CRITICAL_SECRETS`, proposal TTL, and staleness (`409` if the policy changed since proposal).
- **Tenant isolation:** Every route requires the org admin key (`X-API-Key`); all queries and mutations are scoped to `org_id`.

## Architecture

| Component | Path | Purpose |
|---|---|---|
| LLM Router | `cloud-backend/app/llm/` | OpenAI-compatible `httpx` client over Groq, Gemini, OpenRouter with automatic failover and cooldowns |
| Simulation | `cloud-backend/app/services/simulation.py` | Evaluates candidate policy diffs on `app/eval_sets/default.jsonl` (`dlp_core.eval.case_format`) |
| Policy Write | `cloud-backend/app/services/policy_apply.py` | Shared transactional write path for manual edits and proposal approval |
| Tools & Agent | `cloud-backend/app/agents/tools.py`, `copilot.py` | Strict `extra="forbid"` schemas and bounded tool-use loop |
| Routes | `cloud-backend/app/api/copilot.py` | `/status`, `/chat`, `/propose`, `/proposals`, `/proposals/{id}/approve`, `/reject` |
| Dashboard | `dashboard/src/components/CopilotPanel.tsx` | Collapsible chat + simulation diff + Approve/Reject UI on `Policies.tsx` |

## Configuration (Environment Variables)

| Variable | Default | Description |
|---|---|---|
| `CLOUD_COPILOT_ENABLED` | `false` | Set `1`/`true` to mount `/api/copilot/*` routes |
| `LLM_PROVIDER_ORDER` | `groq,gemini,openrouter` | Failover order for configured providers |
| `GROQ_API_KEY` | — | Enables Groq (`GROQ_MODEL`, default `llama-3.3-70b-versatile`) |
| `GEMINI_API_KEY` | — | Enables Gemini (`GEMINI_MODEL`, default `gemini-2.0-flash`) |
| `OPENROUTER_API_KEY` | — | Enables OpenRouter (`OPENROUTER_MODEL`, default `meta-llama/llama-3.3-70b-instruct:free`) |
| `COPILOT_PROPOSAL_TTL_H` | `24` | Hours before an unreviewed proposal expires |

## Running Locally (PowerShell)

```powershell
cd E:\My-Github\AI_Privacy_Gateway\AI_Privacy_Gateway_new-repo\cloud-backend
$env:CLOUD_ADMIN_API_KEY   = "demo-admin-key-at-least-24-chars"
$env:CLOUD_ENROLL_KEY      = "demo-enroll-key-at-least-24-chars"
$env:CLOUD_COPILOT_ENABLED = "1"
$env:GROQ_API_KEY          = "<your-groq-key>"
$env:GEMINI_API_KEY        = "<your-gemini-key>"
$env:OPENROUTER_API_KEY    = "<your-openrouter-key>"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```
