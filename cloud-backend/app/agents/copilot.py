"""Policy Copilot agent (F4): turns admin requests into simulated, reviewed policy proposals.

Trust boundary & permitted outbound data contract:
  * `cloud-backend` is the trusted org-scoped control plane storing policies, deny terms,
    internal domains, and custom semantic labels. It never stores end-user prompt content.
  * External LLM providers (Groq, Gemini, OpenRouter) are UNTRUSTED third parties. Every
    provider-bound payload MUST pass `_validate_outbound_payload()` before transmission.
  * Permitted outbound data contract:
      - System instructions + static tool schemas (`COPILOT_TOOLS`)
      - Canonical DLP labels from `ROUTING_TABLE` (`PERSON`, `EMAIL`, `URL`, ...)
      - Opaque placeholders (`{TERM_N}` for deny terms/domains, `CUSTOM_LABEL_N` for org custom labels)
      - Action enums (`faker`, `redact`, `keep`, `block`) and aggregate simulation counts
  * Never transmitted outbound: Tier 1 PII/secrets, raw `deny_terms`, raw `tenant_domains`,
    raw non-canonical custom labels, or unquoted business-confidential terms.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from pydantic import ValidationError

from app.db import CopilotProposal, Organization, Policy, TenantConfig
from app.llm import LLMOutboundBlocked, LLMRouter, LLMUnavailable
from app.services.policy_apply import PolicyValidationError, guard_critical_secret
from app.services.simulation import SimulationInvalid, SimulationUnavailable, simulate_policy_changes
from dlp_core.policy import IMMUTABLE_CRITICAL_SECRETS, ROUTING_TABLE, normalize_label
from dlp_core.tier1 import Tier1Config, Tier1Engine

from .tools import COPILOT_TOOLS, ProposePolicyChangeInput, ToolSpec

_TOOL_MAP: dict[str, ToolSpec] = {t.name: t for t in COPILOT_TOOLS}
_ACTION_WORDS = frozenset({"FAKER", "REDACT", "KEEP", "BLOCK"})
_QUOTED_RE = re.compile(r'"([^\n"]{2,100})"|\'([^\n\']{2,100})\'')
_UNQUOTED_HOST_RE = re.compile(
    r"(?:https?://)?(?<![A-Za-z0-9.@_-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}(?::\d{1,5})?(?:/[^\s\"'<>]*)?(?![A-Za-z0-9_-])",
    re.I,
)
_NEW_CUSTOM_LABEL_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
_CONFIDENTIAL_CUE_RE = re.compile(
    r"\b(?:acquisition|merger|unreleased|proprietary|confidential|revenue\s+forecast|board\s+meeting|insider)\b",
    re.I,
)
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_BASE_TIER1 = Tier1Engine()

_SYSTEM_PROMPT = (
    "You are the Doppel Policy Copilot. You help organization admins configure DLP policies.\n"
    "Rules:\n"
    "1. Metadata only: never ask for or repeat real PII, secrets, or prompt text.\n"
    "2. Use list_labels and get_active_policy to match existing canonical labels when updating rules; "
    "if the admin explicitly asks to create a new custom policy label (UPPERCASE_SNAKE_CASE), you may simulate and propose it with propose_policy.\n"
    "3. Critical secrets (CREDIT_CARD, API_KEY, AUTH_TOKEN, PASSWORD, US_SSN, etc.) can NEVER be set to keep.\n"
    "4. Always call simulate_policy before propose_policy so the admin sees the impact.\n"
    "5. You CANNOT apply policies. Calling propose_policy, propose_deny_terms, propose_internal_domains, or propose_semantic_label only queues a proposal for admin approval.\n"
    "6. Differentiate clearly: use propose_semantic_label for general AI-detected concepts with a description; use propose_deny_terms for exact fixed words/names; use propose_internal_domains for internal hostnames/domains.\n"
    "7. Pass the exact {TERM_N} or CUSTOM_LABEL_N placeholders shown in the user message or tool output.\n"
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
    """400: admin message or outbound payload violated privacy/validation rules."""


@dataclass(frozen=True)
class CopilotChatResult:
    reply: str
    provider: str
    model: str
    proposal: Optional[CopilotProposal] = None
    proposals: tuple[CopilotProposal, ...] = ()
    partial: bool = False


@dataclass
class _LabelContext:
    """Bidirectional alias table for org-specific non-canonical policy labels."""

    real_to_alias: dict[str, str] = field(default_factory=dict)
    alias_to_real: dict[str, str] = field(default_factory=dict)

    def to_llm(self, label: str) -> str:
        up = (label or "").strip().upper()
        if up in ROUTING_TABLE:
            return up
        if up not in self.real_to_alias:
            alias = f"CUSTOM_LABEL_{len(self.real_to_alias) + 1}"
            self.real_to_alias[up] = alias
            self.alias_to_real[alias] = up
        return self.real_to_alias[up]

    def from_llm(self, label: str) -> str:
        up = (label or "").strip().upper()
        return self.alias_to_real.get(up, up)


def _flatten_messages(messages: list[dict[str, Any]], tools: Optional[list[dict]] = None) -> str:
    """Extract all text transmitted to the external LLM provider for centralized scanning."""
    parts: list[str] = []
    for msg in messages:
        if isinstance(msg.get("content"), str):
            parts.append(msg["content"])
        for tc in msg.get("tool_calls") or ():
            fn = tc.get("function") or {}
            if isinstance(fn.get("name"), str):
                parts.append(fn["name"])
            if isinstance(fn.get("arguments"), str):
                parts.append(fn["arguments"])
    if tools:
        parts.append(json.dumps(tools))
    return "\n".join(parts)


def _validate_outbound_payload(
    messages: list[dict[str, Any]],
    tools: Optional[list[dict]],
    *,
    tier1: Tier1Engine,
    forbidden_literals: Iterable[str],
) -> None:
    """Centralized outbound gate: runs before EVERY external LLM provider request."""
    blob = _flatten_messages(messages, tools)
    if tier1.scan(blob):
        raise LLMOutboundBlocked("outbound_privacy_violation")
    lower_blob = blob.lower()
    for literal in forbidden_literals:
        lit = (literal or "").strip()
        if len(lit) >= 2 and lit.lower() in lower_blob:
            raise LLMOutboundBlocked("outbound_privacy_violation")


def _scrub_message(
    message: str,
    *,
    custom_labels: frozenset[str] = frozenset(),
    label_ctx: Optional[_LabelContext] = None,
    org_deny_terms: tuple[str, ...] = (),
    org_domains: tuple[str, ...] = (),
) -> tuple[str, dict[str, str]]:
    """Tokenize quoted terms & unquoted hostnames, alias custom labels, and block PII/unquoted secrets."""
    text = (message or "").strip()
    if not text:
        raise AgentInputRejected("empty_message")

    ctx = label_ctx if label_ctx is not None else _LabelContext()
    term_map: dict[str, str] = {}
    idx = 1

    def _next_token(val: str) -> str:
        nonlocal idx
        token = f"{{TERM_{idx}}}"
        idx += 1
        term_map[token] = val
        return token

    def _repl_quoted(m: re.Match) -> str:
        val = (m.group(1) or m.group(2) or "").strip()
        up = val.upper()
        if up in ROUTING_TABLE or up in _ACTION_WORDS:
            return m.group(0)
        if up in custom_labels:
            return ctx.to_llm(up)
        return _next_token(val)

    text = _QUOTED_RE.sub(_repl_quoted, text)

    # Tokenize unquoted domain/hostname-like tokens so unquoted internal hosts never leave
    def _repl_host(m: re.Match) -> str:
        return _next_token(m.group(0))

    text = _UNQUOTED_HOST_RE.sub(_repl_host, text)

    # Alias any unquoted mention of an org-specific custom policy label (or new UPPERCASE_SNAKE_CASE label)
    for lbl in sorted(custom_labels, key=len, reverse=True):
        if lbl in ROUTING_TABLE:
            continue
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(lbl)}(?![A-Za-z0-9_])", re.I)
        if pat.search(text):
            text = pat.sub(ctx.to_llm(lbl), text)

    def _repl_new_label(m: re.Match) -> str:
        tok = m.group(0)
        if tok in ROUTING_TABLE or tok in _ACTION_WORDS or tok.startswith(("CUSTOM_LABEL_", "TERM_")):
            return tok
        return ctx.to_llm(tok)

    text = _NEW_CUSTOM_LABEL_RE.sub(_repl_new_label, text)

    # Check against Tier 1 PII/secrets + org's existing deny_terms & tenant_domains (even unquoted)
    if _BASE_TIER1.scan(text):
        raise AgentInputRejected("input_contains_pii")
    if org_deny_terms or org_domains:
        org_tier1 = Tier1Engine(Tier1Config(deny_terms=org_deny_terms, tenant_domains=org_domains))
        if org_tier1.scan(text):
            raise AgentInputRejected("input_contains_confidential_terms")
    if _CONFIDENTIAL_CUE_RE.search(text):
        raise AgentInputRejected("input_contains_confidential_terms")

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
        """Run the tool-use loop with centralized outbound validation on every provider turn."""
        if not self.available:
            raise AgentDisabled("copilot_disabled")

        current_policies = self._current_map(db, org)
        custom_labels = {lbl for lbl in current_policies if lbl not in ROUTING_TABLE}
        tc_row = db.get(TenantConfig, org.id)
        org_deny_terms: tuple[str, ...] = tuple(json.loads(tc_row.deny_terms)) if tc_row and tc_row.deny_terms else ()
        org_domains: tuple[str, ...] = tuple(json.loads(tc_row.tenant_domains)) if tc_row and tc_row.tenant_domains else ()
        if tc_row and tc_row.custom_labels:
            custom_labels.update(k for k in json.loads(tc_row.custom_labels).keys() if k not in ROUTING_TABLE)

        label_ctx = _LabelContext()
        scrubbed, term_map = _scrub_message(
            message,
            custom_labels=frozenset(custom_labels),
            label_ctx=label_ctx,
            org_deny_terms=org_deny_terms,
            org_domains=org_domains,
        )

        # All org-confidential strings that must NEVER leave to any external LLM
        forbidden_literals: set[str] = (
            set(term_map.values())
            | set(label_ctx.real_to_alias.keys())
            | custom_labels
            | set(org_deny_terms)
            | set(org_domains)
        )
        outbound_tier1 = Tier1Engine(Tier1Config(deny_terms=org_deny_terms, tenant_domains=org_domains))

        def _outbound_guard(msgs: list[dict[str, Any]], tools: Optional[list[dict]]) -> None:
            _validate_outbound_payload(msgs, tools, tier1=outbound_tier1, forbidden_literals=forbidden_literals)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": scrubbed},
        ]
        tool_schemas = [t.to_openai() for t in self.tools]
        created_proposals: list[CopilotProposal] = []
        last_provider, last_model = "", ""
        deadline = self._router._clock() + self._router._budget

        for _ in range(self.max_steps):
            try:
                res = self._router.chat(
                    messages,
                    tools=tool_schemas,
                    deadline=deadline,
                    outbound_validator=_outbound_guard,
                )
            except LLMOutboundBlocked as exc:
                raise AgentInputRejected(exc.code) from None
            except LLMUnavailable as exc:
                if created_proposals:
                    return CopilotChatResult(
                        reply="Proposal(s) saved for your review, but the assistant could not finish summarizing due to a provider timeout/error.",
                        provider=last_provider or "none",
                        model=last_model or "none",
                        proposal=created_proposals[-1],
                        proposals=tuple(created_proposals),
                        partial=True,
                    )
                raise AgentUnavailable(exc.code) from None

            last_provider, last_model = res.provider, res.model
            if not res.tool_calls:
                return CopilotChatResult(
                    reply=(res.content or "").strip() or "Done.",
                    provider=res.provider,
                    model=res.model,
                    proposal=created_proposals[-1] if created_proposals else None,
                    proposals=tuple(created_proposals),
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
                output, created = self._run_tool(tc.name, tc.arguments, db, org, term_map, label_ctx, res.provider)
                if created is not None:
                    created_proposals.append(created)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(output)})

        return CopilotChatResult(
            reply="Proposal prepared for your review." if created_proposals else "Unable to complete request within step limit.",
            provider=last_provider,
            model=last_model,
            proposal=created_proposals[-1] if created_proposals else None,
            proposals=tuple(created_proposals),
            partial=bool(created_proposals),
        )

    # ------------------------------------------------------------------ internals
    @staticmethod
    def _current_map(db, org: Organization) -> dict[str, str]:
        return {p.entity_type: p.action for p in db.query(Policy).filter(Policy.org_id == org.id).all()}

    def _run_tool(self, name: str, raw_args: dict, db, org: Organization,
                  term_map: dict[str, str], label_ctx: _LabelContext,
                  provider: str) -> tuple[dict, Optional[CopilotProposal]]:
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
            rows = [{
                "entity_type": label_ctx.to_llm(p.entity_type),
                "action": p.action,
                "is_default": p.is_default,
                "version": p.version,
                "custom": p.entity_type not in ROUTING_TABLE,
            } for p in q.all()]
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
            changes = {label_ctx.from_llm(c.entity_type): c.action for c in args.changes}
            try:
                sim = simulate_policy_changes(changes, current=self._current_map(db, org), case_set=args.case_set)
            except (SimulationInvalid, SimulationUnavailable) as exc:
                return {"error": str(exc)}, None
            out = sim.to_dict()
            # Keep custom label names aliased in the tool response sent back to the LLM
            for item in out["changes"]:
                item["entity_type"] = label_ctx.to_llm(item["entity_type"])
            for item in out["labels"]:
                item["label"] = label_ctx.to_llm(item["label"])
            out["warnings"] = [
                f"{w.split(':', 1)[0]}:{label_ctx.to_llm(w.split(':', 1)[1])}" if ":" in w else w
                for w in out["warnings"]
            ]
            return out, None

        if name == "propose_policy":
            changes = [(label_ctx.from_llm(c.entity_type), c.action) for c in args.changes]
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
            return {"proposal_id": proposal.id, "status": "proposed", "changed": sim.changed, "cases": sim.cases}, proposal

        if name == "propose_deny_terms":
            terms: list[str] = []
            for ph in args.term_placeholders:
                raw = term_map.get(ph)
                if raw is None or not (2 <= len(raw) <= 100) or _CTRL_RE.search(raw):
                    return {"error": f"invalid_placeholder:{ph}"}, None
                if raw not in terms:
                    terms.append(raw)
            tc_row = db.get(TenantConfig, org.id)
            expected_ver = tc_row.version if tc_row is not None else 0
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type="DENY_TERMS",
                current_action=None,
                proposed_action=args.operation,
                deny_terms_json=json.dumps({
                    "kind": "deny_terms",
                    "operation": args.operation,
                    "terms": terms,
                    "expected_version": expected_ver,
                }),
                simulation_json=json.dumps({
                    "unmeasured": True,
                    "warnings": ["unmeasured_static_eval:DENY_TERMS"],
                }),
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
                if not dom or len(dom) > 253 or not re.match(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$", dom):
                    return {"error": f"invalid_domain:{ph}"}, None
                if dom not in domains:
                    domains.append(dom)
            tc_row = db.get(TenantConfig, org.id)
            expected_ver = tc_row.version if tc_row is not None else 0
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type="INTERNAL_DOMAINS",
                current_action=None,
                proposed_action=args.operation,
                deny_terms_json=json.dumps({
                    "kind": "internal_domains",
                    "operation": args.operation,
                    "domains": domains,
                    "expected_version": expected_ver,
                }),
                simulation_json=json.dumps({
                    "unmeasured": True,
                    "warnings": ["unmeasured_static_eval:INTERNAL_DOMAINS"],
                }),
                provider=provider,
                status="proposed",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            return {"proposal_id": proposal.id, "status": "proposed", "operation": args.operation, "count": len(domains)}, proposal

        if name == "propose_semantic_label":
            real_label = label_ctx.from_llm(args.label)
            if real_label in ROUTING_TABLE or normalize_label(real_label) in IMMUTABLE_CRITICAL_SECRETS:
                return {"error": f"reserved_builtin_label:{label_ctx.to_llm(real_label)}"}, None
            raw_desc = args.description.strip()
            desc = term_map.get(raw_desc, raw_desc).strip()
            if args.operation == "add" and (not (2 <= len(desc) <= 200) or _CTRL_RE.search(desc)):
                return {"error": "invalid_description"}, None
            if args.operation == "remove" and _CTRL_RE.search(desc):
                return {"error": "invalid_description"}, None
            if args.action is not None:
                try:
                    guard_critical_secret(real_label, args.action)
                except PolicyValidationError:
                    return {"error": f"critical_secret_keep:{label_ctx.to_llm(real_label)}"}, None
            tc_row = db.get(TenantConfig, org.id)
            expected_ver = tc_row.version if tc_row is not None else 0
            existing_custom = json.loads(tc_row.custom_labels or "{}") if tc_row and tc_row.custom_labels else {}
            if args.operation == "add" and real_label not in existing_custom and len(existing_custom) >= 20:
                return {"error": "custom_label_limit_reached"}, None
            proposal = CopilotProposal(
                org_id=org.id,
                entity_type=real_label,
                current_action=None,
                proposed_action=args.action or args.operation,
                deny_terms_json=json.dumps({
                    "kind": "semantic_label",
                    "operation": args.operation,
                    "label": real_label,
                    "description": desc,
                    "action": args.action,
                    "expected_version": expected_ver,
                }),
                simulation_json=json.dumps({
                    "unmeasured": True,
                    "warnings": [f"unmeasured_static_eval:{label_ctx.to_llm(real_label)}"],
                }),
                provider=provider,
                status="proposed",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            return {"proposal_id": proposal.id, "status": "proposed", "label": label_ctx.to_llm(real_label), "operation": args.operation}, proposal

        return {"error": f"unhandled_tool:{name}"}, None


__all__ = [
    "AgentDisabled",
    "AgentInputRejected",
    "AgentNotImplemented",
    "AgentUnavailable",
    "CopilotAgent",
    "CopilotChatResult",
]
