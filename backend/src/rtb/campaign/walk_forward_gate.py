"""The walk-forward gate adapter (change `campaign-walk-forward`, PR4,
task 13.1-13.3) -- a STRUCTURAL MIRROR of the post-Judgment-Day
`rtb.campaign.montecarlo_gate` (same guard order, same single-
transaction atomicity, same retry-safety guarantee), adapted for the
`OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED | CANDIDATE_REJECTED` edge
(spec `campaign-state-machine` delta, requirement "Monte Carlo and
Walk-Forward Gates Apply Configurable Pass Criteria"). No new states or
edges are introduced anywhere in this module --
`rtb.campaign.states.CANDIDATE_TRANSITIONS` already lists
`OUT_OF_SAMPLE_PASSED -> {WALK_FORWARD_PASSED, CANDIDATE_REJECTED}`;
this module only decides WHICH of those two edges applies, and persists
the evidence it decided from.

Like `montecarlo_gate.evaluate_monte_carlo_gate()`, this module does
NOT call `rtb.campaign.machine.transition()`: a gate evaluation never
generates new candidates, so this module issues its own guarded
UPDATEs directly for the candidate/campaign/evidence write sequence,
exactly one write sequence, ONE atomic unit. It DOES still call
`rtb.campaign.limits.enforce_campaign_limits()` directly, as a
standalone step BEFORE that atomic block -- exactly the same ordering
reasoning as `montecarlo_gate` (see that module's docstring, step 3,
for the exact "why this never produces a two-transaction half-state"
argument; it applies here unchanged).

`evaluate_walk_forward_gate()`'s guard/write sequence, in order:

  0. Candidate-ownership guard: `candidate.campaign_id == campaign.id`
     -- else `CandidateOwnershipError`, no mutation.
  0.4. Fail-loud guard (mirrors `montecarlo_gate`'s own guard order --
     fix, restores the module's originally-documented ordering): raises
     `RuntimeError` immediately -- before touching `conn` at all -- if
     `conn` is ALREADY inside an open transaction. Runs BEFORE every
     guard below that reads `conn` (the config-binding guard, step
     0.55), so a mis-nested call is refused before this module ever
     issues a read against a connection it does not know the
     transaction state of.
  0.5. Fold-confinement guard (defense-in-depth on the OOS-confinement
     invariant): every fold window in `result.fold_windows` AND every
     fold result in `result.fold_results` (the two collections this
     gate actually persists, as `fold_windows_json` and
     `fold_metrics_json` respectively) MUST be non-inverted
     (`from_date <= to_date`, FIX 5b, symmetric with the sensitivity
     gate's own `evaluation_from_utc <= evaluation_to_utc` check) AND
     MUST lie within `[campaign.train_start_utc, campaign.oos_start_utc)`
     -- else `FoldConfinementError`, no mutation. Pure, no DB access -- reads
     only the `campaign`/`result` values already in hand. A malformed
     `campaign.train_start_utc`/`oos_start_utc` or window/result date
     string is also caught here and re-raised as `FoldConfinementError`
     (never leaks `rtb.walkforward.errors.FoldWindowError`). This never
     trusts the caller-supplied `result` blindly: a wrong `oos_start`
     at fold-GENERATION time (before this gate is ever called) could
     otherwise persist OOS-crossing evidence and still drive
     `WALK_FORWARD_PASSED`; `rtb.walkforward.models.
     build_walk_forward_result()` separately rejects a `fold_windows`/
     `fold_results` length mismatch, so a caller cannot evade the
     `fold_windows` half of this check with an empty-or-confined
     `fold_windows` alongside an OOS-crossing `fold_results`.
  0.55. Config-binding guard (Judgment Day round-1 "Residual A"
     closure, `_validate_walk_forward_config_binding()`): the
     caller-supplied `config: WalkForwardConfig` MUST canonically equal
     the campaign's own persisted canonical `walk_forward_json`
     (`rtb.storage.campaigns.CampaignRobustnessConfigRepository`,
     migration 013) -- else `FoldConfinementError` (this gate's own
     defense-in-depth error type, reused rather than adding a new one),
     no mutation. Read-only (one config-row lookup), no other DB access.
     Mirrors the Monte-Carlo/sensitivity gates' own config-binding
     checks -- see `rtb.campaign.robustness_config_store` for the shared
     canonical-JSON serialization all three gates use.
  0.6. Aggregate-consistency guard (change `gate-aggregate-trust-
     hardening`, `_validate_walk_forward_aggregates()`): recomputes
     `build_walk_forward_result(result.fold_windows, result.fold_results)`
     -- the SAME pure builder, no formula reimplementation -- and
     rejects with `AggregateMismatchError` (exact frozen-dataclass
     equality, no tolerance) if the recompute does not equal the
     caller-supplied `result`. This gate MUST NOT gate on
     self-reported aggregates (`total_net_profit`,
     `profitable_fold_fraction`, `max_fold_profit_share`, etc.) alone
     -- a hand-set aggregate that the folds themselves do not produce
     must never drive `WALK_FORWARD_PASSED`. Pure, no DB access, no
     mutation. Never lets a `rtb.walkforward.errors.WalkForwardError`
     escape this module (same claim as the confinement guard above):
     laundered into `AggregateMismatchError`.
  2. The pass criterion is computed OUTSIDE any transaction -- a pure
     function of `result` alone (a `WalkForwardResult`), no DB access,
     no clock/random reads (spec `walk-forward-robustness`, requirement
     "Configurable, Deterministic Aggregate Pass Criterion").
  3. `enforce_campaign_limits(conn, campaign=campaign, usage=usage,
     now_utc=now_utc)` -- a STANDALONE step, called OUTSIDE and BEFORE
     the atomic block in step 4. Same mutually-exclusive-transactions
     argument as `montecarlo_gate` step 3.
  4. ONE `with transaction(conn):` block does ALL of the following:
       a. Re-reads the campaign's current `state` fresh from `conn` and
          requires `ACTIVE` -- else `CampaignClosedError`, no mutation.
       b. Re-reads the candidate's current `state` AND `campaign_id`
          fresh from `conn`: `state` must be `OUT_OF_SAMPLE_PASSED` --
          else `IllegalTransitionError`, no mutation; `campaign_id` must
          equal `campaign.id` -- else `CandidateOwnershipError`
          (Judgment Day Phase-9 audit round 2, item CF3, mirroring
          `rtb.campaign.optimization_gate`/`sensitivity_gate`'s own
          items 9/11 hardening -- the guard-0 ownership check above only
          trusts the CALLER-supplied `candidate` snapshot's own
          `campaign_id` field, not a fresh re-read).
       c. Looks up `(OUT_OF_SAMPLE_PASSED, target)` in
          `rtb.campaign.states.CANDIDATE_TRANSITIONS` -- else
          `IllegalTransitionError`, no mutation.
       d. Inserts the persisted `walk_forward_results` row
          (`rtb.storage.campaigns.WalkForwardResultRepository.insert()`,
          nesting-aware, JOINS this same block rather than opening its
          own transaction) -- FIRST, change `state-machine-structural-
          hardening`, while the candidate is still
          `OUT_OF_SAMPLE_PASSED`: satisfies the migration-008
          `walk_forward_results` BEFORE INSERT trigger, and guarantees
          the row already exists by the time step e's UPDATE runs into
          the migration-008 evidence-required BEFORE UPDATE trigger.
       e. `UPDATE candidates SET state = ? WHERE id = ? AND campaign_id
          = ?` -- the `AND campaign_id = ?` predicate (Judgment Day
          Phase-9 audit round 2, item CF3) re-asserts step b's ownership
          check as the CAS write predicate itself, not merely a
          pre-check; a 0-row UPDATE raises `CandidateOwnershipError`.
          Otherwise a plain UPDATE, so migration-002's
          `candidates_oos_passed_requires_passed_result`
          BEFORE UPDATE trigger and migration-008's evidence-required
          trigger both still fire and still require a same-campaign
          `passed=1` `oos_results` row (resp. `walk_forward_results`
          row) for the candidate to reach `WALK_FORWARD_PASSED` (or
          anything past it), exactly as it would if `transition()` had
          issued the UPDATE. The OOS write-once lock is never touched by
          this module (spec scenario "OOS-lock and state-binding
          semantics preserved").
       f. Appends the candidate's `transition_log` audit row.
       g. On FAIL only (spec `campaign-state-machine` delta, scenario
          "Walk-forward gate fails and rejects the campaign", mirroring
          `montecarlo_gate`'s failure branch and the general Phase 4
          rule "Pre-OOS Failures Are Per-Candidate; Post-OOS-Touch
          Failures Reject the Campaign"): `UPDATE campaigns SET state =
          'CAMPAIGN_REJECTED'` and appends the campaign-level audit
          row -- kept LAST.

Retry-safe by construction: every write in step 4 above lands in ONE
atomic unit, identical to `montecarlo_gate`'s own guarantee -- a
mid-write failure rolls back the candidate state, the campaign state,
the `walk_forward_results` row, AND every `transition_log` append
together; the candidate is left exactly where it started, still
`OUT_OF_SAMPLE_PASSED`, the campaign still `ACTIVE`, no orphaned
evidence row, no orphaned audit row.

Note: a `FoldExecutionError`/`InsufficientFoldTradesError`/
`FoldWindowError` raised by `rtb.walkforward.folds.generate_fold_windows()`
or `rtb.walkforward.runner.run_walk_forward()` NEVER reaches this
module at all -- those are INCONCLUSIVE orchestration failures (design
decision 3), raised entirely within `rtb.walkforward`, before a caller
ever has a `WalkForwardResult` to pass to this gate. This gate only
ever sees a CONCLUSIVE, fully-aggregated `WalkForwardResult` -- it has
no knowledge of, and performs no handling for, per-fold execution
failures.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    FoldConfinementError,
    IllegalTransitionError,
    WalkForwardEvidenceError,
    _raise_if_aggregate_mismatch,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.robustness_config_store import canonical_config_json
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.serialization import canonical_json_matches, sanitize_non_finite
from rtb.storage.campaigns import (
    Campaign,
    CampaignRobustnessConfigRepository,
    Candidate,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.db import transaction
from rtb.walkforward.config import (
    DEFAULT_MAX_FOLD_PROFIT_SHARE,
    DEFAULT_MIN_PROFITABLE_FOLD_FRACTION,
    WalkForwardConfig,
)
from rtb.walkforward.errors import WalkForwardError
from rtb.walkforward.folds import generate_fold_windows, parse_utc_date
from rtb.walkforward.models import WalkForwardResult, build_walk_forward_result

__all__ = [
    "WalkForwardCriterion",
    "default_walk_forward_criterion",
    "evaluate_walk_forward_gate",
    "walk_forward_criterion",
    "walk_forward_criterion_from_config",
]

WalkForwardCriterion = Callable[[WalkForwardResult], bool]
"""A pure `(result) -> passed` function -- no DB access, no clock/
random reads (spec `walk-forward-robustness`, requirement
"Configurable, Deterministic Aggregate Pass Criterion")."""


def default_walk_forward_criterion(result: WalkForwardResult) -> bool:
    """DEFAULT stability criterion (design decision 2): AND of
    `profitable_fold_fraction >= DEFAULT_MIN_PROFITABLE_FOLD_FRACTION`,
    `total_net_profit > 0`, `max_fold_profit_share <=
    DEFAULT_MAX_FOLD_PROFIT_SHARE` -- the SAME named constants
    `WalkForwardConfig` uses for its own field defaults
    (`rtb.walkforward.config`), so the default criterion and the
    default config can never drift apart into duplicated bare literals.
    3-of-5 tolerates <= 2 adverse-regime folds but rejects coin-flips;
    the dominance bound targets exactly the "one lucky window carries
    the result" failure mode; AND-composed = fail-closed."""
    return (
        result.profitable_fold_fraction >= DEFAULT_MIN_PROFITABLE_FOLD_FRACTION
        and result.total_net_profit > 0
        and result.max_fold_profit_share <= DEFAULT_MAX_FOLD_PROFIT_SHARE
    )


def walk_forward_criterion(
    min_profitable_fraction: float, max_profit_share: float
) -> WalkForwardCriterion:
    """Build a criterion applying ONLY the caller's own configured
    thresholds (spec `walk-forward-robustness`, requirement "Criterion
    is deterministic and campaign-configurable") -- `total_net_profit >
    0` remains a fixed part of every criterion this factory produces
    (a campaign can never opt out of requiring a net-positive result;
    only the profitable-fraction and dominance thresholds are
    configurable), mirroring `rtb.campaign.montecarlo_gate.
    monte_carlo_criterion_with_ruin_ceiling()`'s "campaign opts in to
    its OWN thresholds" shape.

    Raises `WalkForwardError` -- fail-closed, mirroring
    `WalkForwardConfig.__post_init__`'s own range validation -- if
    either `min_profitable_fraction` or `max_profit_share` is outside
    `(0, 1]`. Without this, a caller accidentally passing e.g. `1.5`
    would silently degrade the gate to only checking
    `total_net_profit > 0`, defeating the dominance bound entirely."""
    if not (0.0 < min_profitable_fraction <= 1.0):
        raise WalkForwardError(
            "walk_forward_criterion(): min_profitable_fraction must be within "
            f"(0, 1], got {min_profitable_fraction!r}"
        )
    if not (0.0 < max_profit_share <= 1.0):
        raise WalkForwardError(
            "walk_forward_criterion(): max_profit_share must be within (0, 1], "
            f"got {max_profit_share!r}"
        )

    def _criterion(result: WalkForwardResult) -> bool:
        return (
            result.profitable_fold_fraction >= min_profitable_fraction
            and result.total_net_profit > 0
            and result.max_fold_profit_share <= max_profit_share
        )

    return _criterion


def walk_forward_criterion_from_config(config: WalkForwardConfig) -> WalkForwardCriterion:
    """Build a criterion FROM a `WalkForwardConfig`'s own
    `min_profitable_fold_fraction`/`max_fold_profit_share` fields --
    the fix that makes those two fields actually CONSUMED by production
    code (previously validated at construction time but read by
    nothing): a campaign configuring stricter-than-default thresholds
    on its `WalkForwardConfig` now actually gets them enforced here,
    instead of every gate silently falling back to
    `default_walk_forward_criterion()`'s fixed constants."""
    return walk_forward_criterion(
        config.min_profitable_fold_fraction, config.max_fold_profit_share
    )


def _validate_fold_confinement(campaign: Campaign, result: WalkForwardResult) -> None:
    """Cross-validate EVERY collection of dates `evaluate_walk_forward_gate()`
    goes on to persist -- both `result.fold_windows` (persisted as
    `fold_windows_json`) AND `result.fold_results` (persisted as
    `fold_metrics_json`, via each `FoldResult`'s own `from_date`/
    `to_date`) -- against `campaign`'s OWN persisted
    `train_start_utc`/`oos_start_utc`; pure, no DB access, no mutation.
    Raises `FoldConfinementError` on the first violating window or fold
    result (spec `walk-forward-robustness`, requirement "In-Sample Fold
    Confinement Is Load-Bearing" -- defense-in-depth:
    `generate_fold_windows()` already enforces this at generation time,
    and `build_walk_forward_result()` already rejects a `fold_windows`/
    `fold_results` length mismatch, but this gate must not blindly
    trust a caller-supplied `result` on EITHER collection it persists).

    Never lets a `rtb.walkforward.errors.FoldWindowError` escape this
    module (module docstring's own claim): `parse_utc_date()` raises
    that type -- NOT a `rtb.campaign.CampaignError` -- on a malformed or
    non-UTC `campaign.train_start_utc`/`oos_start_utc` or window/result
    date string; caught here and re-raised as the campaign-typed
    `FoldConfinementError` so every caller catching `CampaignError` for
    gate refusals actually catches this one too."""
    try:
        train_start = parse_utc_date(campaign.train_start_utc)
        oos_start = parse_utc_date(campaign.oos_start_utc)
        for window in result.fold_windows:
            from_date = parse_utc_date(window.from_date)
            to_date = parse_utc_date(window.to_date)
            if from_date > to_date:
                raise FoldConfinementError(
                    f"fold {window.index} window is inverted: from_date "
                    f"({window.from_date!r}) is after to_date ({window.to_date!r}) -- "
                    "refusing to persist this evidence as a walk-forward evaluation "
                    "(FIX 5b)"
                )
            if from_date < train_start or to_date >= oos_start:
                raise FoldConfinementError(
                    f"fold {window.index} ({window.from_date}..{window.to_date}) falls "
                    f"outside campaign {campaign.campaign_id!r}'s own confinement bounds "
                    f"[{campaign.train_start_utc!r}, {campaign.oos_start_utc!r}) -- "
                    "refusing to persist this evidence as a walk-forward evaluation"
                )
        for fold in result.fold_results:
            from_date = parse_utc_date(fold.from_date)
            to_date = parse_utc_date(fold.to_date)
            if from_date > to_date:
                raise FoldConfinementError(
                    f"fold result {fold.index} window is inverted: from_date "
                    f"({fold.from_date!r}) is after to_date ({fold.to_date!r}) -- "
                    "refusing to persist this evidence as a walk-forward evaluation "
                    "(FIX 5b)"
                )
            if from_date < train_start or to_date >= oos_start:
                raise FoldConfinementError(
                    f"fold result {fold.index} ({fold.from_date}..{fold.to_date}) falls "
                    f"outside campaign {campaign.campaign_id!r}'s own confinement bounds "
                    f"[{campaign.train_start_utc!r}, {campaign.oos_start_utc!r}) -- "
                    "refusing to persist this evidence as a walk-forward evaluation"
                )
    except WalkForwardError as exc:
        raise FoldConfinementError(
            f"campaign {campaign.campaign_id!r}'s own train_start_utc/oos_start_utc "
            "bounds, or a fold window/result date on the supplied WalkForwardResult, "
            f"could not be parsed as a contractually-UTC date: {exc}"
        ) from exc


def _validate_fold_windows_are_the_generated_ones(
    campaign: Campaign, config: WalkForwardConfig, result: WalkForwardResult
) -> None:
    """Regenerate the fold windows from the campaign's own immutable
    dates plus the now-TRUSTED config, and require the caller's
    `fold_windows` to equal them exactly (change
    `audit-queue-hardening`).

    WHAT THIS CLOSES. `_validate_fold_confinement()` above checks each
    window is non-inverted and inside `[train_start, oos_start)`. It
    never regenerates, and nothing checked fold COUNT, LENGTH,
    DISJOINTNESS or COVERAGE. `build_walk_forward_result()` only pins
    `fold_windows[i]` against `fold_results[i]`, not against the
    campaign. So five copies of ONE cherry-picked in-sample week --
    every window identical, `fraction=1.0`, `dominance=0.2` -- were
    accepted as walk-forward evidence and drove a candidate to
    `WALK_FORWARD_PASSED`, with the forged windows persisted verbatim
    into `fold_windows_json`. Whatever that measures, it is not
    walk-forward: the whole point is DISJOINT successive periods.

    Mirrors `sensitivity_gate._validate_sensitivity_evidence()`'s FIX 2,
    which closed the identical hole by calling
    `generate_perturbation_grid()` and requiring exact equality. That
    precedent is why this is a regenerate-and-compare rather than a
    hand-written "are these disjoint?" predicate: the generator IS the
    definition, so a re-implementation could drift from it, and any
    property this check needs is one the generator already enforces.

    Defense in depth only. The honest driver
    (`orchestrator.driver._step_out_of_sample_passed`) always calls
    `generate_fold_windows()` itself, so no sanctioned path can fail
    this. That is exactly what a guard on caller-supplied evidence is
    for -- the module's own docstring says it "never trusts the
    caller-supplied `result` blindly", and this is the part of that
    claim which was not yet true."""
    # Laundered, like every sibling guard in this module: a campaign
    # whose pinned config cannot build windows at all must not leak a
    # `rtb.walkforward` error type out of a gate whose callers catch
    # `CampaignError`. Unreachable via the honest driver, which
    # preflights buildability -- but this gate is a public API.
    try:
        expected = generate_fold_windows(
            campaign.train_start_utc, campaign.oos_start_utc, config
        )
    except WalkForwardError as exc:
        raise WalkForwardEvidenceError(
            f"campaign {campaign.campaign_id!r}'s pinned walk_forward config cannot "
            f"build fold windows for its own dates ({exc}) -- no evidence can be "
            "validated against a geometry that does not exist"
        ) from exc
    actual = tuple(result.fold_windows)
    if len(actual) != len(expected) or any(
        (window.index, window.from_date, window.to_date)
        != (reference.index, reference.from_date, reference.to_date)
        for window, reference in zip(actual, expected, strict=True)
    ):
        raise WalkForwardEvidenceError(
            f"walk-forward evidence for campaign {campaign.campaign_id!r} declares "
            f"{len(actual)} fold window(s) that are not the ones this campaign's "
            f"dates and its pinned config generate ({len(expected)} expected). "
            "The windows are regenerated here rather than merely range-checked, "
            "because confinement alone accepts repeated or overlapping windows -- "
            "five copies of one cherry-picked week sit inside the in-sample range "
            "just as happily as five disjoint ones, and only the second is "
            "walk-forward evidence. "
            f"expected={[(w.index, w.from_date, w.to_date) for w in expected]!r} "
            f"got={[(w.index, w.from_date, w.to_date) for w in actual]!r}"
        )


def _validate_walk_forward_config_binding(
    conn: sqlite3.Connection, campaign: Campaign, config: WalkForwardConfig
) -> None:
    """Config-binding guard (Judgment Day round-1 "Residual A" closure,
    `rtb.campaign.robustness_config_store`): binds the caller-supplied
    `config` to the campaign's own persisted canonical robustness config
    (`rtb.storage.campaigns.CampaignRobustnessConfigRepository`,
    migration 013) -- requires a persisted row to exist for `campaign`
    and `canonical_config_json(config)` to exactly equal that row's own
    `walk_forward_json` -- else `FoldConfinementError` (reusing this
    gate's own defense-in-depth error type, mirroring
    `MonteCarloEvidenceError`'s and `SensitivityEvidenceError`'s own
    config-binding checks), no mutation. Read-only (one config-row
    lookup), no other DB access.

    Without this guard, a caller could pass a `WalkForwardConfig` that
    disagrees with the campaign's own declared config -- e.g. a looser
    `min_profitable_fold_fraction`/`max_fold_profit_share` fed to
    `walk_forward_criterion_from_config()` -- and this gate would have
    no way to detect it: unlike the sensitivity/optimization gates,
    `evaluate_walk_forward_gate()` never regenerates fold windows FROM
    `config` (fold windows are generated once, upstream, by `rtb.
    walkforward.folds.generate_fold_windows()`), so `config` was
    previously pure pass-through with no persisted config to bind
    against at all.

    Never lets a `rtb.storage`/`rtb.campaign` internal escape this
    module -- `CampaignRobustnessConfigRepository.get()` performs a
    single parameterized `SELECT`, raising nothing of its own on a
    missing row (returns `None`, handled explicitly below)."""
    persisted_config = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    if persisted_config is None:
        raise FoldConfinementError(
            f"campaign {campaign.campaign_id!r} has no persisted canonical robustness "
            "config row -- refusing to evaluate walk-forward evidence against an "
            "unbound config"
        )
    if not canonical_json_matches(
        canonical_config_json(config), persisted_config.walk_forward_json
    ):
        raise FoldConfinementError(
            f"campaign {campaign.campaign_id!r}'s caller-supplied WalkForwardConfig "
            "does not canonically equal its own persisted canonical walk_forward "
            "config -- refusing to evaluate against an unbound or altered config"
        )


def _validate_walk_forward_aggregates(candidate: Candidate, result: WalkForwardResult) -> None:
    """Aggregate-consistency guard (change `gate-aggregate-trust-
    hardening`): recompute ground truth via the existing pure builder
    `build_walk_forward_result(result.fold_windows, result.fold_results)`
    -- no formula reimplementation -- and raise `AggregateMismatchError`
    if the recompute does not equal `result` (NaN-aware field-by-field
    equality via the shared `rtb.campaign.errors.
    _raise_if_aggregate_mismatch()` helper -- Fix 2/Fix 6). Pure, no DB
    access, no mutation; runs BEFORE any state mutation (module
    docstring step 0.6).

    Never lets a `rtb.walkforward.errors.WalkForwardError` (e.g.
    `FoldWindowError` on an empty or length-mismatched `fold_results`)
    escape this module -- laundered into `AggregateMismatchError`,
    mirroring `_validate_fold_confinement()`'s own type-laundering
    discipline."""
    try:
        fresh = build_walk_forward_result(result.fold_windows, result.fold_results)
    except WalkForwardError as exc:
        raise AggregateMismatchError(
            f"walk-forward aggregate-consistency guard for candidate "
            f"{candidate.candidate_id!r}: the supplied WalkForwardResult could not be "
            f"recomputed from its own fold_windows/fold_results: {exc}"
        ) from exc

    _raise_if_aggregate_mismatch("walk-forward", candidate.candidate_id, fresh, result)


def evaluate_walk_forward_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: WalkForwardResult,
    config: WalkForwardConfig,
    usage: CampaignUsage,
    now_utc: str,
    provenance_json: str,
    provenance_sha256: str,
    criterion: WalkForwardCriterion = default_walk_forward_criterion,
    reason: str = "",
) -> Candidate:
    """Evaluate `candidate` (which MUST be `OUT_OF_SAMPLE_PASSED`)
    against `result` using `criterion` (default:
    `default_walk_forward_criterion`), drive the resulting
    `WALK_FORWARD_PASSED`/`CANDIDATE_REJECTED` transition, and persist
    the evaluation. Returns the updated `Candidate` on success.

    `config` is REQUIRED (Judgment Day round-1 "Residual A" closure,
    mirroring the sensitivity/Monte-Carlo gates' own required-config
    pattern): it is bound to the campaign's own persisted canonical
    robustness config by `_validate_walk_forward_config_binding()` --
    a caller MUST forward the campaign's own configured
    `WalkForwardConfig` here, the SAME one `run_walk_forward()` was
    dispatched with (and the SAME one `criterion`, when built via
    `walk_forward_criterion_from_config(config)`, was derived from --
    the caller is responsible for keeping the two consistent; this gate
    does not itself re-derive `criterion` from `config`). See that
    guard's own docstring for the exact binding this closes.

    `usage` is checked against `campaign`'s six limits via
    `rtb.campaign.limits.enforce_campaign_limits()`, called as a
    STANDALONE step BEFORE this function's own atomic write block (see
    the module docstring for the exact ordering and why it never
    produces a two-transaction half-state). A violated limit rejects
    the campaign and this function lets `CampaignLimitExceededError`
    propagate; the candidate is left untouched at `OUT_OF_SAMPLE_PASSED`.

    See the module docstring for the exact guard/write-sequence order
    and the retry-safety guarantee."""
    if (
        hashlib.sha256(provenance_json.encode()).hexdigest() != provenance_sha256
        or json.dumps(json.loads(provenance_json), sort_keys=True, separators=(",", ":"))
        != provenance_json
    ):
        raise WalkForwardEvidenceError("walk-forward provenance is not canonical or hash-bound")

    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): walk-forward gate evaluation refused"
        )

    if conn.in_transaction:
        raise RuntimeError(
            "evaluate_walk_forward_gate() must be called OUTSIDE any transaction "
            "already open on `conn` -- it opens its own single `with "
            "transaction(conn):` block for the whole candidate/campaign/evidence "
            "write sequence; calling this function from inside a caller's own "
            "open transaction would silently fold this call's writes into a "
            "transaction it does not own instead of failing loudly, immediately, "
            "here"
        )

    _validate_fold_confinement(campaign, result)

    _validate_walk_forward_config_binding(conn, campaign, config)

    # Ordering is load-bearing: this runs AFTER the binding above, which
    # is what makes `config` trusted. Regenerating from an unverified
    # config would only prove the caller is self-consistent.
    _validate_fold_windows_are_the_generated_ones(campaign, config, result)

    _validate_walk_forward_aggregates(candidate, result)

    passed = bool(criterion(result))
    target = CandidateState.WALK_FORWARD_PASSED if passed else CandidateState.CANDIDATE_REJECTED
    effective_reason = reason or ("walkforward:passed" if passed else "walkforward:rejected")

    # STANDALONE step, OUTSIDE and BEFORE the atomic block below -- see
    # the module docstring (step 3) and `montecarlo_gate`'s own
    # docstring (step 3) for why this can never leave a half-written
    # state spanning the two transactions.
    enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=now_utc)

    with transaction(conn):
        # Structural guards, re-checked HERE against `conn` fresh --
        # never against the `campaign`/`candidate` snapshots the caller
        # passed in -- and BEFORE any UPDATE/INSERT in this block, so a
        # guard failure leaves `conn` with nothing to roll back and no
        # mutation of any kind ever reaches disk.
        campaign_row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        fresh_campaign_state = campaign_row[0] if campaign_row is not None else None
        if fresh_campaign_state is None or (
            CampaignState(fresh_campaign_state) is not CampaignState.ACTIVE
        ):
            raise CampaignClosedError(
                f"campaign {campaign.campaign_id!r} is {fresh_campaign_state!r}, not "
                "ACTIVE: no walk-forward evaluation accepted"
            )

        candidate_row = conn.execute(
            "SELECT state, campaign_id FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        fresh_candidate_state, fresh_campaign_id = (
            candidate_row if candidate_row is not None else (None, None)
        )
        if fresh_candidate_state is None or CandidateState(fresh_candidate_state) not in {
            CandidateState.OPTIMIZED,
            CandidateState.OUT_OF_SAMPLE_PASSED,
        }:
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r} is {fresh_candidate_state!r}, not "
                "OPTIMIZED or OUT_OF_SAMPLE_PASSED: walk-forward gate requires that state "
                "-- without this guard a candidate at almost any other "
                "non-terminal state could reach CANDIDATE_REJECTED through this "
                "function too, which is not this gate's job to decide"
            )
        if fresh_campaign_id != campaign.id:
            # Judgment Day Phase-9 audit round 2, item CF3 (mirrors items
            # 9/11's identical hardening in `rtb.campaign.
            # optimization_gate`/`sensitivity_gate`, itself mirroring
            # `rtb.campaign.machine.transition()`'s own hardened CAS):
            # the guard-0 ownership check at the top of this function
            # only trusts the CALLER-supplied `candidate` snapshot's own
            # `campaign_id` field, not a fresh re-read. Re-reading
            # `campaign_id` fresh, INSIDE this same transaction, and
            # comparing it against the trusted `campaign.id` closes that
            # gap; the terminal UPDATE below independently re-asserts the
            # same predicate in its own WHERE clause as defense-in-depth.
            raise CandidateOwnershipError(
                f"candidate {candidate.candidate_id!r}'s campaign_id is "
                f"{fresh_campaign_id!r}, not {campaign.id!r} (campaign "
                f"{campaign.campaign_id!r}'s own row id): refusing this stale/forged-"
                "snapshot walk-forward evaluation"
            )

        current = CandidateState(fresh_candidate_state)
        persist_only = current is CandidateState.OPTIMIZED and passed
        legal_targets = CANDIDATE_TRANSITIONS[current]
        if not persist_only and target not in legal_targets:
            raise IllegalTransitionError(
                f"{current.value} -> {target.value} is not a legal candidate transition "
                f"(legal targets from {current.value}: "
                f"{sorted(s.value for s in legal_targets) or 'none (terminal state)'})"
            )

        # Evidence INSERT happens FIRST, while the candidate is still
        # OUT_OF_SAMPLE_PASSED (change `state-machine-structural-
        # hardening`, mirroring `record_oos_result()`/the approval
        # gate's insert-before-update discipline): this satisfies the
        # migration-008 `walk_forward_results` BEFORE INSERT trigger,
        # which requires the candidate to be in its exact PRIOR state at
        # insert time, and guarantees the row already exists (same-
        # transaction visibility) by the time the candidate UPDATE below
        # runs into the migration-008 evidence-required BEFORE UPDATE
        # trigger on `WALK_FORWARD_PASSED`.
        fold_windows_json = _fold_windows_json(result)
        fold_metrics_json = _fold_metrics_json(result)
        repository = WalkForwardResultRepository(conn)
        existing = repository.get(candidate.id)
        identity = (
            fold_windows_json, fold_metrics_json,
            result.profitable_fold_fraction, result.max_fold_profit_share,
            passed, provenance_json, provenance_sha256,
        )
        if existing is None:
            repository.insert(
                candidate_id=candidate.id,
                fold_windows_json=fold_windows_json,
                fold_metrics_json=fold_metrics_json,
                profitable_fold_fraction=result.profitable_fold_fraction,
                max_fold_profit_share=result.max_fold_profit_share,
                passed=passed,
                provenance_json=provenance_json,
                provenance_sha256=provenance_sha256,
                recorded_at_utc=now_utc,
            )
        elif identity != (
            existing.fold_windows_json,
            existing.fold_metrics_json,
            existing.profitable_fold_fraction,
            existing.max_fold_profit_share,
            existing.passed,
            existing.provenance_json,
            existing.provenance_sha256,
        ):
            raise WalkForwardEvidenceError("persisted walk-forward evidence is not identical")

        if persist_only:
            return candidate
        update_cursor = conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ? AND campaign_id = ?",
            (target.value, candidate.id, campaign.id),
        )
        if update_cursor.rowcount != 1:
            # Defense-in-depth mirror of the fresh-re-read ownership
            # guard above (item CF3): the WHERE clause's own
            # `campaign_id = ?` predicate is the actual CAS enforcement
            # -- a candidate whose real, live `campaign_id` differs from
            # `campaign.id` is never mutated by this UPDATE, regardless
            # of what the pre-checks above concluded from an earlier
            # read.
            raise CandidateOwnershipError(
                f"candidate {candidate.candidate_id!r} (row id {candidate.id!r}) was "
                f"not updated (0 rows affected) by the walk-forward-gate UPDATE scoped "
                f"to campaign {campaign.campaign_id!r} (row id {campaign.id!r}): "
                "campaign_id mismatch or concurrent modification at write time"
            )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state=current.value,
            to_state=target.value,
            reason=effective_reason,
            occurred_at_utc=now_utc,
        )

        if not passed and current is CandidateState.OUT_OF_SAMPLE_PASSED:
            # FAIL path: post-OOS-touch failure also rejects the campaign
            # (spec `campaign-state-machine` delta, scenario "Walk-forward
            # gate fails and rejects the campaign") -- kept LAST, same
            # transaction as the candidate write and the result insert
            # above.
            conn.execute(
                "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?",
                (campaign.id,),
            )
            TransitionLogRepository(conn).append(
                campaign_id=campaign.id,
                candidate_id=None,
                from_state=fresh_campaign_state,
                to_state="CAMPAIGN_REJECTED",
                reason=effective_reason,
                occurred_at_utc=now_utc,
            )

    return Candidate(
        id=candidate.id,
        campaign_id=candidate.campaign_id,
        candidate_id=candidate.candidate_id,
        state=target.value,
        params_json=candidate.params_json,
        lineage_strategy_id=candidate.lineage_strategy_id,
        generation=candidate.generation,
        optimization_passes=candidate.optimization_passes,
        parameter_count=candidate.parameter_count,
        complexity_score=candidate.complexity_score,
        created_at_utc=candidate.created_at_utc,
    )


def _fold_windows_json(result: WalkForwardResult) -> str:
    # `FoldWindow.to_dict()` carries no float fields today (`index`/
    # `from_date`/`to_date` only) -- sanitized anyway for defense-in-
    # depth consistency with `_fold_metrics_json()` below (item RC2).
    sanitized = [sanitize_non_finite(window.to_dict()) for window in result.fold_windows]
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))


def _fold_metrics_json(result: WalkForwardResult) -> str:
    # Judgment Day Phase-9 audit round 2, item RC2 (sibling of item 8's
    # `_scores_json` treatment in `rtb.campaign.optimization_gate`):
    # `net_profit`/`profit_factor`/`expected_payoff`/`max_drawdown`/
    # `max_drawdown_percent` are ordinary `BacktestReport.metrics`-
    # derived floats, never guaranteed finite by any upstream guard --
    # a corrupted/degenerate fold metric would otherwise persist a bare
    # `NaN`/`Infinity` token (invalid strict JSON) with default
    # `allow_nan=True`.
    sanitized = [sanitize_non_finite(fold.to_dict()) for fold in result.fold_results]
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))
