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

Public surface finalized in PR3 (task 3.13) once `config`/`criterion`/
`runner` land; PR1 exposes only the typed error hierarchy so far."""

from __future__ import annotations

from rtb.audit.errors import AuditError, BalanceReconstructionError

__all__ = [
    "AuditError",
    "BalanceReconstructionError",
]
