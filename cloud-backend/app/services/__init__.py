"""Cloud-side service seams for the agentic admin features (F4/F5).

Every service in this package is metadata-only and fails explicitly while unimplemented; none
of them is imported by the existing policy/audit routes, so enabling an agent flag cannot change
current behaviour.
"""
from .anomaly import AnomalyUnavailable, AnomalyWindow, detect_anomalies
from .audit_query import AuditBucket, AuditQuery, AuditQueryUnavailable, query_audit_metadata
from .simulation import SimulationResult, SimulationUnavailable, simulate_policy_change

__all__ = [
    "AnomalyUnavailable",
    "AnomalyWindow",
    "AuditBucket",
    "AuditQuery",
    "AuditQueryUnavailable",
    "SimulationResult",
    "SimulationUnavailable",
    "detect_anomalies",
    "query_audit_metadata",
    "simulate_policy_change",
]
