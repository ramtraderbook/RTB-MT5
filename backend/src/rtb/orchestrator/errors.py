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
    "HandoffConflictError",
    "InputBindingError",
    "MagicNumberAllocationExhaustedError",
    "OrchestratorError",
    "UnsupportedEntryStateError",
    "UnusableRobustnessConfigError",
]


class OrchestratorError(Exception):
    """Base class for every typed error raised by `rtb.orchestrator`."""


class HandoffConflictError(OrchestratorError):
    """Another process owns the autonomous handoff for this design."""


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
    """One of the `--config` file's sections cannot build the structure
    the step that consults it needs, so that drive is refused up front
    rather than after the campaign has been committed to that config.

    THREE sections can raise this, and they do not all mean the same
    thing. The two parameter-grid sections -- `optimization` and
    `sensitivity`, whose steps are `BACKTESTED -> OPTIMIZED` and
    `WALK_FORWARD_PASSED -> SENSITIVITY_PASSED` -- cannot generate their
    grid for THIS candidate's effective parameters AS RESOLVED AT
    REFUSAL TIME. The third, `walk_forward` (change
    `orchestrator-walkforward-preflight`, step `OUT_OF_SAMPLE_PASSED ->
    WALK_FORWARD_PASSED`), is not a grid and not candidate-specific at
    all: it cannot build FOLD WINDOWS from the CAMPAIGN's own immutable
    dates and this config.

    The distinction matters to an operator reading the refusal, because
    a `walk_forward` refusal may be unfixable by ANY `--config` edit --
    an in-sample range shorter than the loosest constructible fold
    geometry is a property of the campaign's own immutable dates, and
    only a new campaign resolves it. The message says which case it is
    rather than assuming; see `driver._fold_refusal_remedy()`. Note this
    is a difference of DEGREE, not an absolute: a grid refusal can also
    be unfixable by config alone (an optimization config that declares
    axes which do not name numeric effective parameters cannot build its
    grid). A fixed plan declares no axes and instead builds its one-point
    grid, so no numeric parameter is required for that case. What is
    specific to `walk_forward` is that the blocking input is the
    CAMPAIGN's, not the candidate's.

    For `optimization` the refusal is EXACT: the dispatch loop re-resolves
    the same effective params before `_step_backtested()`, with nothing
    writing those params between, so a refused optimization grid would
    have failed no matter how often it was retried.

    For `sensitivity` from an entry state that has not yet traversed
    `BACKTESTED -> OPTIMIZED`, the refusal is one-directional rather than
    exact (change `orchestrator-sensitivity-reachable-params`). The real
    step runs on the post-optimization best params, which do not exist
    yet, so the perturbation grid is checked against EVERY point of the
    optimization grid -- the set the gate may select from. Passing
    therefore guarantees no reachable best point can make the real grid
    unbuildable; being refused does NOT prove the drive would have
    failed, because the gate selects one point and the offending one may
    not be it. The message names which grid point offended, so the
    refusal is actionable rather than merely conservative. That asymmetry
    is deliberate: this refusal precedes this driver's first write and is
    fixed by editing `--config`, whereas a post-pin failure wedges the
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
    the pinned config is CAMPAIGN-wide while the two GRID checks are
    CANDIDATE-specific, so for those the refusal guarantees only that
    the campaign's first driven candidate is compatible with the config
    being pinned. See `driver.verify_robustness_config_usable()` for the
    residual that leaves open, and why closing it is not attempted here.

    The `walk_forward` section (change
    `orchestrator-walkforward-preflight`) is the exception and carries
    NO such residual: fold geometry is a pure function of the campaign's
    own immutable `train_start_utc`/`oos_start_utc` and the config, with
    no candidate-specific input at all, so a campaign that passes it
    passes it for every candidate it will ever drive. Its absence was
    the worst of the three gaps, because `FoldWindowError` surfaces one
    edge LATER than either grid error -- at `OUT_OF_SAMPLE_PASSED`,
    after the campaign's single write-once out-of-sample look has
    already been spent, so unlike the grid wedges it cannot be escaped
    even by abandoning the candidate. And it needs no unusual input to
    reach: the SHIPPED DEFAULT `WalkForwardConfig` (`n_folds=5`,
    `min_fold_days=30`) is unbuildable for any in-sample range under
    150 days."""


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
