"""`rtb.audit` -- on-demand demo/real audit tooling (Phase 7, change
`phase-7-audit-tooling`).

Pure-compute package: widened `mt5client` reads -> adapter
(running-balance reconstruction) -> `rtb.analytics.compute_deal_
analytics()` -> `rtb.analytics.compare_run_to_active_baseline()` ->
`evaluate_audit()` verdict -> write-once `audit_results` row (migration
009). Depends only on `rtb.mt5client` (reads), `rtb.analytics`, and
`rtb.storage`. Never imports `rtb.permissions`, `rtb.mcp`, or
`rtb.campaign` -- zero safety-surface change (spec `audit-verdict`,
requirement "No Trade/Order-Mutation Capability Introduced").

Public surface (task 3.13, finalized in PR3; corrected to match
`__all__`, `jd-fix-round-1`): `run_audit`, `AuditThresholdConfig`,
`MetricTolerance`, `evaluate_audit`, `AuditEvaluation`, `AuditError`,
`ApprovedPackageNotFoundError`, `BalanceReconstructionError`, and the
verdict constants (`VERDICT_PASS`/`VERDICT_FAIL`/`VERDICT_BLOCKED`)."""

from __future__ import annotations

from rtb.audit.config import AuditThresholdConfig, MetricTolerance
from rtb.audit.criterion import (
    VERDICT_BLOCKED,
    VERDICT_FAIL,
    VERDICT_PASS,
    AuditEvaluation,
    evaluate_audit,
)
from rtb.audit.errors import (
    ApprovedPackageNotFoundError,
    AuditError,
    BalanceReconstructionError,
)
from rtb.audit.runner import run_audit

__all__ = [
    "VERDICT_BLOCKED",
    "VERDICT_FAIL",
    "VERDICT_PASS",
    "ApprovedPackageNotFoundError",
    "AuditError",
    "AuditEvaluation",
    "AuditThresholdConfig",
    "BalanceReconstructionError",
    "MetricTolerance",
    "evaluate_audit",
    "run_audit",
]
