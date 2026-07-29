"""Typed errors for `rtb.orchestrator` (Phase 9a driver).

Fail-closed contract, mirroring every sibling package's own error
hierarchy (`rtb.campaign.errors`, `rtb.walkforward.errors`,
`rtb.sensitivity.errors`, `rtb.robustness.errors`): a refusal here
never mutates `conn` before raising.
"""

from __future__ import annotations

__all__ = [
    "ArtifactMissingError",
    "CandidateStagingError",
    "IdentityMismatchError",
    "InputBindingError",
    "MagicNumberAllocationExhaustedError",
    "OrchestratorError",
    "UnsupportedEntryStateError",
]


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


class IdentityMismatchError(OrchestratorError):
    """Raised by `bootstrap.resolve_strategy_identity()` (change
    `system-a-driver-cli`, design D4) when an ALREADY-REGISTERED
    `strategies` row for `(strategy_id, version)` disagrees with the
    caller-supplied `symbol`/`period`, or with an operator-supplied
    `--magic-number` override, on any of `symbol`/`timeframe`/
    `magic_number`. Refusing here, before any write, mirrors -- but
    deliberately does not reuse -- `rtb.storage.errors.
    StrategyBindingMismatchError`'s own check: without this refusal,
    the SAME contradiction would only surface later, as that exact
    error, the first time a backtest is ingested for this candidate."""


class MagicNumberAllocationExhaustedError(OrchestratorError):
    """Raised by `bootstrap.resolve_strategy_identity()` (change
    `system-a-driver-cli`, design D3) when every LAUNCHER-DERIVED
    `magic_number` candidate in the bounded allocation loop collided
    with an already-registered row (`DuplicateMagicNumberError`,
    `max_attempts` times in a row). Never raised for an
    operator-supplied `--magic-number`, which is refused immediately
    instead -- `DuplicateMagicNumberError` itself propagates unchanged,
    without a retry."""


class ArtifactMissingError(OrchestratorError):
    """Raised by `bootstrap.compose_candidate_artifacts()` (change
    `system-a-driver-cli`) when the artifact this candidate's entry
    state requires (`.mq5` for a `GENERATED` entry, `.ex5` for every
    later entry) does not exist on disk at its deterministic layout
    path. No filesystem mutation is ever attempted to "fix" this -- a
    missing artifact is always the caller's own binding error."""


class CandidateStagingError(OrchestratorError):
    """Raised by `bootstrap.stage_candidate_artifacts()` (change
    `orchestrator-candidate-staging`) when a candidate's workspace-
    rooted `.mq5`/`.ex5` pair cannot be safely staged into the approved
    research terminal's own directory tree -- the derived staging root
    does not itself resolve under `approved.path`'s own tree, or the
    candidate's project-directory name is empty, `.`/`..`, or a Windows
    reserved device name. Always raised BEFORE any filesystem mutation
    is attempted, mirroring `ArtifactMissingError`'s own fail-closed,
    no-attempted-fix discipline."""
