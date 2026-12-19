"""Policy Copilot agent (F4): turns admin requests into simulated, reviewed policy proposals.

Metadata-only contract:
  * Admin messages are scrubbed of quoted deny terms ({TERM_1}, ...) and scanned with Tier 1
    before any LLM call; messages containing PII or secrets are refused (`AgentInputRejected`).
  * Tools exposed to the model are strictly typed (`COPILOT_TOOLS`, `extra="forbid"`).
  * `apply_policy` is NOT a model tool: proposals can only be applied via the admin approve route.
  * Availability is driven by `LLMRouter.configured` (any free-tier key: Groq, Gemini, OpenRouter).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Optional

from pydantic import ValidationError

from app.db import CopilotProposal, Organization, Policy, TenantConfig
from app.llm import LLMRouter, LLMUnavailable
from app.services.policy_apply import PolicyValidationError, guard_critical_secret
from app.services.simulation import SimulationInvalid, SimulationUnavailable, simulate_policy_changes
from dlp_core.policy import IMMUTABLE_CRITICAL_SECRETS, ROUTING_TABLE, normalize_label
from dlp_core.tier1 import Tier1Engine

from .tools import COPILOT_TOOLS, ProposePolicyChangeInput, ToolSpec

_TOOL_MAP: dict[str, ToolSpec] = {t.name: t for t in COPILOT_TOOLS}
_ACTION_WORDS = frozenset({"FAKER", "REDACT", "KEEP", "BLOCK"})
_QUOTED_RE = re.compile(r'"([^\n"]{2,100})"|\'([^\n\']{2,100})\'')
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
_TIER1 = Tier1Engine()

_SYSTEM_PROMPT = (
    "You are the Doppel Policy Copilot. You help organization admins configure DLP policies.\n"
    "Rules:\n"
    "1. Metadata only: never ask for or repeat real PII, secrets, or prompt text.\n"
    "2. Use list_labels and get_active_policy to match existing canonical labels when updating rules; if the admin explicitly asks to create a new custom policy label (UPPERCASE_SNAKE_CASE), you may simulate and propose it with propose_policy.\n"
    "3. Critical secrets (CREDIT_CARD, API_KEY, AUTH_TOKEN, PASSWORD, US_SSN, etc.) can NEVER be set to keep.\n"
    "4. Always call simulate_policy before propose_policy so the admin sees the impact.\n"
    "5. You CANNOT apply policies. Calling propose_policy, propose_deny_terms, propose_internal_domains, or propose_semantic_label only queues a proposal for admin approval.\n"
    "6. Differentiate clearly: use propose_semantic_label for general AI-detected concepts (like SALARY, MEDICAL_DIAGNOSIS) with a clear description; use propose_deny_terms for exact fixed words/names; use propose_internal_domains for internal hostnames/domains.\n"
    "7. Pass the exact {TERM_N} placeholders shown in the user message. If no {TERM_N} placeholder is present, ask the admin to wrap the word or domain in quotes (e.g. \"example.com\").\n"
    "8. Never claim a proposal was queued if the tool returned an error.\n"
    "Keep replies concise and factual."
)


class AgentUnavailable(RuntimeError):
    """The agent cannot run. Route maps this to 503."""


class AgentDisabled(AgentUnavailable):
    """No LLM provider key is configured (or feature flag is off)."""


class AgentNotImplemented(AgentUnavailable):
    """Kept for backwards compatibility with F5 scaffold."""


class AgentInputRejected(ValueError):
    """400: admin message contained PII/secrets or invalid input."""


@dataclass(frozen=True)
class CopilotChatResult:
    reply: str
    provider: str
    model: str
    proposal: Optional[CopilotProposal] = None


def _scrub_message(message: str, known_labels: frozenset[str] = frozenset()) -> tuple[str, dict[str, str]]:
    """Replace quoted deny-term/domain candidates with {TERM_N} placeholders and reject Tier 1 PII."""
    text = (message or "").strip()
    if not text:
        raise AgentInputRejected("empty_message")

    term_map: dict[str, str] = {}
    idx = 1

    def _repl(m: re.Match) -> str:
        nonlocal idx
        val = (m.group(1) or m.group(2) or "").strip()
        up = val.upper()
        if up in ROUTING_TABLE or up in _ACTION_WORDS or up in known_labels:
            return m.group(0)
        token = f"{{TERM_{idx}}}"
        idx += 1
        term_map[token] = val
        return token

    text = _QUOTED_RE.sub(_repl, text)

    if _TIER1.scan(text):
        raise AgentInputRejected("input_contains_pii")
    return text, term_map


class CopilotAgent:
    name = "copilot"
    tools: tuple[ToolSpec, ...] = COPILOT_TOOLS
    max_steps: int = 6

    def __init__(self, router: Optional[LLMRouter] = None) -> None:
        self._router = router if router is not None else LLMRouter()

    @property
    def available(self) -> bool:
        return self._router.configured

    def provider_status(self) -> list[dict]:
        return self._router.status()

    def propose(self, request: ProposePolicyChangeInput, db=None, org: Optional[Organization] = None) -> CopilotProposal:
        """Create a simulated proposal directly from a structured request."""
        if not self.available:
            raise AgentDisabled("copilot_disabled")
        try:
            guard_critical_secret(request.entity_type, request.proposed_action)
        except PolicyValidationError as exc:
            raise AgentInputRejected(str(exc)) from None

        if db is None or org is None:
            raise AgentInputRejected("org_context_required")

        current_map = self._current_map(db, org)
        try:
            sim = simulate_policy_changes(
                {request.entity_type: request.proposed_action},
                current=current_map,
            )
        except (SimulationInvalid, SimulationUnavailable) as exc:
            raise AgentInputRejected(str(exc)) from None

        cur_action = current_map.get(request.entity_type)
        changes_payload = [{
            "entity_type": request.entity_type,
            "current_action": cur_action,
            "proposed_action": request.proposed_action,
        }]
        proposal = CopilotProposal(
            org_id=org.id,
            entity_type=request.entity_type,
            current_action=cur_action,
            proposed_action=request.proposed_action,
            changes_json=json.dumps(changes_payload),
            simulation_json=json.dumps(sim.to_dict()),
            provider="direct",
            status="proposed",
        )
        db.add(proposal)
        db.commit()
        db.refresh(proposal)
        return proposal

    def chat(self, message: str, db, org: Organization) -> CopilotChatResult:
        """Run the tool-use loop on metadata only and return reply + optional proposal."""
        if not self.available:
            raise AgentDisabled("copilot_disabled")

        known = set(self._current_map(db, org))
        tc = db.get(TenantConfig, org.id)
        if tc and tc.custom_labels:
            known.update(json.loads(tc.custom_labels).keys())
        scrubbed, term_map = _scrub_message(message, frozenset(known))
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": scrubbed},
        ]
        tool_schemas = [t.to_openai() for t in self.tools]
        last_proposal: Optional[CopilotProposal] = None
        last_provider, last_model = "", ""

        for _ in range(self.max_steps):
            try:
                res = self._router.chat(messages, tools=tool_schemas)
            except LLMUnavailable as exc:
                raise AgentUnavailable(exc.code) from None

            last_provider, last_model = res.provider, res.model
            if not res.tool_calls:
                return CopilotChatResult(
                    reply=(res.content or "").strip() or "Done.",
                    provider=res.provider,
                    model=res.model,
                    proposal=last_proposal,
                )

            messages.append({
                "role": "assistant",
                "content": res.content,
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}}
                    for tc in res.tool_calls
                ],
            })
            for tc in res.tool_calls:
                output, created = self._run_tool(tc.name, tc.arguments, db, org, term_map, res.provider)
                if created is not None:
                    last_proposal = created
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(output)})

        return CopilotChatResult(
            reply="Proposal prepared for your review." if last_proposal else "Unable to complete request within step limit.",
            provider=last_provider,
            model=last_model,
            proposal=last_proposal,
        )

    # ------------------------------------------------------------------ internals
    @staticmethod
    def _current_map(db, org: Organization) -> dict[str, str]:
        return {p.entity_type: p.action for p in db.query(Policy).filter(Policy.org_id == org.id).all()}

    def _run_tool(self, name: str, raw_args: dict, db, org: Organization,
                  term_map: dict[str, str], provider: str) -> tuple[dict, Optional[CopilotProposal]]:
        spec = _TOOL_MAP.get(name)
        if spec is None:
            return {"error": f"unknown_tool:{name}"}, None
        try:
            args = spec.input_model(**raw_args)
        except ValidationError:
            return {"error": "invalid_tool_arguments"}, None

        if name == "get_active_policy":
            q = db.query(Policy).filter(Policy.org_id == org.id)
            if args.action is not None:
                q = q.filter(Policy.action == args.action)
            rows = [{"entity_type": p.entity_type, "action": p.action,
                     "is_default": p.is_default, "version": p.version} for p in q.all()]
            return {"policies": rows}, None

        if name == "list_labels":
            cat = (args.category or "").strip().upper()
            labels = []
            for label, entry in ROUTING_TABLE.items():
                if cat and entry.entity_category.value != cat:
                    continue
                labels.append({
                    "label": label,
                    "default_action": entry.action.name.lower(),
                    "risk_level": entry.risk_level.value,
                    "category": entry.entity_category.value,
                    "immutable_critical": normalize_label(label) in IMMUTABLE_CRITICAL_SECRETS,
                })
            return {"labels": labels}, None

        if name == "simulate_policy":
            changes = {c.entity_type: c.action for c in args.changes}
            try:
                sim = simulate_policy_changes(changes, current=self._current_map(db, org), case_set=args.case_set)
            except (SimulationInvalid, SimulationUnavailable) as exc:
                return {"error": str(exc)}, None
            return sim.to_dict(), None

        if name == "propose_policy":
            changes = [(c.entity_type, c.action) for c in args.changes]
            for label, action in changes:
                try:
                    guard_critical_secret(label, action)
                except PolicyValidationError:
                    return {"error": f"critical_secret_keep:{label}"}, None
            current_map = self._current_map(db, org)
            try:
                sim = simulate_policy_changes(dict(changes), current=current_map)
            except (SimulationInvalid, SimulationUnavailable) as exc:
                return {"error": str(exc)}, None

            changes_payload = [{
                "entity_type": l,
                "current_action": current_map.get(l),
                "proposed_action": a,
            } for l, a in changes]
            first_l, first_a = changes[0]
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type=first_l if len(changes) == 1 else f"BATCH({len(changes)})",
                current_action=current_map.get(first_l) if len(changes) == 1 else None,
                proposed_action=first_a if len(changes) == 1 else "batch",
                changes_json=json.dumps(changes_payload),
                simulation_json=json.dumps(sim.to_dict()),
                provider=provider,
                status="proposed",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            return {"proposal_id": proposal.id, "status": "proposed", "simulation": sim.to_dict()}, proposal

        if name == "propose_deny_terms":
            terms: list[str] = []
            for ph in args.term_placeholders:
                raw = term_map.get(ph)
                if raw is None or not (2 <= len(raw) <= 100) or _CTRL_RE.search(raw):
                    return {"error": f"invalid_placeholder:{ph}"}, None
                if raw not in terms:
                    terms.append(raw)
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type="DENY_TERMS",
                current_action=None,
                proposed_action=args.operation,
                deny_terms_json=json.dumps({"kind": "deny_terms", "operation": args.operation, "terms": terms}),
                provider=provider,
                status="proposed",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            return {"proposal_id": proposal.id, "status": "proposed", "operation": args.operation, "count": len(terms)}, proposal

        if name == "propose_internal_domains":
            domains: list[str] = []
            for ph in args.domain_placeholders:
                raw = term_map.get(ph)
                if raw is None:
                    return {"error": f"invalid_placeholder:{ph}"}, None
                dom = raw.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0].removeprefix("*.").lstrip(".")
                if not dom or len(dom) > 253 or not _HOST_RE.match(dom):
                    return {"error": f"invalid_domain:{ph}"}, None
                if dom not in domains:
                    domains.append(dom)
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type="INTERNAL_DOMAINS",
                current_action=None,
                proposed_action=args.operation,
                deny_terms_json=json.dumps({"kind": "internal_domains", "operation": args.operation, "domains": domains}),
                provider=provider,
                status="proposed",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            return {"proposal_id": proposal.id, "status": "proposed", "operation": args.operation, "count": len(domains)}, proposal

        if name == "propose_semantic_label":
            desc = args.description.strip()
            if args.operation == "add" and (not (2 <= len(desc) <= 200) or _CTRL_RE.search(desc)):
                return {"error": "invalid_description"}, None
            if args.operation == "remove" and _CTRL_RE.search(desc):
                return {"error": "invalid_description"}, None
            if args.action is not None:
                try:
                    guard_critical_secret(args.label, args.action)
                except PolicyValidationError:
                    return {"error": f"critical_secret_keep:{args.label}"}, None
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type=args.label,
                current_action=None,
                proposed_action=args.action or args.operation,
                deny_terms_json=json.dumps({
                    "kind": "semantic_label",
                    "operation": args.operation,
                    "label": args.label,
                    "description": desc,
                    "action": args.action,
                }),
                provider=provider,
                status="proposed",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            return {"proposal_id": proposal.id, "status": "proposed", "label": args.label, "operation": args.operation}, proposal

        return {"error": f"unhandled_tool:{name}"}, None


__all__ = [
    "AgentDisabled",
    "AgentInputRejected",
    "AgentNotImplemented",
    "AgentUnavailable",
    "CopilotAgent",
    "CopilotChatResult",
]
