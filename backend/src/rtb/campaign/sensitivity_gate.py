"""The sensitivity gate adapter (change `campaign-sensitivity`, PR4,
tasks 13.1-13.4) -- a STRUCTURAL MIRROR of
`rtb.campaign.walk_forward_gate` (same guard order, same single-
transaction atomicity, same retry-safety guarantee), adapted for the
`WALK_FORWARD_PASSED -> SENSITIVITY_PASSED | CANDIDATE_REJECTED` edge
(spec `campaign-state-machine` delta, requirement "Monte Carlo,
Walk-Forward, and Sensitivity Gates Apply Configurable Pass Criteria").
No new states or edges are introduced anywhere in this module --
`rtb.campaign.states.CANDIDATE_TRANSITIONS` already lists
`WALK_FORWARD_PASSED -> {SENSITIVITY_PASSED, CANDIDATE_REJECTED}`; this
module only decides WHICH of those two edges applies, and persists the
evidence it decided from.

Like `walk_forward_gate.evaluate_walk_forward_gate()`, this module does
NOT call `rtb.campaign.machine.transition()`: a gate evaluation never
generates new candidates, so this module issues its own guarded UPDATEs
directly for the candidate/campaign/evidence write sequence, exactly one
write sequence, ONE atomic unit. It DOES still call
`rtb.campaign.limits.enforce_campaign_limits()` directly, as a
standalone step BEFORE that atomic block -- exactly the same ordering
reasoning as `montecarlo_gate`/`walk_forward_gate` (see either module's
docstring for the exact "why this never produces a two-transaction
half-state" argument; it applies here unchanged).

`evaluate_sensitivity_gate()`'s guard/write sequence, in order:

  0. Candidate-ownership guard: `candidate.campaign_id == campaign.id`
     -- else `CandidateOwnershipError`, no mutation.
  0.4. Fail-loud guard (mirrors `montecarlo_gate`'s/`walk_forward_
     gate`'s own guard order -- fix, restores the module's
     originally-documented ordering): raises `RuntimeError` immediately
     -- before touching `conn` at all -- if `conn` is ALREADY inside an
     open transaction. Runs BEFORE the evidence guard below (step 0.5),
     which reads `conn` for its own config-binding lookup, so a
     mis-nested call is refused before this module ever issues a read
     against a connection it does not know the transaction state of.
  0.5. Sensitivity-evidence guard (defense-in-depth on the
     evidence-binding + OOS-confinement invariants,
     `_validate_sensitivity_evidence()`): the caller-supplied
     `SensitivityResult`'s `base_params` MUST equal the candidate's own
     parsed `params_json`, AND regenerating `rtb.sensitivity.grid.
     generate_perturbation_grid(candidate_params, config)` from that
     SAME candidate params plus the TRUSTED `SensitivityConfig` MUST
     produce a grid EQUAL to `result.grid_points` (FIX 2, mirroring
     `optimization_gate`'s own regenerate-and-compare guard -- a
     STRONGER, whole-grid structural bind than the per-point single-key
     OAT diff check below, which only ever bounds each non-baseline
     point's own param set, never the grid's declared axes/step/
     n_steps/order as a whole; see `_validate_sensitivity_evidence()`'s
     own inline comment for the documented residual trust boundary this
     does NOT close), AND grid point 0 MUST be the baseline
     (`param_name is None`) with `params == base_params`, AND every
     non-baseline grid point MUST differ from `base_params` in AT MOST
     ONE key -- zero is allowed (a float-precision edge can legitimately
     round a perturbed value back to `base`) but never more than one, and
     when exactly one key differs it MUST equal the point's own declared
     `param_name` (a genuine OAT perturbation of the bound baseline, not an
     arbitrary param set), AND `grid_points`/`point_results` MUST
     correspond one-to-one, AND the caller-supplied evaluation window
     (`evaluation_from_utc`/`evaluation_to_utc`) MUST be non-inverted
     (`evaluation_from_utc <= evaluation_to_utc`) AND lie within
     `[campaign.train_start_utc, campaign.oos_start_utc)` -- else
     `SensitivityEvidenceError`, no mutation. STALE CLAIM CORRECTED
     (fix): this guard is no longer "pure, no DB access" -- it now also
     performs a read-only `campaign_robustness_configs` config-row
     lookup (Judgment Day round-1 "Residual A" closure, below) alongside
     reading the `campaign`/`candidate`/`result` values already in hand.
     A malformed `campaign.train_start_utc`/`oos_start_utc`,
     evaluation-window date string, or `candidate.params_json` is also
     caught here and re-raised as `SensitivityEvidenceError` (never
     leaks `rtb.walkforward.errors.WalkForwardError`,
     `rtb.sensitivity.errors.SensitivityError`, or
     `json.JSONDecodeError`). This never trusts the caller-supplied
     `result` blindly: without the `base_params` check, a grid computed
     around a DIFFERENT candidate's optimum could still drive
     `SENSITIVITY_PASSED`; without the per-point OAT-binding check, a
     result with correct `base_params` but `grid_points` computed around
     a DIFFERENT optimum could still pass every other guard (the
     `fold_metrics_json` walk-forward round-2 lesson, applied here);
     without the window check, a caller could re-run sensitivity over a
     window that touches the locked OOS range and still persist it as a
     passing evaluation (mirrors
     `walk_forward_gate._validate_fold_confinement()`'s reasoning
     exactly, adapted for sensitivity's single shared in-sample window
     instead of N per-fold windows).
  0.6. Aggregate-consistency guard (change `gate-aggregate-trust-
     hardening`, `_validate_sensitivity_aggregates()`): `max_neighbor_
     profit_degradation` is a REQUIRED keyword-only parameter of
     `evaluate_sensitivity_gate()` (Fix 1, no default -- a campaign
     configuring a non-default `SensitivityConfig.max_neighbor_profit_
     degradation` that a caller forgets to forward would otherwise
     silently recompute against the WRONG threshold and false-reject
     every honest result). This guard validates the TRUSTED value is
     within `(0, 1]` fail-closed FIRST -- raising a plain `ValueError`
     (Fix 4: an out-of-range trusted threshold is a caller/config
     programming error, not a result-aggregate mismatch) -- then
     recomputes `build_sensitivity_result(result.base_params,
     result.grid_points, result.point_results, max_neighbor_profit_
     degradation=<trusted>)` -- NEVER `result.neighbor_degradation_
     threshold` -- and rejects with `AggregateMismatchError`
     (NaN-aware field-by-field equality via the shared
     `rtb.campaign.errors._raise_if_aggregate_mismatch()` helper) if
     the recompute does not equal the caller-supplied `result`.
     Because the recomputed threshold equals the TRUSTED value, this
     same equality check also closes the "inflated self-reported
     `neighbor_degradation_threshold`" gap: a caller cannot buy a pass
     by inflating that field alone. Pure, no DB access, no mutation.
     Never lets a `rtb.sensitivity.errors.SensitivityError` (covers
     `GridSpecError`) escape this module -- laundered into
     `AggregateMismatchError`.
  2. The pass criterion is computed OUTSIDE any transaction -- a pure
     function of `result` alone (a `SensitivityResult`), no DB access,
     no clock/random reads (spec `parameter-sensitivity-robustness`,
     requirement "Configurable, Deterministic Aggregate Pass
     Criterion").
  3. `enforce_campaign_limits(conn, campaign=campaign, usage=usage,
     now_utc=now_utc)` -- a STANDALONE step, called OUTSIDE and BEFORE
     the atomic block in step 4. Same mutually-exclusive-transactions
     argument as `montecarlo_gate`/`walk_forward_gate` step 3.
  4. ONE `with transaction(conn):` block does ALL of the following:
       a. Re-reads the campaign's current `state` fresh from `conn` and
          requires `ACTIVE` -- else `CampaignClosedError`, no mutation.
       b. Re-reads the candidate's current `state` AND `campaign_id`
          fresh from `conn`: `state` must be `WALK_FORWARD_PASSED` --
          else `IllegalTransitionError`, no mutation; `campaign_id` must
          equal `campaign.id` -- else `CandidateOwnershipError`
          (Judgment Day Phase-9 consolidated audit, item 11, mirroring
          `rtb.campaign.optimization_gate`'s own item-9 hardening and
          `rtb.campaign.machine.transition()`'s hardened CAS -- the
          guard-0 ownership check above only trusts the CALLER-supplied
          `candidate` snapshot's own `campaign_id` field, not a fresh
          re-read).
       c. Looks up `(WALK_FORWARD_PASSED, target)` in
          `rtb.campaign.states.CANDIDATE_TRANSITIONS` -- else
          `IllegalTransitionError`, no mutation.
       d. Inserts the persisted `sensitivity_results` row
          (`rtb.storage.campaigns.SensitivityResultRepository.insert()`,
          nesting-aware, JOINS this same block rather than opening its
          own transaction) -- FIRST, change `state-machine-structural-
          hardening`, while the candidate is still `WALK_FORWARD_PASSED`:
          satisfies the migration-008 `sensitivity_results` BEFORE
          INSERT trigger, and guarantees the row already exists by the
          time step e's UPDATE runs into the migration-008
          evidence-required BEFORE UPDATE trigger.
       e. `UPDATE candidates SET state = ? WHERE id = ? AND campaign_id
          = ?` -- the `AND campaign_id = ?` predicate (Judgment Day
          Phase-9 consolidated audit, item 11) re-asserts step b's
          ownership check as the CAS write predicate itself, not merely
          a pre-check; a 0-row UPDATE raises `CandidateOwnershipError`.
          Otherwise a plain UPDATE, so
          migration-002's `candidates_oos_passed_requires_passed_result`
          BEFORE UPDATE trigger and migration-008's evidence-required
          trigger both still fire and still require a same-campaign
          `passed=1` `oos_results` row (resp. `sensitivity_results` row)
          for the candidate to reach `SENSITIVITY_PASSED` (or anything
          past it), exactly as it would if `transition()` had issued the
          UPDATE. The OOS write-once lock is never touched by this
          module (spec scenario "OOS-lock and state-binding semantics
          preserved").
       f. Appends the candidate's `transition_log` audit row.
       g. On FAIL only (spec `campaign-state-machine` delta, scenario
          "Sensitivity gate fails and rejects the campaign", mirroring
          `montecarlo_gate`/`walk_forward_gate`'s failure branch and the
          general Phase 4 rule "Pre-OOS Failures Are Per-Candidate;
          Post-OOS-Touch Failures Reject the Campaign"): `UPDATE
          campaigns SET state = 'CAMPAIGN_REJECTED'` and appends the
          campaign-level audit row -- kept LAST.

Retry-safe by construction: every write in step 4 above lands in ONE
atomic unit, identical to `montecarlo_gate`/`walk_forward_gate`'s own
guarantee -- a mid-write failure rolls back the candidate state, the
campaign state, the `sensitivity_results` row, AND every `transition_log`
append together; the candidate is left exactly where it started, still
`WALK_FORWARD_PASSED`, the campaign still `ACTIVE`, no orphaned evidence
row, no orphaned audit row.

Note: a `GridSpecError`/`GridPointExecutionError`/
`InsufficientPointTradesError` raised by
`rtb.sensitivity.grid.generate_perturbation_grid()` or
`rtb.sensitivity.runner.run_sensitivity()` NEVER reaches this module at
all -- those are INCONCLUSIVE orchestration failures (design decision 4),
raised entirely within `rtb.sensitivity`, before a caller ever has a
`SensitivityResult` to pass to this gate. This gate only ever sees a
CONCLUSIVE, fully-aggregated `SensitivityResult` -- it has no knowledge
of, and performs no handling for, per-point execution failures.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    SensitivityEvidenceError,
    _raise_if_aggregate_mismatch,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.robustness_config_store import canonical_config_json
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.sensitivity.config import (
    DEFAULT_MIN_ROBUST_POINT_FRACTION,
    SensitivityConfig,
)
from rtb.sensitivity.errors import SensitivityError
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    SensitivityResult,
    build_sensitivity_result,
    canonical_point_inputs_json,
    sensitivity_stage,
)
from rtb.serialization import canonical_json_matches, sanitize_non_finite
from rtb.storage.campaigns import (
    Campaign,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    CandidateRepository,
    SensitivityResultRecord,
    SensitivityResultRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction
from rtb.storage.repositories import BacktestRepository
from rtb.walkforward.errors import WalkForwardError
from rtb.walkforward.folds import parse_utc_date

__all__ = [
    "SensitivityCriterion",
    "default_sensitivity_criterion",
    "evaluate_sensitivity_gate",
    "persist_sensitivity_aggregate",
    "require_persisted_sensitivity_failure",
    "sensitivity_criterion",
    "sensitivity_criterion_from_config",
]

SensitivityCriterion = Callable[[SensitivityResult], bool]
"""A pure `(result) -> passed` function -- no DB access, no clock/
random reads (spec `parameter-sensitivity-robustness`, requirement
"Configurable, Deterministic Aggregate Pass Criterion")."""


def default_sensitivity_criterion(result: SensitivityResult) -> bool:
    """DEFAULT stability criterion (design decision 3): AND of
    `baseline_net_profit > 0` (fixed, never configurable) and
    `robust_point_fraction >= DEFAULT_MIN_ROBUST_POINT_FRACTION` -- the
    SAME named constant `SensitivityConfig` uses for its own field
    default (`rtb.sensitivity.config`), so the default criterion and the
    default config can never drift apart into duplicated bare literals.
    A profitable baseline that also holds up (>= 70% of its neighboring
    perturbations stay profitable and within the allowed degradation
    band) passes; an isolated peak -- profitable only at its exact
    optimum, collapsing at nearby parameter values -- fails."""
    return (
        result.baseline_net_profit > 0
        and result.robust_point_fraction >= DEFAULT_MIN_ROBUST_POINT_FRACTION
    )


def sensitivity_criterion(min_robust_fraction: float) -> SensitivityCriterion:
    """Build a criterion applying ONLY the caller's own configured
    threshold (spec `parameter-sensitivity-robustness`, requirement
    "Criterion is deterministic and campaign-configurable") --
    `baseline_net_profit > 0` remains a fixed part of every criterion
    this factory produces (a campaign can never opt out of requiring a
    profitable baseline; only the robust-fraction threshold is
    configurable), mirroring `rtb.campaign.walk_forward_gate.
    walk_forward_criterion()`'s "campaign opts in to its OWN thresholds"
    shape.

    Raises `SensitivityError` -- fail-closed, mirroring
    `SensitivityConfig.__post_init__`'s own range validation -- if
    `min_robust_fraction` is outside `(0, 1]`. Without this, a caller
    accidentally passing e.g. `1.5` would silently degrade the gate to
    only checking `baseline_net_profit > 0`, defeating the robustness
    bound entirely."""
    if not (0.0 < min_robust_fraction <= 1.0):
        raise SensitivityError(
            "sensitivity_criterion(): min_robust_fraction must be within (0, 1], "
            f"got {min_robust_fraction!r}"
        )

    def _criterion(result: SensitivityResult) -> bool:
        return (
            result.baseline_net_profit > 0
            and result.robust_point_fraction >= min_robust_fraction
        )

    return _criterion


def sensitivity_criterion_from_config(config: SensitivityConfig) -> SensitivityCriterion:
    """Build a criterion FROM a `SensitivityConfig`'s own
    `min_robust_point_fraction` field -- the fix that makes that field
    actually CONSUMED by production code from the start (the walk-forward
    lesson: `WalkForwardConfig.min_profitable_fold_fraction`/
    `max_fold_profit_share` were previously validated at construction
    time but read by nothing, until a later fix added this exact
    factory). A campaign configuring a stricter-than-default threshold on
    its `SensitivityConfig` now actually gets it enforced here, instead
    of every gate silently falling back to
    `default_sensitivity_criterion()`'s fixed constant."""
    from rtb.sensitivity.profile_config import distribution_statistics

    policy = getattr(config, "criterion", None)
    if policy is None:
        return sensitivity_criterion(config.min_robust_point_fraction)

    def _distribution(result: SensitivityResult) -> bool:
        stats = distribution_statistics(result)
        return bool(
            stats is not None and result.baseline_net_profit > 0
            and stats[0] >= policy.min_profitable_neighbor_fraction
            and stats[1] >= policy.min_median_retention * result.baseline_net_profit
            and stats[2] > 0
        )

    return _distribution


def _validate_persisted_point_evidence(
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    point: GridPoint,
    point_result: GridPointResult,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
) -> None:
    """Bind one claimed point result to its write-once stored execution."""
    if point_result.backtest_id is None:
        raise SensitivityEvidenceError(
            f"sensitivity grid point {point.index!r} for candidate "
            f"{candidate.candidate_id!r} has no persisted backtest_id"
        )
    evidence = CandidateBacktestRepository(conn).get_evidence(
        candidate.id, sensitivity_stage(point.index)
    )
    associated_id = evidence.backtest_id if evidence is not None else None
    if associated_id != point_result.backtest_id:
        raise SensitivityEvidenceError(
            f"sensitivity grid point {point.index!r} for candidate "
            f"{candidate.candidate_id!r} claims backtest "
            f"{point_result.backtest_id!r}, but its durable candidate-stage "
            f"association is {associated_id!r}"
        )
    if evidence is None or (
        evidence.inputs_json != canonical_point_inputs_json(point)
        or evidence.evaluation_from_utc != evaluation_from_utc
        or evidence.evaluation_to_utc != evaluation_to_utc
    ):
        raise SensitivityEvidenceError(
            f"sensitivity grid point {point.index!r} durable evidence is not "
            "bound to the point's exact inputs and evaluation window"
        )
    try:
        stored = BacktestRepository(conn).get(point_result.backtest_id)
    except KeyError as exc:
        raise SensitivityEvidenceError(
            f"sensitivity grid point {point.index!r} references missing "
            f"backtest {point_result.backtest_id!r}"
        ) from exc
    if (
        stored.total_net_profit,
        stored.profit_factor,
        stored.expected_payoff,
        stored.total_trades,
        stored.max_drawdown,
        stored.max_drawdown_percent,
    ) != (
        point_result.net_profit,
        point_result.profit_factor,
        point_result.expected_payoff,
        point_result.total_trades,
        point_result.max_drawdown,
        point_result.max_drawdown_percent,
    ):
        raise SensitivityEvidenceError(
            f"sensitivity grid point {point.index!r} metrics do not exactly "
            f"match persisted backtest {point_result.backtest_id!r}"
        )


def _validate_sensitivity_evidence(
    conn: sqlite3.Connection,
    campaign: Campaign,
    candidate: Candidate,
    result: SensitivityResult,
    config: SensitivityConfig,
    *,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
) -> None:
    """Cross-validate the caller-supplied `SensitivityResult` -- and the
    evaluation window it was computed over -- against `campaign`'s and
    `candidate`'s OWN persisted state; read-only (one config-row lookup,
    change `phase-5-jd-r1` Residual A closure), no mutation. Raises
    `SensitivityEvidenceError` on the first violation (spec
    `parameter-sensitivity-robustness`, requirement "Result Evidence
    Binds to Candidate Params and Confined Window" -- defense-in-depth:
    this gate must not blindly trust a caller-supplied `result`).

    Also binds `config` itself to the campaign's own persisted canonical
    robustness config (Judgment Day round-1 "Residual A" closure,
    `rtb.campaign.robustness_config_store.canonical_config_json()` vs
    `rtb.storage.campaigns.CampaignRobustnessConfigRepository`,
    migration 013): requires a persisted row to exist for `campaign` and
    `config`'s canonical JSON to exactly equal that row's own
    `sensitivity_json` -- else `SensitivityEvidenceError`, no mutation.
    Without this, a caller could pass a `SensitivityConfig` looser than
    the campaign's own declared one (e.g. a wider `max_neighbor_profit_
    degradation`) and still satisfy every other check here, since those
    checks only bind `result`'s STRUCTURE to `config`, never `config`
    itself to anything persisted.

    Never lets a `rtb.walkforward.errors.WalkForwardError`,
    `rtb.sensitivity.errors.SensitivityError`, or `json.JSONDecodeError`
    escape this module (module docstring's own claim)."""
    try:
        candidate_params = json.loads(candidate.params_json)
        train_start = parse_utc_date(campaign.train_start_utc)
        oos_start = parse_utc_date(campaign.oos_start_utc)
        eval_from = parse_utc_date(evaluation_from_utc)
        eval_to = parse_utc_date(evaluation_to_utc)
    except (json.JSONDecodeError, SensitivityError, WalkForwardError) as exc:
        raise SensitivityEvidenceError(
            f"candidate {candidate.candidate_id!r}'s params_json, the sensitivity "
            f"evaluation window, or campaign {campaign.campaign_id!r}'s own "
            f"train_start_utc/oos_start_utc bounds could not be parsed as "
            f"consistent sensitivity evidence: {exc}"
        ) from exc

    if dict(result.base_params) != candidate_params:
        raise SensitivityEvidenceError(
            f"SensitivityResult.base_params does not match candidate "
            f"{candidate.candidate_id!r}'s own params_json -- refusing to persist "
            "this evidence as a sensitivity evaluation for a DIFFERENT candidate's "
            "optimum"
        )

    # Config-binding guard (Judgment Day round-1 "Residual A" closure):
    # `config` itself is now bound to the campaign's own persisted
    # canonical robustness config, not merely caller-supplied -- see this
    # function's own docstring for the exact gap this closes.
    persisted_config = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    if persisted_config is None:
        raise SensitivityEvidenceError(
            f"campaign {campaign.campaign_id!r} has no persisted canonical robustness "
            "config row -- refusing to evaluate sensitivity evidence against an "
            "unbound config"
        )
    if not canonical_json_matches(canonical_config_json(config), persisted_config.sensitivity_json):
        raise SensitivityEvidenceError(
            f"candidate {candidate.candidate_id!r}'s caller-supplied SensitivityConfig "
            f"does not canonically equal campaign {campaign.campaign_id!r}'s own "
            "persisted canonical sensitivity config -- refusing to evaluate against an "
            "unbound or altered config"
        )

    # Regenerate the OAT grid from the candidate's parameters and trusted
    # config. Each point is then bound to its persisted backtest below.
    try:
        regenerated_grid = generate_perturbation_grid(candidate_params, config)
    except SensitivityError as exc:
        raise SensitivityEvidenceError(
            f"regenerating the sensitivity perturbation grid from candidate "
            f"{candidate.candidate_id!r}'s own params_json and the trusted "
            f"SensitivityConfig failed: {exc}"
        ) from exc

    if regenerated_grid != result.grid_points:
        raise SensitivityEvidenceError(
            f"SensitivityResult.grid_points for candidate {candidate.candidate_id!r} "
            "does not equal the grid regenerated from its own params_json and the "
            "trusted SensitivityConfig -- refusing to persist evidence computed "
            "around a DIFFERENT parameter grid"
        )

    if not result.grid_points:
        raise SensitivityEvidenceError(
            f"SensitivityResult for candidate {candidate.candidate_id!r} has no "
            "grid points -- refusing to persist incomplete evidence"
        )

    baseline = result.grid_points[0]
    if baseline.param_name is not None:
        raise SensitivityEvidenceError(
            f"SensitivityResult for candidate {candidate.candidate_id!r}'s grid "
            "point 0 is not the baseline (param_name is not None) -- refusing to "
            "persist incomplete evidence"
        )
    if dict(baseline.params) != candidate_params:
        raise SensitivityEvidenceError(
            f"SensitivityResult for candidate {candidate.candidate_id!r}'s "
            "baseline grid point (index 0) params do not match its own "
            "params_json -- refusing to persist this evidence as a sensitivity "
            "evaluation bound to a DIFFERENT optimum"
        )

    # WF round-2 lesson, applied here: `base_params` matching alone does
    # NOT bind `grid_points` to that base -- a crafted result could carry
    # the right `base_params` while its (non-baseline) grid points were
    # computed around a DIFFERENT optimum. Require every neighbor to be a
    # genuine OAT perturbation of the bound baseline: same parameter keys,
    # differing from `candidate_params` in AT MOST ONE key (the perturbed
    # parameter) -- never more than one. Zero differing keys IS allowed: a
    # float-precision edge (`generate_perturbation_grid()`'s
    # `base + offset*step`, where an extreme-magnitude `base`'s ULP exceeds
    # `n_steps*step`) can legitimately round a perturbed value back to
    # `base` itself; that is a degenerate but genuine OAT point, not
    # tampering, and must not be false-rejected here. When exactly one key
    # differs, it MUST be the point's own declared `param_name` -- binding
    # the persisted perturbation label to the parameter it actually
    # perturbed.
    for point in result.grid_points[1:]:
        point_params = dict(point.params)
        if point_params.keys() != candidate_params.keys():
            raise SensitivityEvidenceError(
                f"SensitivityResult for candidate {candidate.candidate_id!r}'s "
                f"grid point {point.index!r} has a different parameter key set "
                "than its own base_params -- refusing to persist a point that is "
                "not a genuine OAT perturbation of the bound baseline"
            )
        differing_keys = [
            key for key in candidate_params if point_params[key] != candidate_params[key]
        ]
        if len(differing_keys) > 1:
            raise SensitivityEvidenceError(
                f"SensitivityResult for candidate {candidate.candidate_id!r}'s "
                f"grid point {point.index!r} differs from base_params in "
                f"{len(differing_keys)} key(s), more than one -- refusing to "
                "persist a point that is not a genuine OAT perturbation of the "
                "bound baseline"
            )
        if len(differing_keys) == 1 and differing_keys[0] != point.param_name:
            raise SensitivityEvidenceError(
                f"SensitivityResult for candidate {candidate.candidate_id!r}'s "
                f"grid point {point.index!r} differs from base_params in key "
                f"{differing_keys[0]!r}, but declares param_name "
                f"{point.param_name!r} -- refusing to persist a point whose "
                "perturbation label does not match the parameter it actually "
                "perturbed"
            )

    if len(result.grid_points) != len(result.point_results):
        raise SensitivityEvidenceError(
            f"SensitivityResult for candidate {candidate.candidate_id!r} has "
            f"{len(result.grid_points)} grid point(s) but "
            f"{len(result.point_results)} point result(s) -- refusing to persist a "
            "structurally inconsistent evaluation"
        )

    for point, point_result in zip(
        result.grid_points, result.point_results, strict=True
    ):
        _validate_persisted_point_evidence(
            conn,
            candidate=candidate,
            point=point,
            point_result=point_result,
            evaluation_from_utc=evaluation_from_utc,
            evaluation_to_utc=evaluation_to_utc,
        )

    if eval_from > eval_to:
        raise SensitivityEvidenceError(
            f"sensitivity evaluation window is inverted: evaluation_from_utc "
            f"({evaluation_from_utc!r}) is after evaluation_to_utc "
            f"({evaluation_to_utc!r}) -- refusing to persist this evidence as a "
            "sensitivity evaluation"
        )

    if eval_from < train_start or eval_to >= oos_start:
        raise SensitivityEvidenceError(
            f"sensitivity evaluation window ({evaluation_from_utc!r}.."
            f"{evaluation_to_utc!r}) falls outside campaign "
            f"{campaign.campaign_id!r}'s own confinement bounds "
            f"[{campaign.train_start_utc!r}, {campaign.oos_start_utc!r}) -- "
            "refusing to persist this evidence as a sensitivity evaluation"
        )


def _validate_sensitivity_aggregates(
    candidate: Candidate, result: SensitivityResult, max_neighbor_profit_degradation: float
) -> None:
    """Aggregate-consistency guard (change `gate-aggregate-trust-
    hardening`): validates the TRUSTED `max_neighbor_profit_degradation`
    is within `(0, 1]` fail-closed FIRST -- raising a plain `ValueError`
    (Fix 4: an out-of-range TRUSTED threshold is a caller/config
    programming error, not a result-aggregate mismatch, so it is never
    `AggregateMismatchError`) -- then recomputes
    `build_sensitivity_result(result.base_params, result.grid_points,
    result.point_results, max_neighbor_profit_degradation=<trusted>)` --
    NEVER `result.neighbor_degradation_threshold` -- and raises
    `AggregateMismatchError` if the recompute does not equal `result`
    (NaN-aware field-by-field equality, all 8 fields, via the shared
    `rtb.campaign.errors._raise_if_aggregate_mismatch()` helper -- Fix
    2/Fix 6). Pure, no DB access, no mutation; runs BEFORE any state
    mutation (module docstring step 0.6).

    Because the recomputed `neighbor_degradation_threshold` equals the
    TRUSTED value passed in here (never the caller's self-reported
    field), an inflated `result.neighbor_degradation_threshold` cannot
    buy a pass: the recompute will disagree on that field alone if
    nothing else.

    Never lets a `rtb.sensitivity.errors.SensitivityError` (covers
    `GridSpecError` from an empty or length-mismatched
    `point_results`/`grid_points`) escape this module -- laundered into
    `AggregateMismatchError`."""
    if not (0.0 < max_neighbor_profit_degradation <= 1.0):
        raise ValueError(
            "sensitivity aggregate-consistency guard: the trusted "
            f"max_neighbor_profit_degradation must be within (0, 1], got "
            f"{max_neighbor_profit_degradation!r} -- refusing to evaluate candidate "
            f"{candidate.candidate_id!r} against an out-of-range trusted threshold"
        )

    try:
        fresh = build_sensitivity_result(
            result.base_params,
            result.grid_points,
            result.point_results,
            max_neighbor_profit_degradation=max_neighbor_profit_degradation,
        )
    except SensitivityError as exc:
        raise AggregateMismatchError(
            f"sensitivity aggregate-consistency guard for candidate "
            f"{candidate.candidate_id!r}: the supplied SensitivityResult could not be "
            f"recomputed from its own base_params/grid_points/point_results: {exc}"
        ) from exc

    _raise_if_aggregate_mismatch("sensitivity", candidate.candidate_id, fresh, result)


def require_persisted_sensitivity_failure(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: SensitivityResult,
    config: SensitivityConfig,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
) -> None:
    _validate_sensitivity_evidence(
        conn,
        campaign,
        candidate,
        result,
        config,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
    )
    _validate_sensitivity_aggregates(
        candidate, result, config.max_neighbor_profit_degradation
    )
    if sensitivity_criterion_from_config(config)(result):
        raise SensitivityEvidenceError(
            "persisted sensitivity evidence passes the configured criterion; "
            "refusing to reject the candidate"
        )


def persist_sensitivity_aggregate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: SensitivityResult,
    config: SensitivityConfig,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
    max_neighbor_profit_degradation: float,
    now_utc: str,
    criterion: SensitivityCriterion = default_sensitivity_criterion,
) -> SensitivityResultRecord:
    """Persist the canonical pre-OOS aggregate without transitioning the candidate."""
    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): sensitivity aggregate refused"
        )
    if conn.in_transaction:
        raise RuntimeError(
            "persist_sensitivity_aggregate() must be called OUTSIDE an open transaction"
        )

    _validate_sensitivity_evidence(
        conn,
        campaign,
        candidate,
        result,
        config,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
    )
    _validate_sensitivity_aggregates(candidate, result, max_neighbor_profit_degradation)

    fresh_candidate = CandidateRepository(conn).get(candidate.candidate_id)
    if CandidateState(fresh_candidate.state) is not CandidateState.OPTIMIZED:
        raise IllegalTransitionError(
            f"candidate {candidate.candidate_id!r} is {fresh_candidate.state!r}, not "
            "OPTIMIZED: pre-OOS sensitivity evidence may only be recorded before OOS"
        )
    campaign_row = conn.execute(
        "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
    ).fetchone()
    fresh_campaign_state = campaign_row[0] if campaign_row is not None else None
    if (
        fresh_campaign_state is None
        or CampaignState(fresh_campaign_state) is not CampaignState.ACTIVE
    ):
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} is {fresh_campaign_state!r}, not ACTIVE: "
            "no sensitivity aggregate accepted"
        )

    passed = bool(criterion(result))
    repository = SensitivityResultRepository(conn)
    existing = repository.get(candidate.id)
    recorded_at_utc = existing.recorded_at_utc if existing is not None else now_utc
    return repository.insert_or_get_identical(
        candidate_id=candidate.id,
        base_params_json=_base_params_json(result),
        grid_points_json=_grid_points_json(result),
        grid_metrics_json=_grid_metrics_json(result),
        robust_point_fraction=result.robust_point_fraction,
        baseline_net_profit=result.baseline_net_profit,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
        passed=passed,
        recorded_at_utc=recorded_at_utc,
    )


def evaluate_sensitivity_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: SensitivityResult,
    config: SensitivityConfig,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
    max_neighbor_profit_degradation: float,
    usage: CampaignUsage,
    now_utc: str,
    evidence_recorded_at_utc: str | None = None,
    criterion: SensitivityCriterion = default_sensitivity_criterion,
    reason: str = "",
) -> Candidate:
    """Evaluate `candidate` (which MUST be `WALK_FORWARD_PASSED`) against
    `result` using `criterion` (default:
    `default_sensitivity_criterion`), drive the resulting
    `SENSITIVITY_PASSED`/`CANDIDATE_REJECTED` transition, and persist the
    evaluation. Returns the updated `Candidate` on success.

    `config` is REQUIRED (FIX 2, mirroring `optimization_gate`'s own
    required-config pattern): it is the TRUSTED `SensitivityConfig`
    `_validate_sensitivity_evidence()` regenerates `result.grid_points`
    against via `rtb.sensitivity.grid.generate_perturbation_grid()` --
    a caller MUST forward the campaign's own configured
    `SensitivityConfig` here, the SAME one `run_sensitivity()` was
    dispatched with. `config` is now ALSO bound to the campaign's own
    persisted canonical robustness config (Judgment Day round-1
    "Residual A" closure, `rtb.campaign.robustness_config_store.
    canonical_config_json()` vs `rtb.storage.campaigns.
    CampaignRobustnessConfigRepository`, migration 013) -- a caller can
    no longer pass a `SensitivityConfig` that regenerates the right grid
    SHAPE but disagrees with the campaign's own declared config on some
    other field (e.g. a looser `max_neighbor_profit_degradation`). See
    that guard's own inline comment for the exact residual trust
    boundary this closes (grid PARAMS + config identity) versus what it
    does NOT close (per-point `net_profit`/metrics remain self-reported,
    not bound to a persisted per-point backtest execution -- Residual B,
    still deferred, documented below).

    `max_neighbor_profit_degradation` is REQUIRED (Fix 1, no default --
    matching the Monte-Carlo gate's required `series`/`config`
    pattern): it is the TRUSTED threshold `_validate_sensitivity_
    aggregates()` recomputes `result` against -- NEVER `result.
    neighbor_degradation_threshold`, which is only ever self-reported by
    the caller (change `gate-aggregate-trust-hardening`). The caller
    MUST forward the campaign's own `SensitivityConfig.max_neighbor_
    profit_degradation` here; a caller that silently falls back to a
    module-level default for a campaign configuring a non-default
    threshold would false-reject EVERY honest result (the recompute
    would use the wrong threshold and disagree with the supplied
    `result` on every field derived from it).

    `evaluation_from_utc`/`evaluation_to_utc` is the SAME in-sample
    window every grid point in `result` was backtested over (sensitivity
    runs every point over one shared window, unlike walk-forward's N
    per-fold windows) -- validated against `campaign`'s own persisted
    `[train_start_utc, oos_start_utc)` bounds by
    `_validate_sensitivity_evidence()`.

    `evidence_recorded_at_utc`, when supplied by a caller resuming a
    pre-persisted aggregate, remains part of that aggregate's immutable
    identity. `now_utc` always records when this gate transition occurred;
    direct callers without pre-persisted evidence retain the prior behavior
    because the evidence timestamp defaults to `now_utc`.

    `usage` is checked against `campaign`'s six limits via
    `rtb.campaign.limits.enforce_campaign_limits()`, called as a
    STANDALONE step BEFORE this function's own atomic write block (see
    the module docstring for the exact ordering and why it never
    produces a two-transaction half-state). A violated limit rejects the
    campaign and this function lets `CampaignLimitExceededError`
    propagate; the candidate is left untouched at `WALK_FORWARD_PASSED`.

    See the module docstring for the exact guard/write-sequence order
    and the retry-safety guarantee."""
    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): sensitivity gate evaluation refused"
        )

    if conn.in_transaction:
        raise RuntimeError(
            "evaluate_sensitivity_gate() must be called OUTSIDE any transaction "
            "already open on `conn` -- it opens its own single `with "
            "transaction(conn):` block for the whole candidate/campaign/evidence "
            "write sequence; calling this function from inside a caller's own "
            "open transaction would silently fold this call's writes into a "
            "transaction it does not own instead of failing loudly, immediately, "
            "here"
        )

    _validate_sensitivity_evidence(
        conn,
        campaign,
        candidate,
        result,
        config,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
    )

    _validate_sensitivity_aggregates(candidate, result, max_neighbor_profit_degradation)

    passed = bool(criterion(result))
    target = CandidateState.SENSITIVITY_PASSED if passed else CandidateState.CANDIDATE_REJECTED
    effective_reason = reason or ("sensitivity:passed" if passed else "sensitivity:rejected")

    # STANDALONE step, OUTSIDE and BEFORE the atomic block below -- see
    # the module docstring (step 3) and `montecarlo_gate`/
    # `walk_forward_gate`'s own docstrings (step 3) for why this can
    # never leave a half-written state spanning the two transactions.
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
                "ACTIVE: no sensitivity evaluation accepted"
            )

        candidate_row = conn.execute(
            "SELECT state, campaign_id FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        fresh_candidate_state, fresh_campaign_id = (
            candidate_row if candidate_row is not None else (None, None)
        )
        if fresh_candidate_state is None or (
            CandidateState(fresh_candidate_state) is not CandidateState.WALK_FORWARD_PASSED
        ):
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r} is {fresh_candidate_state!r}, not "
                "WALK_FORWARD_PASSED: the sensitivity gate only evaluates candidates "
                "at that state -- without this guard a candidate at almost any other "
                "non-terminal state could reach CANDIDATE_REJECTED through this "
                "function too, which is not this gate's job to decide"
            )
        if fresh_campaign_id != campaign.id:
            # Judgment Day Phase-9 consolidated audit, item 11 (mirrors
            # item 9's identical hardening in `rtb.campaign.
            # optimization_gate`, itself mirroring `rtb.campaign.machine.
            # transition()`'s own hardened CAS): the guard-0 ownership
            # check at the top of this function only trusts the
            # CALLER-supplied `candidate` snapshot's own `campaign_id`
            # field, not a fresh re-read -- a stale or forged snapshot
            # could lie about that field. Re-reading `campaign_id` fresh,
            # INSIDE this same transaction, closes that gap; the terminal
            # UPDATE below independently re-asserts the same predicate in
            # its own WHERE clause as defense-in-depth.
            raise CandidateOwnershipError(
                f"candidate {candidate.candidate_id!r}'s campaign_id is "
                f"{fresh_campaign_id!r}, not {campaign.id!r} (campaign "
                f"{campaign.campaign_id!r}'s own row id): refusing this stale/forged-"
                "snapshot sensitivity evaluation"
            )

        current = CandidateState.WALK_FORWARD_PASSED
        legal_targets = CANDIDATE_TRANSITIONS[current]
        if target not in legal_targets:
            raise IllegalTransitionError(
                f"{current.value} -> {target.value} is not a legal candidate transition "
                f"(legal targets from {current.value}: "
                f"{sorted(s.value for s in legal_targets) or 'none (terminal state)'})"
            )

        SensitivityResultRepository(conn).insert_or_get_identical(
            candidate_id=candidate.id,
            base_params_json=_base_params_json(result),
            grid_points_json=_grid_points_json(result),
            grid_metrics_json=_grid_metrics_json(result),
            robust_point_fraction=result.robust_point_fraction,
            baseline_net_profit=result.baseline_net_profit,
            evaluation_from_utc=evaluation_from_utc,
            evaluation_to_utc=evaluation_to_utc,
            passed=passed,
            recorded_at_utc=(
                now_utc if evidence_recorded_at_utc is None else evidence_recorded_at_utc
            ),
        )

        update_cursor = conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ? AND campaign_id = ?",
            (target.value, candidate.id, campaign.id),
        )
        if update_cursor.rowcount != 1:
            # Defense-in-depth mirror of the fresh-re-read ownership guard
            # above (item 11): the WHERE clause's own `campaign_id = ?`
            # predicate is the actual CAS enforcement -- a candidate whose
            # real, live `campaign_id` differs from `campaign.id` is never
            # mutated by this UPDATE, regardless of what the pre-checks
            # above concluded from an earlier read.
            raise CandidateOwnershipError(
                f"candidate {candidate.candidate_id!r} (row id {candidate.id!r}) was not "
                f"updated (0 rows affected) by the sensitivity-gate UPDATE scoped to "
                f"campaign {campaign.campaign_id!r} (row id {campaign.id!r}): campaign_id "
                "mismatch or concurrent modification at write time"
            )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state=current.value,
            to_state=target.value,
            reason=effective_reason,
            occurred_at_utc=now_utc,
        )

        if not passed:
            # FAIL path: post-OOS-touch failure also rejects the campaign
            # (spec `campaign-state-machine` delta, scenario "Sensitivity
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


def _base_params_json(result: SensitivityResult) -> str:
    # Judgment Day Phase-9 audit round 2, item RC2 (completing item
    # CF2's own sanitization -- `_grid_metrics_json` below was the only
    # one hardened at the time): `base_params` carries CALLER-DECLARED
    # axis names as keys, so a directly-constructed `SensitivityResult`
    # could carry a non-finite value here too.
    return json.dumps(
        sanitize_non_finite(dict(result.base_params)), allow_nan=False, separators=(",", ":")
    )


def _grid_points_json(result: SensitivityResult) -> str:
    # Judgment Day Phase-9 audit round 2, item RC2: `grid_points`' own
    # `params` dicts carry the SAME caller-declared axis-name keys.
    sanitized = [sanitize_non_finite(point.to_dict()) for point in result.grid_points]
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))


def _grid_metrics_json(result: SensitivityResult) -> str:
    # Judgment Day Phase-9 audit round 2, item CF2 (sibling of item 8's
    # `_scores_json` treatment in `rtb.campaign.optimization_gate`):
    # `net_profit`/`profit_factor`/`expected_payoff`/`max_drawdown`/
    # `max_drawdown_percent` are ordinary `BacktestReport.metrics`-
    # derived floats, never guaranteed finite by any upstream guard --
    # a corrupted/degenerate point metric would otherwise persist a
    # bare `NaN`/`Infinity` token (invalid strict JSON) with default
    # `allow_nan=True`.
    sanitized = [sanitize_non_finite(r.to_dict()) for r in result.point_results]
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))
