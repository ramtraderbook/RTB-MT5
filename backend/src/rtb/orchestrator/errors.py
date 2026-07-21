"""Typed errors for `rtb.orchestrator` (Phase 9a driver).

Fail-closed contract, mirroring every sibling package's own error
hierarchy (`rtb.campaign.errors`, `rtb.walkforward.errors`,
`rtb.sensitivity.errors`, `rtb.robustness.errors`): a refusal here
never mutates `conn` before raising.
"""

from __future__ import annotations

__all__ = ["InputBindingError", "OrchestratorError", "UnsupportedEntryStateError"]


class OrchestratorError(Exception):
    """Base class for every typed error raised by `rtb.orchestrator`."""


class UnsupportedEntryStateError(OrchestratorError):
    """`run_candidate_pipeline()` was invoked with a candidate whose
    persisted `state` lies outside `{GENERATED .. MONTE_CARLO_PASSED}`
    (change `phase-9-compile-smoke-front` extended the entry contract
    down to `GENERATED`/`COMPILED`) -- no read or write is ever issued
    on `conn` before this is raised. Candidate GENERATION (the
    `IDEA -> GENERATED` edge) still carries no evidence this driver can
    input-bind, and is out of scope (a future generation orchestrator's
    job, not this one's)."""


class InputBindingError(OrchestratorError):
    """The candidate's persisted evidence chain does not bind to what
    this driver is about to use as a gate's real input -- e.g. no
    same-candidate, non-null-`backtest_id` `oos_results` row exists
    when the Monte Carlo step needs one to read the candidate's own
    real ingested OOS deals from. Fails closed rather than fabricating
    or falling back to a foreign/synthetic input."""
