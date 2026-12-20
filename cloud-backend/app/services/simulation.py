"""Policy-change simulation (F4): "what would this change do?", answered before an admin approves.

The simulation runs on a synthetic LABELLED case set (`app/eval_sets/<case_set>.jsonl`, the shared
`dlp_core.eval.case_format`). The cloud has no Tier 2 model, so it does not detect anything: each
case already says which spans exist (`expected_spans`), and the simulation asks the policy what it
would do with each label BEFORE and AFTER the change, then counts the differences. That tests the
policy decision, not detection accuracy, which a policy change cannot affect.

Privacy: the result carries counts, labels and fixed warning codes only. Case text is never
returned, logged or put in an error message. The function is pure: it reads a file and the policy
it is given, and never touches the database or any policy row.

Fixed warning codes (the dashboard maps them to wording):
    no_op:LABEL              the change does not alter the action for LABEL
    no_cases_for_label:LABEL the case set has no span with that label, so impact is unmeasured
    exposes:LABEL            LABEL becomes KEEP while it is HIGH/CRITICAL risk by default
    value_dependent_label:L  IP labels are decided by the value (public/private); the table is ignored
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from dlp_core.eval.case_format import CaseFormatError, EvalCase, load_jsonl
from dlp_core.policy import (DEFAULT_ACTIONS, IMMUTABLE_CRITICAL_SECRETS, ROUTING_TABLE, Action,
                             Policy, RiskLevel, normalize_label)

DEFAULT_EVAL_DIR = Path(__file__).resolve().parent.parent / "eval_sets"
MAX_CHANGES = 50
_CASE_SET_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_IP_LABELS = frozenset({"IP_ADDRESS", "IPV4", "IPV6"})
_ACTIONS = {a.name.lower(): a for a in Action}


class SimulationUnavailable(RuntimeError):
    """The case set cannot be loaded. Never blocks a policy edit; messages are fixed codes."""


class SimulationInvalid(ValueError):
    """The requested change is not acceptable (bad action/label, critical secret -> keep...)."""


@dataclass(frozen=True, slots=True)
class LabelDiff:
    label: str
    before: str            # action name, lower-case
    after: str
    spans: int             # spans with this label in the case set
    cases: int             # cases containing this label


@dataclass(frozen=True, slots=True)
class SimulationResult:
    """Aggregate outcome of one proposed change. Counts and labels only, never case text."""

    changes: tuple[tuple[str, str], ...]     # ((LABEL, action), ...) as simulated
    case_set: str
    cases: int
    changed: int                              # cases whose overall outcome changed
    blocked: int                              # cases that would be BLOCKED after the change
    newly_redacted: int = 0
    newly_faked: int = 0
    newly_kept: int = 0
    newly_blocked: int = 0
    entity_changed: int = 0
    entity_newly_redacted: int = 0
    entity_newly_faked: int = 0
    entity_newly_kept: int = 0
    entity_newly_exposed: int = 0
    labels: tuple[LabelDiff, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def entity_type(self) -> str:
        return ",".join(label for label, _ in self.changes)

    def to_dict(self) -> dict:
        return {
            "changes": [{"entity_type": l, "action": a} for l, a in self.changes],
            "case_set": self.case_set, "cases": self.cases, "changed": self.changed,
            "blocked": self.blocked, "newly_redacted": self.newly_redacted,
            "newly_faked": self.newly_faked, "newly_kept": self.newly_kept,
            "newly_blocked": self.newly_blocked,
            "entity_changed": self.entity_changed,
            "entity_newly_redacted": self.entity_newly_redacted,
            "entity_newly_faked": self.entity_newly_faked,
            "entity_newly_kept": self.entity_newly_kept,
            "entity_newly_exposed": self.entity_newly_exposed,
            "warnings": list(self.warnings),
            "labels": [{"label": d.label, "before": d.before, "after": d.after,
                        "spans": d.spans, "cases": d.cases} for d in self.labels],
        }


# ------------------------------------------------------------------ helpers
_cache: dict[tuple[str, int], list[EvalCase]] = {}


def _load_cases(case_set: str, eval_dir: Optional[str]) -> list[EvalCase]:
    if not isinstance(case_set, str) or not _CASE_SET_RE.match(case_set):
        raise SimulationInvalid("invalid_case_set")
    base = Path(eval_dir).resolve() if eval_dir else DEFAULT_EVAL_DIR.resolve()
    path = (base / f"{case_set}.jsonl").resolve()
    if path.parent != base:                       # belt and braces on top of the name regex
        raise SimulationInvalid("invalid_case_set")
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        raise SimulationUnavailable("case_set_not_found") from None
    if key not in _cache:
        try:
            _cache[key] = load_jsonl(path)
        except (OSError, CaseFormatError):
            raise SimulationUnavailable("case_set_unreadable") from None
    return _cache[key]


def _parse_action(value: object) -> Action:
    action = _ACTIONS.get(str(value).strip().lower())
    if action is None:
        raise SimulationInvalid("invalid_action")
    return action


def _canon_label(value: object) -> str:
    label = normalize_label(str(value))
    if not _LABEL_RE.match(label):
        raise SimulationInvalid("invalid_label")
    return label


def _policy(current: Optional[Mapping[str, str]], overrides: Mapping[str, Action]) -> Policy:
    table: dict[str, Action] = dict(DEFAULT_ACTIONS)
    for label, action in (current or {}).items():
        table[_canon_label(label)] = _parse_action(action)
    table.update(overrides)
    return Policy(table)


def _outcome(policy: Policy, case: EvalCase) -> Optional[Action]:
    """Strictest action over the case's spans (the merge engine's rule); None = nothing sensitive."""
    actions = [policy.action_for(s.label, case.text[s.start:s.end]) for s in case.expected_spans]
    return max(actions) if actions else None


# ------------------------------------------------------------------ public API
def simulate_policy_changes(changes: Mapping[str, str], *, current: Optional[Mapping[str, str]] = None,
                            case_set: str = "default",
                            eval_dir: Optional[str] = None) -> SimulationResult:
    """Simulate several label -> action changes at once against `current` (the org's policy;
    defaults to the built-in table). Raises SimulationInvalid / SimulationUnavailable."""
    if not changes or len(changes) > MAX_CHANGES:
        raise SimulationInvalid("invalid_change_count")
    overrides: dict[str, Action] = {}
    for raw_label, raw_action in changes.items():
        label, action = _canon_label(raw_label), _parse_action(raw_action)
        if label in IMMUTABLE_CRITICAL_SECRETS and action is Action.KEEP:
            raise SimulationInvalid("critical_secret_keep")
        overrides[label] = action

    cases = _load_cases(case_set, eval_dir)
    before_p, after_p = _policy(current, {}), _policy(current, overrides)

    changed = blocked = n_red = n_fak = n_keep = n_blk = 0
    ent_changed = ent_red = ent_fak = ent_keep = ent_exposed = 0
    for case in cases:
        b, a = _outcome(before_p, case), _outcome(after_p, case)
        for s in case.expected_spans:
            val = case.text[s.start:s.end]
            eb = before_p.action_for(s.label, val)
            ea = after_p.action_for(s.label, val)
            if ea != eb:
                ent_changed += 1
                ent_red += ea is Action.REDACT
                ent_fak += ea is Action.FAKER
                ent_keep += ea is Action.KEEP
                if ea is Action.KEEP and a is not Action.BLOCK:
                    ent_exposed += 1
        if a is Action.BLOCK:
            blocked += 1
        if b is None or a is None or a == b:
            continue
        changed += 1
        n_red += a is Action.REDACT
        n_fak += a is Action.FAKER
        n_keep += a is Action.KEEP
        n_blk += a is Action.BLOCK

    diffs, warnings = [], []
    for label, new_action in overrides.items():
        spans = [(c.id, s) for c in cases for s in c.expected_spans if s.label == label]
        old_action = before_p.action_for(label, None)
        diffs.append(LabelDiff(label, old_action.name.lower(), new_action.name.lower(),
                               len(spans), len({cid for cid, _ in spans})))
        if label in _IP_LABELS:
            warnings.append(f"value_dependent_label:{label}")
        elif old_action == new_action:
            warnings.append(f"no_op:{label}")
        if not spans:
            warnings.append(f"no_cases_for_label:{label}")
        entry = ROUTING_TABLE.get(label)
        if (new_action is Action.KEEP and old_action is not Action.KEEP and entry is not None
                and entry.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL)):
            warnings.append(f"exposes:{label}")

    return SimulationResult(
        changes=tuple((l, a.name.lower()) for l, a in overrides.items()), case_set=case_set,
        cases=len(cases), changed=changed, blocked=blocked, newly_redacted=n_red,
        newly_faked=n_fak, newly_kept=n_keep, newly_blocked=n_blk,
        entity_changed=ent_changed, entity_newly_redacted=ent_red,
        entity_newly_faked=ent_fak, entity_newly_kept=ent_keep,
        entity_newly_exposed=ent_exposed,
        labels=tuple(diffs), warnings=tuple(warnings))


def simulate_policy_change(entity_type: str, proposed_action: str, case_set: str = "default",
                           *, eval_dir: Optional[str] = None,
                           current: Optional[Mapping[str, str]] = None) -> SimulationResult:
    """Single-label convenience wrapper (the copilot tool shape)."""
    return simulate_policy_changes({entity_type: proposed_action}, current=current,
                                   case_set=case_set, eval_dir=eval_dir)


__all__ = ["LabelDiff", "MAX_CHANGES", "SimulationInvalid", "SimulationResult",
           "SimulationUnavailable", "simulate_policy_change", "simulate_policy_changes"]
