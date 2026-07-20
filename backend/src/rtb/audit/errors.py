"""`rtb.audit` error types (change `phase-7-audit-tooling`, PR1).

`AuditError` is the base for every typed error raised by `rtb.audit`.
`BalanceReconstructionError` is raised by
`rtb.audit.adapter.adapt_live_deals()` when a running-balance
reconstruction precondition is not met -- an explicit, fail-closed
error, never a partial or guessed adapted-deal list (spec
`live-deal-adaptation`, requirement "Fail-Closed on Unmet
Reconstruction Preconditions")."""

from __future__ import annotations

__all__ = ["ApprovedPackageNotFoundError", "AuditError", "BalanceReconstructionError"]


class AuditError(Exception):
    """Base class for every typed error raised by `rtb.audit`."""


class ApprovedPackageNotFoundError(AuditError):
    """Raised by `rtb.audit.runner.run_audit()` when `candidate_id` has
    no `approved_packages` row. Raised BEFORE any `audit_results` write
    is attempted -- `audit_results.approved_package_id` is `NOT NULL
    REFERENCES approved_packages (id)`, so there is no valid FK target
    to persist against; unlike every other BLOCKED path (which already
    has a resolved `approved_package_id` by the time it fails), this
    one cannot leave an audit trail row at all."""


class BalanceReconstructionError(AuditError):
    """Raised by `adapt_live_deals()` when any reconstruction
    precondition is unmet: empty full history, no verified balance-type
    anchor at the start of the ordered history, a duplicate deal
    ticket, an unmapped MT5 `type`/`entry` code, or a final
    reconstructed balance outside `balance_tolerance` of the live
    terminal's reported `AccountInfo.balance` (spec
    `live-deal-adaptation`). Raised before any adapted `Deal` list is
    returned -- never a partial result."""
