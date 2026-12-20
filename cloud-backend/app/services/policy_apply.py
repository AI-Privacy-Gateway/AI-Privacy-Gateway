"""Shared policy-write service: used by manual policy routes AND Copilot proposal approval.

Every policy mutation goes through here so the critical-secret guard, version bump,
`PolicyChange` history and `AdminAction` log behave identically regardless of whether an admin
clicked a chip in the UI or approved a Copilot proposal.
"""
from __future__ import annotations

import re
from typing import Mapping, Optional, Sequence

from app.db import Organization, Policy, log_admin_action, log_policy_change
from dlp_core.policy import IMMUTABLE_CRITICAL_SECRETS, normalize_label

VALID_ACTIONS = frozenset({"faker", "redact", "keep", "block"})
_LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


class PolicyWriteError(Exception):
    """Base error for policy writes (routes map subclasses to 400/404/409)."""


class PolicyValidationError(PolicyWriteError):
    """400: critical secret -> keep, invalid label/action, or deleting a default policy."""


class PolicyNotFoundError(PolicyWriteError):
    """404: policy id does not exist for this organization."""


class PolicyConflictError(PolicyWriteError):
    """409: duplicate entity_type or stale proposal (policy changed since proposal)."""


def _canon(entity_type: str) -> str:
    label = (entity_type or "").strip().upper()
    if not _LABEL_RE.match(label):
        raise PolicyValidationError(f"Invalid entity type '{entity_type}'")
    return label


def _check_action(action: str) -> str:
    act = (action or "").strip().lower()
    if act not in VALID_ACTIONS:
        raise PolicyValidationError(f"Invalid action '{action}'")
    return act


def guard_critical_secret(entity_type: str, action: str) -> None:
    if normalize_label(entity_type) in IMMUTABLE_CRITICAL_SECRETS and action == "keep":
        raise PolicyValidationError(
            f"Security violation: critical secret '{entity_type}' cannot be configured with Action 'keep'"
        )


def _own_policy(db, org: Organization, policy_id: int) -> Policy:
    policy = db.query(Policy).filter(Policy.id == policy_id, Policy.org_id == org.id).first()
    if not policy:
        raise PolicyNotFoundError("Policy not found")
    return policy


def create_policy_row(db, org: Organization, entity_type: str, action: str,
                      *, audit_action: str = "policy.create") -> Policy:
    label, act = _canon(entity_type), _check_action(action)
    guard_critical_secret(label, act)
    existing = db.query(Policy).filter(Policy.org_id == org.id, Policy.entity_type == label).first()
    if existing:
        raise PolicyConflictError(f"Policy for {label} already exists")
    policy = Policy(org_id=org.id, entity_type=label, action=act)
    db.add(policy)
    log_policy_change(db, org, label, None, act)
    log_admin_action(db, org, audit_action, f"{label}={act}")
    db.commit()
    db.refresh(policy)
    return policy


def update_policy_row(db, org: Organization, policy_id: int, *,
                      entity_type: Optional[str] = None,
                      action: Optional[str] = None,
                      audit_action: str = "policy.update") -> Policy:
    policy = _own_policy(db, org, policy_id)
    target_type = _canon(entity_type) if entity_type is not None else policy.entity_type
    target_action = _check_action(action) if action is not None else policy.action
    guard_critical_secret(target_type, target_action)

    old_type, old_action = policy.entity_type, policy.action
    if target_type != policy.entity_type:
        clash = db.query(Policy).filter(
            Policy.org_id == org.id, Policy.entity_type == target_type, Policy.id != policy.id
        ).first()
        if clash:
            raise PolicyConflictError(f"Policy for {target_type} already exists")
        policy.entity_type = target_type
    if target_action != policy.action:
        policy.action = target_action
        policy.version += 1

    if (policy.entity_type, policy.action) != (old_type, old_action):
        if policy.entity_type != old_type:
            log_policy_change(db, org, old_type, old_action, None)
            log_policy_change(db, org, policy.entity_type, None, policy.action)
        else:
            log_policy_change(db, org, policy.entity_type, old_action, policy.action)
    log_admin_action(db, org, audit_action, f"policy:{policy.id} {policy.entity_type}={policy.action}")
    db.commit()
    db.refresh(policy)
    return policy


def delete_policy_row(db, org: Organization, policy_id: int, *, commit: bool = True) -> None:
    policy = _own_policy(db, org, policy_id)
    if policy.is_default:
        raise PolicyValidationError("Cannot delete default policies")
    db.delete(policy)
    log_policy_change(db, org, policy.entity_type, policy.action, None)
    log_admin_action(db, org, "policy.delete", f"policy:{policy_id} {policy.entity_type}")
    if commit:
        db.commit()
    else:
        db.flush()


def apply_policy_batch(
    db,
    org: Organization,
    changes: Sequence[tuple[str, str]],
    *,
    expected_current: Optional[Mapping[str, Optional[str]]] = None,
    audit_action: str = "copilot.apply",
    commit: bool = True,
) -> list[Policy]:
    """Validate and apply a batch of (entity_type, action) changes atomically.

    If `expected_current` is given, every label's live action must still match it (None = did
    not exist), otherwise PolicyConflictError is raised and nothing is written.
    Set `commit=False` when composing inside a larger atomic transaction.
    """
    if not changes:
        raise PolicyValidationError("No policy changes provided")

    normalized: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_label, raw_action in changes:
        label, act = _canon(raw_label), _check_action(raw_action)
        if label in seen:
            raise PolicyValidationError(f"Duplicate entity type '{label}' in batch")
        seen.add(label)
        guard_critical_secret(label, act)
        normalized.append((label, act))

    q = db.query(Policy).filter(
        Policy.org_id == org.id, Policy.entity_type.in_([l for l, _ in normalized])
    )
    if db.bind is not None and db.bind.dialect.name != "sqlite":
        q = q.with_for_update()
    by_label = {p.entity_type: p for p in q.all()}

    if expected_current is not None:
        for label, _ in normalized:
            live = by_label[label].action if label in by_label else None
            if label in expected_current and live != expected_current[label]:
                raise PolicyConflictError(f"Policy for {label} changed since proposal")

    touched: list[Policy] = []
    for label, act in normalized:
        row = by_label.get(label)
        if row is None:
            row = Policy(org_id=org.id, entity_type=label, action=act)
            db.add(row)
            log_policy_change(db, org, label, None, act)
        else:
            old_action = row.action
            if act != old_action:
                row.action = act
                row.version += 1
                log_policy_change(db, org, label, old_action, act)
        touched.append(row)

    summary = ", ".join(f"{l}={a}" for l, a in normalized)
    log_admin_action(db, org, audit_action, summary[:255])
    if commit:
        db.commit()
        for row in touched:
            db.refresh(row)
    else:
        db.flush()
    return touched


__all__ = [
    "PolicyConflictError",
    "PolicyNotFoundError",
    "PolicyValidationError",
    "PolicyWriteError",
    "VALID_ACTIONS",
    "apply_policy_batch",
    "create_policy_row",
    "delete_policy_row",
    "guard_critical_secret",
    "update_policy_row",
]
