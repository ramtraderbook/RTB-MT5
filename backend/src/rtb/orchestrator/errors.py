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
    "UnusableRobustnessConfigError",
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


class UnusableRobustnessConfigError(OrchestratorError):
    """One of the `--config` file's two parameter-grid sections --
    `optimization` or `sensitivity` -- cannot generate its grid for THIS
    candidate's effective parameters AS RESOLVED AT REFUSAL TIME, so the
    step that consults it (`BACKTESTED -> OPTIMIZED` and
    `WALK_FORWARD_PASSED -> SENSITIVITY_PASSED` respectively) is refused
    up front rather than after the campaign has been committed to that
    config.

    For `optimization` that refusal is EXACT: `_step_backtested()`
    resolves the same effective params, with nothing writing between, so
    a refused optimization grid would have failed no matter how often it
    was retried. The `sensitivity` refusal carries no such guarantee from
    an entry state at or below `BACKTESTED` -- there the params checked
    are pre-optimization, while `_step_walk_forward_passed()` re-resolves
    post-optimization best params, so a value-dependent refusal (a
    declared `min_value`/`max_value` bound) can name a grid the real step
    would have built. Deliberate: the refusal costs nothing (it precedes
    this driver's first write) whereas a post-pin failure wedges the
    campaign for good.

    The raised message names the offending section verbatim;
    `driver.verify_robustness_config_usable()` checks only the sections
    whose step this candidate's entry state still has to reach, so a
    candidate resuming past a grid is never refused over a section it
    will never build.

    Raised BEFORE `CampaignRobustnessConfigRepository.put_once()` binds
    that config to the campaign write-once. Without this refusal the
    ordering is actively harmful rather than merely late: `put_once()`
    commits in its own short transaction, the dispatch loop then raises
    that section's own grid error (`OptimizationGridError` raised by
    `rtb.optimization.grid`, `GridSpecError` raised by
    `rtb.sensitivity.grid`; both are DEFINED in their package's own
    `errors` module), and the driver classifies it as a plain
    `INCONCLUSIVE` outcome -- which reads to an operator as "transient,
    retry later". Every retry is then refused by that same pinned row
    (`RobustnessConfigMismatchError`), and a corrected `--config` is
    refused too, so the campaign is unusable for good and only a NEW
    campaign recovers. The refusal reproduces on a config as ordinary as
    `"step": 1.0` against an int parameter: JSON `1` decodes to `int`
    (accepted) and `1.0` to `float` (refused by the deliberate base/step
    type check that BOTH grid modules carry, identically), so the whole
    trap turns on one decimal point.

    Scope, stated because it is narrower than the error name suggests:
    the pinned config is CAMPAIGN-wide while this check is
    CANDIDATE-specific, so it guarantees only that the campaign's first
    driven candidate is compatible with the config being pinned. See
    `driver.verify_robustness_config_usable()` for the residual that
    leaves open, and why closing it is not attempted here."""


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
