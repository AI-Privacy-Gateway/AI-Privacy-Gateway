"""Cloud-side service seams for the agentic admin features (F4/F5).

Every service in this package is metadata-only and fails explicitly while unimplemented; none
of them is imported by the existing policy/audit routes, so enabling an agent flag cannot change
current behaviour.
"""
from .anomaly import AnomalyUnavailable, AnomalyWindow, VALID_METHODS, detect_anomalies
from .audit_query import (AuditBucket, AuditQuery, AuditQueryInvalid, AuditQueryUnavailable,
                          execute_readonly_audit_sql, query_audit_metadata, validate_readonly_sql)
from .policy_apply import (PolicyConflictError, PolicyNotFoundError, PolicyValidationError,
                           PolicyWriteError, apply_policy_batch, create_policy_row,
                           delete_policy_row, guard_critical_secret, update_policy_row)
from .simulation import (LabelDiff, SimulationInvalid, SimulationResult, SimulationUnavailable,
                         simulate_policy_change, simulate_policy_changes)

__all__ = [
    "LabelDiff",
    "SimulationInvalid",
    "simulate_policy_changes",
    "AnomalyUnavailable",
    "AnomalyWindow",
    "AuditBucket",
    "AuditQuery",
    "AuditQueryInvalid",
    "AuditQueryUnavailable",
    "execute_readonly_audit_sql",
    "validate_readonly_sql",
    "SimulationResult",
    "SimulationUnavailable",
    "VALID_METHODS",
    "detect_anomalies",
    "query_audit_metadata",
    "simulate_policy_change",
]
