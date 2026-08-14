"""The optimization gate adapter (change `phase-9b-candidate-
optimization`, PR2) -- a STRUCTURAL MIRROR of
`rtb.campaign.sensitivity_gate` (same guard order, same single-
transaction atomicity, same retry-safety guarantee), adapted for the
`BACKTESTED -> OPTIMIZED` edge -- and, UNLIKE every other robustness
gate, ALSO for the `OPTIMIZED -> OPTIMIZED` self-loop (a later
optimization pass on an already-`OPTIMIZED` candidate, bounded by
`CampaignLimits.max_optimization_passes`). No new states or edges are
introduced anywhere in this module -- `rtb.campaign.states.
CANDIDATE_TRANSITIONS` already lists both edges; this module only
decides whether the gate's own guards pass, and persists the evidence it
decided from.

`evaluate_optimization_gate()`'s guard/write sequence, in order:

  0. Candidate-ownership guard: `candidate.campaign_id == campaign.id`
     -- else `CandidateOwnershipError`, no mutation.
  0.5. Optimization-evidence guard (`_validate_optimization_evidence()`,
     STRONGER than every other robustness gate's evidence binding): the
     caller-supplied `OptimizationResult`'s `base_params` MUST equal the
     candidate's own parsed `params_json`, AND regenerating
     `rtb.optimization.grid.generate_optimization_grid(candidate_params,
     config)` from that SAME candidate params plus the TRUSTED
     `OptimizationConfig` MUST produce a grid EQUAL to `result.
     grid_points` -- not merely a per-point single-key OAT diff check
     (sensitivity's binding), a full regenerate-and-compare, because the
     cross-product grid has no single distinguished baseline point to
     anchor a diff against -- AND the caller-supplied evaluation window
     (`evaluation_from_utc`/`evaluation_to_utc`) MUST be non-inverted AND
     lie within `[campaign.train_start_utc, campaign.oos_start_utc)` --
     else `OptimizationEvidenceError`, no mutation. Pure, no DB access.
     This never trusts the caller-supplied `result` blindly: without the
     regenerate-and-compare check, a grid computed around a DIFFERENT
     candidate's optimum (or a hand-crafted point set) could still drive
     `OPTIMIZED`; without the window check, a caller could re-run
     optimization over a window that touches the locked OOS range and
     still persist it as passing evidence.
  0.6. Aggregate-recompute guard (`_validate_optimization_aggregates()`):
     recomputes `build_optimization_result(result.base_params, result.
     grid_points, result.point_results, objective=<trusted objective>,
     objective_name=result.objective_name)` -- using `objective` if the
     caller supplied one, else `objective_from_config(config)` -- and
     rejects with `AggregateMismatchError` (NaN-aware field-by-field
     equality via the shared
     `rtb.campaign.errors._raise_if_aggregate_mismatch()` helper) if the
     recompute does not equal the caller-supplied `result`. This closes
     the "inflated self-reported best point" gap (spec scenario
     "Inflated self-reported best is rejected"): a caller cannot buy
     `OPTIMIZED` by hand-editing `best_index`/`best_params`/`best_score`
     alone. Never lets a `rtb.optimization.errors.OptimizationError`
     escape this module -- laundered into `AggregateMismatchError`.
  1. Fail-loud guard: raises `RuntimeError` immediately -- before
     touching `conn` at all -- if `conn` is ALREADY inside an open
     transaction.
  2. UNLIKE every other robustness gate, there is NO pass/fail
     criterion here: `passed` is always `True` (design decision
     "Gate: passed=True always") -- `run_optimization()`/
     `build_optimization_result()` already raise `NoSelectablePointError`
     INCONCLUSIVE (never reaching this gate at all, mirroring how a
     `GridSpecError`/`GridPointExecutionError` never reaches
     `sensitivity_gate`) for the one case that would otherwise be a
     "fail". There is therefore no `CANDIDATE_REJECTED` edge from this
     gate; the only way this gate rejects the CAMPAIGN is a limit
     violation (step 3 below).
  3. `enforce_campaign_limits(conn, campaign=campaign, usage=<usage with
     optimization_passes = candidate.optimization_passes + 1>, now_utc=
     now_utc)` -- a STANDALONE step, called OUTSIDE and BEFORE the atomic
     block in step 4, mirroring every other gate's step-3 ordering (see
     `sensitivity_gate`'s own docstring for the exact "why this never
     produces a two-transaction half-state" argument). The gate itself
     constructs the effective `optimization_passes` count to check --
     never trusts a caller-supplied `usage.optimization_passes` verbatim
     -- because the NEW pass this call is about to record is the value
     that must be checked against `max_optimization_passes`, not
     whatever stale count the caller happened to pass in.
  4. ONE `with transaction(conn):` block does ALL of the following:
       a. Re-reads the campaign's current `state` fresh from `conn` and
          requires `ACTIVE` -- else `CampaignClosedError`, no mutation.
       b. Re-reads the candidate's current `state`, `optimization_
          passes`, AND `campaign_id` fresh from `conn`: `state` must be
          `BACKTESTED` or `OPTIMIZED` -- else `IllegalTransitionError`,
          no mutation; `optimization_passes` must equal the
          caller-supplied `candidate.optimization_passes` snapshot --
          else `IllegalTransitionError` (a concurrent pass slipped in
          between the caller's read and this call -- fresh-snapshot
          guard, checked INSIDE the transaction, not merely
          pre-checked); `campaign_id` must equal `campaign.id` -- else
          `CandidateOwnershipError` (Judgment Day Phase-9 consolidated
          audit, item 9, mirroring `rtb.campaign.machine.transition()`'s
          own hardened CAS -- the guard-0 ownership check above only
          trusts the CALLER-supplied `candidate` snapshot's own
          `campaign_id` field, not a fresh re-read).
       c. Looks up `(current, OPTIMIZED)` in `rtb.campaign.states.
          CANDIDATE_TRANSITIONS` -- else `IllegalTransitionError`, no
          mutation (satisfied for both `BACKTESTED -> OPTIMIZED` and the
          `OPTIMIZED -> OPTIMIZED` self-loop).
       d. Inserts the persisted `optimization_results` row
          (`rtb.storage.campaigns.OptimizationResultRepository.insert()`,
          `pass_number = candidate.optimization_passes + 1`, nesting-aware,
          JOINS this same block) -- FIRST, while the candidate is still at
          its fresh `current` state: satisfies migration 010's insert-
          origin trigger, and guarantees the row already exists by the
          time step e's UPDATE runs into migration 010's evidence-required
          BEFORE UPDATE trigger.
       e. `UPDATE candidates SET state = 'OPTIMIZED', optimization_passes
          = ?, params_json = ? WHERE id = ? AND campaign_id = ?` -- the
          `AND campaign_id = ?` predicate (Judgment Day Phase-9
          consolidated audit, item 9) re-asserts step b's ownership check
          as the CAS write predicate itself, not merely a pre-check; a 0
          -row UPDATE raises `CandidateOwnershipError`. Otherwise a plain
          UPDATE, so migration 010's `candidates_optimized_requires_passed_result`
          BEFORE UPDATE trigger still fires and still requires the
          same-candidate `passed=1` `optimization_results` row this same
          transaction just inserted, exactly as it would if a
          hypothetical `transition()`-based path had issued the UPDATE
          (which `machine.transition()` itself unconditionally refuses --
          guard 2.9). `params_json` is updated to `result.best_params`
          here (a deliberate design choice, not explicitly spelled out by
          this change's own migration-write list, but required for
          coherence with the downstream chain: the UNCHANGED
          `rtb.campaign.sensitivity_gate`'s evidence-binding guard
          validates a later result's `base_params` against THIS column,
          and the driver dispatches the optimized params to OOS /
          walk-forward / Monte-Carlo (walk-forward binds by fold-window
          confinement, not params)):
          once a candidate is `OPTIMIZED`, its canonical declared
          parameters become the selected best point going forward -- the
          full history of every pass (including the ORIGINAL pre-
          optimization params, at `pass_number=1`'s own `base_params_json`)
          remains queryable via `optimization_results`, never lost.
       f. Appends the candidate's `transition_log` audit row.

Retry-safe by construction: every write in step 4 above lands in ONE
atomic unit, identical to every other gate's own guarantee -- a
mid-write failure rolls back the candidate state, the `optimization_
results` row, and the `transition_log` append together; the candidate is
left exactly where it started, retry-safe.

Note: a `GridSpecError`/`OptimizationGridError`/`OptimizationPointExecutionError`/
`NoSelectablePointError` raised by `rtb.optimization.grid.
generate_optimization_grid()` or `rtb.optimization.runner.
run_optimization()` NEVER reaches this module at all -- those are
INCONCLUSIVE orchestration failures, raised entirely within
`rtb.optimization`, before a caller ever has an `OptimizationResult` to
pass to this gate. This gate only ever sees a CONCLUSIVE, fully-
aggregated `OptimizationResult` with a real selected best point.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OptimizationEvidenceError,
    _raise_if_aggregate_mismatch,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.optimization.config import OptimizationConfig
from rtb.optimization.errors import OptimizationError
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationResult, build_optimization_result
from rtb.optimization.objective import Objective, objective_from_config
from rtb.serialization import sanitize_non_finite
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    OptimizationResultRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction
from rtb.storage.evidence import OptimizationTrialRepository, OptimizationTrialWrite
from rtb.tester.receipt import TesterExecutionReceipt
from rtb.walkforward.errors import WalkForwardError
from rtb.walkforward.folds import parse_utc_date

__all__ = ["evaluate_optimization_gate"]


def _validate_optimization_evidence(
    campaign: Campaign,
    candidate: Candidate,
    result: OptimizationResult,
    config: OptimizationConfig,
    *,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
) -> None:
    """Cross-validate the caller-supplied `OptimizationResult` -- and the
    evaluation window it was computed over -- against `candidate`'s and
    `campaign`'s OWN persisted state; pure, no DB access, no mutation.
    Raises `OptimizationEvidenceError` on the first violation (module
    docstring, guard 0.5)."""
    try:
        candidate_params = json.loads(candidate.params_json)
        train_start = parse_utc_date(campaign.train_start_utc)
        oos_start = parse_utc_date(campaign.oos_start_utc)
        eval_from = parse_utc_date(evaluation_from_utc)
        eval_to = parse_utc_date(evaluation_to_utc)
    except (json.JSONDecodeError, WalkForwardError) as exc:
        raise OptimizationEvidenceError(
            f"candidate {candidate.candidate_id!r}'s params_json, the optimization "
            f"evaluation window, or campaign {campaign.campaign_id!r}'s own "
            f"train_start_utc/oos_start_utc bounds could not be parsed as consistent "
            f"optimization evidence: {exc}"
        ) from exc

    if dict(result.base_params) != candidate_params:
        raise OptimizationEvidenceError(
            f"OptimizationResult.base_params does not match candidate "
            f"{candidate.candidate_id!r}'s own params_json -- refusing to persist this "
            "evidence as an optimization evaluation for a DIFFERENT candidate's params"
        )

    try:
        regenerated_grid = generate_optimization_grid(candidate_params, config)
    except OptimizationError as exc:
        raise OptimizationEvidenceError(
            f"regenerating the optimization grid from candidate "
            f"{candidate.candidate_id!r}'s own params_json and the trusted "
            f"OptimizationConfig failed: {exc}"
        ) from exc

    if regenerated_grid != result.grid_points:
        raise OptimizationEvidenceError(
            f"OptimizationResult.grid_points for candidate {candidate.candidate_id!r} does "
            "not equal the grid regenerated from its own params_json and the trusted "
            "OptimizationConfig -- refusing to persist evidence computed around a "
            "DIFFERENT parameter grid"
        )

    if len(result.grid_points) != len(result.point_results):
        raise OptimizationEvidenceError(
            f"OptimizationResult for candidate {candidate.candidate_id!r} has "
            f"{len(result.grid_points)} grid point(s) but {len(result.point_results)} "
            "point result(s) -- refusing to persist a structurally inconsistent result"
        )

    if eval_from > eval_to:
        raise OptimizationEvidenceError(
            f"optimization evaluation window is inverted: evaluation_from_utc "
            f"({evaluation_from_utc!r}) is after evaluation_to_utc "
            f"({evaluation_to_utc!r}) -- refusing to persist this evidence"
        )

    if eval_from < train_start or eval_to >= oos_start:
        raise OptimizationEvidenceError(
            f"optimization evaluation window ({evaluation_from_utc!r}.."
            f"{evaluation_to_utc!r}) falls outside campaign {campaign.campaign_id!r}'s own "
            f"confinement bounds [{campaign.train_start_utc!r}, {campaign.oos_start_utc!r}) "
            "-- refusing to persist this evidence as an optimization evaluation"
        )


def _validate_optimization_aggregates(
    candidate: Candidate,
    result: OptimizationResult,
    config: OptimizationConfig,
    objective: Objective | None,
) -> None:
    """Aggregate-consistency guard (module docstring, guard 0.6):
    recomputes `build_optimization_result(...)` with the TRUSTED
    objective (`objective` if supplied, else
    `objective_from_config(config)`) and raises `AggregateMismatchError`
    if the recompute does not equal `result` (NaN-aware field-by-field
    equality via `_raise_if_aggregate_mismatch()`). Pure, no DB access,
    no mutation; runs BEFORE any state mutation. Never lets a
    `rtb.optimization.errors.OptimizationError` (covers
    `OptimizationGridError`/`NoSelectablePointError` from a tampered or
    zero-selectable supplied result) escape this module -- laundered
    into `AggregateMismatchError`."""
    effective_objective = objective if objective is not None else objective_from_config(config)

    try:
        fresh = build_optimization_result(
            result.base_params,
            result.grid_points,
            result.point_results,
            objective=effective_objective,
            objective_name=result.objective_name,
        )
    except OptimizationError as exc:
        raise AggregateMismatchError(
            f"optimization aggregate-consistency guard for candidate "
            f"{candidate.candidate_id!r}: the supplied OptimizationResult could not be "
            f"recomputed from its own base_params/grid_points/point_results: {exc}"
        ) from exc

    _raise_if_aggregate_mismatch("optimization", candidate.candidate_id, fresh, result)


def evaluate_optimization_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: OptimizationResult,
    config: OptimizationConfig,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
    usage: CampaignUsage,
    now_utc: str,
    objective: Objective | None = None,
    reason: str = "",
    trial_receipts: tuple[TesterExecutionReceipt, ...] = (),
) -> Candidate:
    """Evaluate `candidate` (which MUST be `BACKTESTED` or already
    `OPTIMIZED` -- the self-loop) against `result`, drive it to
    `OPTIMIZED`, and persist the evidence. Returns the updated
    `Candidate` (new `state`, incremented `optimization_passes`) on
    success.

    `config` is REQUIRED (no default, matching every other robustness
    gate's required-config pattern): it is the TRUSTED
    `OptimizationConfig` both the evidence guard (grid regeneration) and
    the aggregate guard (default-objective recompute) validate `result`
    against.

    `evaluation_from_utc`/`evaluation_to_utc` is the SAME in-sample
    window every grid point in `result` was backtested over -- validated
    against `campaign`'s own persisted `[train_start_utc, oos_start_utc)`
    bounds by `_validate_optimization_evidence()`.

    `usage` is checked against `campaign`'s six limits via
    `rtb.campaign.limits.enforce_campaign_limits()`, called as a
    STANDALONE step BEFORE this function's own atomic write block, with
    `usage.optimization_passes` OVERRIDDEN to `candidate.
    optimization_passes + 1` -- the gate's own computed NEW pass count,
    never a caller-supplied value (module docstring, step 3). A violated
    limit rejects the campaign and this function lets
    `CampaignLimitExceededError` propagate; the candidate is left
    untouched.

    See the module docstring for the exact guard/write-sequence order
    and the retry-safety guarantee."""
    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): optimization gate evaluation refused"
        )

    _validate_optimization_evidence(
        campaign,
        candidate,
        result,
        config,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
    )

    _validate_optimization_aggregates(candidate, result, config, objective)

    if conn.in_transaction:
        raise RuntimeError(
            "evaluate_optimization_gate() must be called OUTSIDE any transaction already "
            "open on `conn` -- it opens its own single `with transaction(conn):` block for "
            "the whole candidate/evidence write sequence; calling this function from "
            "inside a caller's own open transaction would silently fold this call's writes "
            "into a transaction it does not own instead of failing loudly, immediately, here"
        )

    new_pass_number = candidate.optimization_passes + 1
    profile_bound = conn.execute(
        "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?", (campaign.id,)
    ).fetchone() is not None
    if profile_bound and len(trial_receipts) != len(result.grid_points):
        raise OptimizationEvidenceError(
            "profile-bound optimization requires one decisive tester receipt per trial"
        )
    for receipt in trial_receipts:
        try:
            receipt.require_decisive()
        except ValueError as exc:
            raise OptimizationEvidenceError(
                f"optimization trial tester receipt is inconclusive: {exc}"
            ) from exc
    effective_usage = dataclasses.replace(usage, optimization_passes=new_pass_number)
    effective_reason = reason or f"optimization:pass={new_pass_number}"

    # STANDALONE step, OUTSIDE and BEFORE the atomic block below -- see
    # the module docstring (step 3) and every other gate's own docstring
    # (step 3) for why this can never leave a half-written state
    # spanning the two transactions.
    enforce_campaign_limits(conn, campaign=campaign, usage=effective_usage, now_utc=now_utc)

    with transaction(conn):
        campaign_row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        fresh_campaign_state = campaign_row[0] if campaign_row is not None else None
        if fresh_campaign_state is None or (
            CampaignState(fresh_campaign_state) is not CampaignState.ACTIVE
        ):
            raise CampaignClosedError(
                f"campaign {campaign.campaign_id!r} is {fresh_campaign_state!r}, not "
                "ACTIVE: no optimization evaluation accepted"
            )

        candidate_row = conn.execute(
            "SELECT state, optimization_passes, campaign_id FROM candidates WHERE id = ?",
            (candidate.id,),
        ).fetchone()
        fresh_candidate_state, fresh_optimization_passes, fresh_campaign_id = (
            candidate_row if candidate_row is not None else (None, None, None)
        )
        if fresh_candidate_state is None or CandidateState(fresh_candidate_state) not in (
            CandidateState.BACKTESTED,
            CandidateState.OPTIMIZED,
        ):
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r} is {fresh_candidate_state!r}, not "
                "BACKTESTED or OPTIMIZED: the optimization gate only evaluates candidates "
                "at one of those states"
            )
        if fresh_optimization_passes != candidate.optimization_passes:
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r}'s optimization_passes changed from "
                f"{candidate.optimization_passes!r} (the caller's snapshot) to "
                f"{fresh_optimization_passes!r} since it was read -- a concurrent "
                "optimization pass was recorded; refusing this stale-snapshot write"
            )
        if fresh_campaign_id != campaign.id:
            # Judgment Day Phase-9 consolidated audit, item 9 (pre-existing,
            # mirrors `rtb.campaign.machine.transition()`'s own hardened
            # CAS): the guard-0 ownership check at the top of this function
            # only validates the CALLER-supplied `candidate` snapshot's own
            # `campaign_id` field against `campaign.id` -- a stale or
            # forged snapshot could lie about that field. Re-reading
            # `campaign_id` fresh, INSIDE this same transaction, and
            # comparing it against the trusted `campaign.id` closes that
            # gap; the terminal UPDATE below independently re-asserts the
            # same predicate in its own WHERE clause as defense-in-depth.
            raise CandidateOwnershipError(
                f"candidate {candidate.candidate_id!r}'s campaign_id is "
                f"{fresh_campaign_id!r}, not {campaign.id!r} (campaign "
                f"{campaign.campaign_id!r}'s own row id): refusing this stale/forged-"
                "snapshot optimization evaluation"
            )

        current = CandidateState(fresh_candidate_state)
        target = CandidateState.OPTIMIZED
        legal_targets = CANDIDATE_TRANSITIONS[current]
        if target not in legal_targets:
            raise IllegalTransitionError(
                f"{current.value} -> {target.value} is not a legal candidate transition "
                f"(legal targets from {current.value}: "
                f"{sorted(s.value for s in legal_targets) or 'none (terminal state)'})"
            )

        # ONE local (Judgment Day FIX-7): the SAME serialized
        # `best_params` string is used for the evidence row's
        # `best_params_json` and the candidate's `new_params_json` --
        # computed once here so the persisted evidence and the
        # candidate's own params can never silently drift apart. Now
        # routed through `_best_params_json()` (item CF5) for the same
        # sanitize-then-`allow_nan=False` treatment as every other
        # serializer in this module.
        new_params_json = _best_params_json(result)

        trial_rows = zip(
            result.grid_points, result.point_results, trial_receipts, strict=True
        ) if trial_receipts else ()
        for position, (point, metrics, receipt) in enumerate(trial_rows, start=1):
            OptimizationTrialRepository(conn).append(
                OptimizationTrialWrite(
                    candidate_id=candidate.id,
                    pass_number=new_pass_number,
                    ordinal=position,
                    parameters_json=json.dumps(
                        sanitize_non_finite(dict(point.params)),
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    ),
                    window_from_utc=evaluation_from_utc,
                    window_to_utc=evaluation_to_utc,
                    metrics_json=json.dumps(
                        sanitize_non_finite(metrics.to_dict()),
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    ),
                    tester_receipt_json=receipt.canonical_json(),
                    tester_receipt_sha256=receipt.canonical_sha256(),
                    verdict="SELECTED" if position - 1 == result.best_index else "PASS",
                    recorded_at_utc=now_utc,
                )
            )

        OptimizationResultRepository(conn).insert(
            candidate_id=candidate.id,
            pass_number=new_pass_number,
            base_params_json=_base_params_json(result),
            grid_points_json=_grid_points_json(result),
            grid_metrics_json=_grid_metrics_json(result),
            scores_json=_scores_json(result),
            objective_name=result.objective_name,
            best_index=result.best_index,
            best_params_json=new_params_json,
            best_score=result.best_score,
            evaluation_from_utc=evaluation_from_utc,
            evaluation_to_utc=evaluation_to_utc,
            passed=True,
            recorded_at_utc=now_utc,
        )

        update_cursor = conn.execute(
            "UPDATE candidates SET state = ?, optimization_passes = ?, params_json = ? "
            "WHERE id = ? AND campaign_id = ?",
            (target.value, new_pass_number, new_params_json, candidate.id, campaign.id),
        )
        if update_cursor.rowcount != 1:
            # Defense-in-depth mirror of the fresh-re-read ownership guard
            # above (item 9): the WHERE clause's own `campaign_id = ?`
            # predicate is the actual CAS enforcement -- a candidate whose
            # real, live `campaign_id` differs from `campaign.id` is never
            # mutated by this UPDATE, regardless of what the pre-checks
            # above concluded from an earlier read.
            raise CandidateOwnershipError(
                f"candidate {candidate.candidate_id!r} (row id {candidate.id!r}) was not "
                f"updated (0 rows affected) by the optimization-gate UPDATE scoped to "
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

    return Candidate(
        id=candidate.id,
        campaign_id=candidate.campaign_id,
        candidate_id=candidate.candidate_id,
        state=CandidateState.OPTIMIZED.value,
        params_json=new_params_json,
        lineage_strategy_id=candidate.lineage_strategy_id,
        generation=candidate.generation,
        optimization_passes=new_pass_number,
        parameter_count=candidate.parameter_count,
        complexity_score=candidate.complexity_score,
        created_at_utc=candidate.created_at_utc,
    )


def _base_params_json(result: OptimizationResult) -> str:
    return json.dumps(
        sanitize_non_finite(dict(result.base_params)), allow_nan=False, separators=(",", ":")
    )


def _grid_points_json(result: OptimizationResult) -> str:
    sanitized = [sanitize_non_finite(point.to_dict()) for point in result.grid_points]
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))


def _grid_metrics_json(result: OptimizationResult) -> str:
    # Judgment Day Phase-9 consolidated audit ROUND 2, item R3 (sibling
    # of item 8's `_scores_json` treatment): `net_profit`/`max_drawdown`
    # are ordinary `BacktestReport.metrics`-derived floats, never
    # guaranteed finite by any upstream guard -- a corrupted/degenerate
    # point metric would otherwise persist a bare `NaN`/`Infinity` token
    # (invalid strict JSON) with default `allow_nan=True`.
    sanitized = [sanitize_non_finite(entry.to_dict()) for entry in result.point_results]
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))


def _scores_json(result: OptimizationResult) -> str:
    # Judgment Day Phase-9 consolidated audit, item 8: `result.scores`
    # deliberately preserves non-finite (NaN/inf) values raw for a
    # non-selectable point (see `build_optimization_result()`'s own
    # docstring) -- serializing those verbatim with default
    # `allow_nan=True` emits bare `NaN`/`Infinity` tokens, which are
    # valid Python `json.dumps` output but NOT valid strict JSON (no RFC
    # 8259 parser accepts them).
    sanitized = sanitize_non_finite(list(result.scores))
    return json.dumps(sanitized, allow_nan=False, separators=(",", ":"))


def _best_params_json(result: OptimizationResult) -> str:
    # Judgment Day Phase-9 audit round 2, item CF5: `result.best_params`
    # is guaranteed finite in the REAL, validated path -- selected from
    # `result.grid_points`, whose own generation (`rtb.optimization.grid.
    # generate_optimization_grid()`) already fails closed on a non-finite
    # base value (item 2e) or an overflowed generated value (item CF5's
    # own `math.isfinite()` extreme-value check) -- but `OptimizationResult`
    # is a plain public frozen dataclass, directly constructible (or
    # `dataclasses.replace()`-able) by any caller, so this sanitizes
    # defensively too, matching every other serializer in this module.
    # This is the SAME string persisted as BOTH `optimization_results.
    # best_params_json` AND `candidates.params_json` (Judgment Day
    # FIX-7's own "ONE local" invariant, unchanged) -- a theoretical
    # sanitized `null` here fails closed downstream too, the next time
    # `generate_optimization_grid()` reads that axis (`None` is not
    # `isinstance(..., (int, float))`), never silently dispatching a
    # live NaN parameter to a real backtest.
    return json.dumps(
        sanitize_non_finite(dict(result.best_params)), allow_nan=False, separators=(",", ":")
    )
