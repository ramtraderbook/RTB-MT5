"""The Monte-Carlo gate adapter (Phase 5 PR2, change
`phase-5-monte-carlo-robustness`, task 7.1, hardened by the Judgment Day
atomicity fix and the Judgment Day round-2 correction that reinstated
campaign-limits enforcement and added a candidate-ownership guard) -- a
thin, ADDITIVE consumer of PR1's `rtb.robustness` engine output that
applies a configurable pass criterion and drives the
`SENSITIVITY_PASSED -> MONTE_CARLO_PASSED | CANDIDATE_REJECTED` edge
(spec `campaign-state-machine` delta, requirement "Monte Carlo Gate
Applies a Configurable Pass Criterion"). No new states or edges are
introduced anywhere in this module -- `rtb.campaign.states.
CANDIDATE_TRANSITIONS` already lists `SENSITIVITY_PASSED ->
{MONTE_CARLO_PASSED, CANDIDATE_REJECTED}`; this module only decides
WHICH of those two edges applies, and persists the evidence it decided
from.

Unlike `rtb.campaign.machine.transition()`, this module does NOT call
`transition()`: a gate evaluation never generates new candidates, so
this module issues its own guarded UPDATEs directly for the
candidate/campaign/evidence write sequence, exactly one write
sequence, ONE atomic unit, mirroring `rtb.campaign.service.
record_oos_result()`'s structurally identical single-transaction FAIL
path (candidate UPDATE + campaign UPDATE + result insert + audit
row(s), all inside one `with transaction(conn):` block). It DOES,
however, still call `rtb.campaign.limits.enforce_campaign_limits()`
directly -- same as `transition()` and `record_oos_result()` -- as a
standalone step BEFORE that atomic block: `enforce_campaign_limits()`
owns its own top-level transaction (see that function's own docstring
for why it must), so it is called OUTSIDE this gate's `with
transaction(conn):` block rather than nested inside it. Campaign
limits ARE enforced at Monte-Carlo-gate time (anti-overfitting hard
ceilings are load-bearing safety for System A); enforcing them here
never forces a two-transaction half-state, because the limits check and
the gate's own atomic write block are two disjoint, mutually exclusive
transactions -- see step 3 below for exactly why.

`evaluate_monte_carlo_gate()`'s guard/write sequence, in order:

  0. Candidate-ownership guard: `candidate.campaign_id == campaign.id`
     -- else `CandidateOwnershipError`, no mutation (mirrors
     `rtb.campaign.service.record_oos_result()`'s guard 5; checked
     FIRST here rather than last, since it is a pure, DB-independent
     comparison and the cheapest possible defense against a caller
     driving the WRONG campaign to `CAMPAIGN_REJECTED` by passing a
     mismatched `campaign`/`candidate` pair. `rtb.campaign.machine.
     transition()` still lacks this check -- a separate, pre-existing,
     out-of-scope gap).
  0.5. Fail-loud guard (mirrors `rtb.campaign.limits.
     enforce_campaign_limits()`'s own guard, task 6.6): raises
     `RuntimeError` immediately -- before touching `conn` at all -- if
     `conn` is ALREADY inside an open transaction, so a caller that
     nests this call inside its own open transaction fails loudly here
     rather than silently joining a transaction it does not own.
     Cheap-before-expensive ordering (change `gate-aggregate-trust-
     hardening`, resilience hardening round): this O(1) check runs
     BEFORE the aggregate-consistency guard below, so a mis-nested call
     is refused without first paying for a full Monte-Carlo re-run.
  1. Aggregate-consistency guard (change `gate-aggregate-trust-
     hardening`, `_validate_monte_carlo_aggregates()`): re-runs
     `run_monte_carlo(series, config)` -- the SAME seed carried in
     `config.seed`, so an honest re-run is byte-identical to the
     original engine invocation -- and rejects with
     `AggregateMismatchError` (NaN-aware field-by-field equality, all
     19 fields, via the shared `rtb.campaign.errors.
     _raise_if_aggregate_mismatch()` helper) if the re-run does not
     equal the caller-supplied `result`. This gate MUST NOT gate on the
     supplied result's self-reported aggregate fields (`dd_p90`,
     `risk_of_ruin`, or any other statistic) alone. Pure, no DB access,
     no mutation -- does NOT call `rtb.robustness.input.derive_seed()`
     itself (the seed is `config.seed`, config-overridable; re-deriving
     it here would false-reject an explicit-seed run). Never lets the
     engine's own `ValueError` (raised when `config.seed is None`)
     escape this module -- laundered into `AggregateMismatchError`.
     `series`/`config` are REQUIRED here (unlike the walk-forward/
     sensitivity gates' recompute inputs) because a `MonteCarloResult`
     carries only reduced statistics -- it cannot be recomputed from
     its own fields the way a `WalkForwardResult`/`SensitivityResult`
     can from their own folds/grid points.
  2. The pass criterion is computed OUTSIDE any transaction -- a pure
     function of `(result, real_max_drawdown)`, no DB access, no
     clock/random reads (criterion determinism is unaffected by the
     transaction restructuring below).
  3. `enforce_campaign_limits(conn, campaign=campaign, usage=usage,
     now_utc=now_utc)` -- a STANDALONE step, called OUTSIDE and BEFORE
     the atomic block in step 4, exactly like `rtb.campaign.machine.
     transition()` and `rtb.campaign.service.record_oos_result()` call
     it. If `usage` violates any of the campaign's 6 limits, this call
     rejects the campaign (`CAMPAIGN_REJECTED` + one audit row,
     committed in ITS OWN transaction) and raises
     `CampaignLimitExceededError`, which this function lets propagate
     unchanged -- the candidate is left untouched, still
     `SENSITIVITY_PASSED` (step 4 never runs; there is nothing left for
     it to do). If no limit is violated this call is a pure no-op (no
     mutation, returns normally) and step 4 runs exactly as it did
     before this correction. These two outcomes are mutually exclusive
     and each is independently terminal within its own transaction:
     there is no candidate/campaign/evidence state that is ever
     half-written across the two, because at most ONE of the two
     transactions ever executes any write for a given call.
  4. ONE `with transaction(conn):` block does ALL of the following,
     structurally (not by trusting the caller-supplied `campaign`/
     `candidate` snapshots taken before this call), so a failure at ANY
     point rolls back EVERYTHING already written by this call:
       a. Re-reads the campaign's current `state` fresh from `conn` and
          requires `ACTIVE` -- else `CampaignClosedError`, no mutation.
       b. Re-reads the candidate's current `state` fresh from `conn` and
          requires `SENSITIVITY_PASSED` -- else `IllegalTransitionError`,
          no mutation. Without this guard, a candidate at almost any
          other non-terminal state could reach `CANDIDATE_REJECTED`
          through this function too (every non-terminal state has that
          edge in the transition table), which is not this gate's job to
          decide.
       c. Looks up `(SENSITIVITY_PASSED, target)` in `rtb.campaign.
          states.CANDIDATE_TRANSITIONS` -- else `IllegalTransitionError`,
          no mutation. Both possible targets are legal edges today, but
          this keeps the table the sole source of truth rather than
          hard-coding that assumption here.
       d. Inserts the persisted `monte_carlo_results` row
          (`rtb.storage.campaigns.MonteCarloResultRepository.insert()`,
          nesting-aware, JOINS this same block rather than opening its
          own transaction) -- FIRST, change `state-machine-structural-
          hardening`, while the candidate is still `SENSITIVITY_PASSED`:
          satisfies the migration-008 `monte_carlo_results` BEFORE
          INSERT trigger, and guarantees the row already exists by the
          time step e's UPDATE runs into the migration-008
          evidence-required BEFORE UPDATE trigger.
       e. `UPDATE candidates SET state = ?` -- this is a plain UPDATE, so
          migration-002's `candidates_oos_passed_requires_passed_result`
          BEFORE UPDATE trigger and migration-008's evidence-required
          trigger both still fire and still require a same-campaign
          `passed=1` `oos_results` row (resp. `monte_carlo_results` row)
          for the candidate to reach `MONTE_CARLO_PASSED`, exactly as it
          would if `transition()` had issued the UPDATE.
       f. Appends the candidate's `transition_log` audit row.
       g. On FAIL only (spec `campaign-state-machine` delta, scenario "MC
          gate fails and rejects campaign", mirroring `rtb.campaign.
          service.record_oos_result()`'s failure branch and the general
          Phase 4 rule "Pre-OOS Failures Are Per-Candidate; Post-OOS-
          Touch Failures Reject the Campaign"): `UPDATE campaigns SET
          state = 'CAMPAIGN_REJECTED'` and appends the campaign-level
          audit row -- kept LAST.

Retry-safe by construction: because every write in step 4 above lands
in ONE atomic unit, a mid-write failure (simulated MID-transaction
crash, disk error, etc.) rolls back the candidate state, the campaign
state, the `monte_carlo_results` row, AND every `transition_log`
append together -- the candidate is left exactly where it started,
still `SENSITIVITY_PASSED`, the campaign still `ACTIVE`, no orphaned
evidence row, no orphaned audit row. Calling this function again for
the same candidate after such a failure is always safe and simply
re-runs the whole evaluation, INCLUDING the step-3 limits check; see
`test_montecarlo_gate.py::TestGateAtomicity` for the exact tested
guarantee, including the retry-succeeds assertion.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    _raise_if_aggregate_mismatch,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import PnLSeries
from rtb.robustness.models import MonteCarloResult
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    MonteCarloResultRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction

__all__ = [
    "MonteCarloCriterion",
    "default_monte_carlo_criterion",
    "evaluate_monte_carlo_gate",
    "monte_carlo_criterion_with_ruin_ceiling",
]

MonteCarloCriterion = Callable[[MonteCarloResult, float], bool]
"""A pure `(result, real_max_drawdown) -> passed` function -- no DB
access, no clock/random reads (spec `campaign-state-machine` delta,
requirement "criterion deterministic and campaign-configurable")."""


def default_monte_carlo_criterion(result: MonteCarloResult, real_max_drawdown: float) -> bool:
    """DEFAULT pass criterion (spec `campaign-state-machine` delta):
    the real observed max-drawdown must not exceed the Monte-Carlo p90
    drawdown envelope. Never looks at `risk_of_ruin` -- the optional
    ruin ceiling is OFF unless a campaign explicitly opts in via
    `monte_carlo_criterion_with_ruin_ceiling()`."""
    return real_max_drawdown <= result.dd_p90


def monte_carlo_criterion_with_ruin_ceiling(ruin_ceiling: float) -> MonteCarloCriterion:
    """Build a criterion that ALSO enforces a risk-of-ruin ceiling on
    top of the default drawdown check (spec `campaign-state-machine`
    delta: "optionally also a risk-of-ruin ceiling"). A campaign that
    wants this opts in by passing `criterion=monte_carlo_criterion_with_
    ruin_ceiling(<value>)` to `evaluate_monte_carlo_gate()` -- the engine
    (`rtb.robustness`) only ever COMPUTES `risk_of_ruin` as an output
    statistic, it never gates on it itself."""

    def _criterion(result: MonteCarloResult, real_max_drawdown: float) -> bool:
        return real_max_drawdown <= result.dd_p90 and result.risk_of_ruin <= ruin_ceiling

    return _criterion


def _validate_monte_carlo_aggregates(
    candidate: Candidate, result: MonteCarloResult, series: PnLSeries, config: MonteCarloConfig
) -> None:
    """Aggregate-consistency guard (change `gate-aggregate-trust-
    hardening`): re-runs `run_monte_carlo(series, config)` -- the SAME
    `config.seed`, so an honest re-run is byte-identical to the
    original engine invocation -- and raises `AggregateMismatchError`
    if the re-run does not equal `result` (NaN-aware field-by-field
    equality, all 19 fields, via the shared `rtb.campaign.errors.
    _raise_if_aggregate_mismatch()` helper -- Fix 2/Fix 6). Pure, no DB
    access, no mutation; runs BEFORE any state mutation (module
    docstring step 1).

    Does NOT call `rtb.robustness.input.derive_seed()` anywhere in this
    guard -- the seed lives on `config.seed` alone (config-overridable);
    re-deriving it here would false-reject a legitimate explicit-seed
    run. A forged `result.seed != config.seed` is caught structurally
    by the same field-by-field equality check below, since
    `run_monte_carlo()` always stamps its output with `config.seed`.

    Never lets the engine's own `ValueError` (raised by
    `run_monte_carlo()` when `config.seed is None`) escape this module
    -- laundered into `AggregateMismatchError`."""
    try:
        fresh = run_monte_carlo(series, config)
    except ValueError as exc:
        raise AggregateMismatchError(
            f"Monte-Carlo aggregate-consistency guard for candidate "
            f"{candidate.candidate_id!r}: the supplied MonteCarloResult could not be "
            f"re-run from its own series/config: {exc}"
        ) from exc

    _raise_if_aggregate_mismatch("Monte-Carlo", candidate.candidate_id, fresh, result)


def evaluate_monte_carlo_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: MonteCarloResult,
    real_max_drawdown: float,
    series: PnLSeries,
    config: MonteCarloConfig,
    usage: CampaignUsage,
    now_utc: str,
    criterion: MonteCarloCriterion = default_monte_carlo_criterion,
    reason: str = "",
    backtest_id: int | None = None,
) -> Candidate:
    """Evaluate `candidate` (which MUST be `SENSITIVITY_PASSED`) against
    `result`/`real_max_drawdown` using `criterion` (default:
    `default_monte_carlo_criterion`), drive the resulting
    `MONTE_CARLO_PASSED`/`CANDIDATE_REJECTED` transition, and persist the
    evaluation. Returns the updated `Candidate` on success.

    `series`/`config` (required, change `gate-aggregate-trust-
    hardening`) are the SAME inputs `result` was originally produced
    from -- `_validate_monte_carlo_aggregates()` re-runs
    `run_monte_carlo(series, config)` and rejects `result` if it does
    not match, BEFORE any state mutation (see the module docstring,
    step 1). Unlike the walk-forward/sensitivity gates (which recompute
    their result type straight from its own persisted fold/grid-point
    fields), MC requires these separate `series`/`config` inputs because
    a `MonteCarloResult` carries only REDUCED statistics -- it has no
    fields from which the same result could be recomputed on its own.

    `usage` is checked against `campaign`'s six limits via
    `rtb.campaign.limits.enforce_campaign_limits()`, called as a
    STANDALONE step BEFORE this function's own atomic write block (see
    the module docstring for the exact ordering and why it never
    produces a two-transaction half-state). A violated limit rejects
    the campaign and this function lets `CampaignLimitExceededError`
    propagate; the candidate is left untouched at `SENSITIVITY_PASSED`.

    See the module docstring for the exact guard/write-sequence order
    and the retry-safety guarantee."""
    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): Monte-Carlo gate evaluation refused"
        )

    if conn.in_transaction:
        raise RuntimeError(
            "evaluate_monte_carlo_gate() must be called OUTSIDE any transaction "
            "already open on `conn` -- it opens its own single `with "
            "transaction(conn):` block for the whole candidate/campaign/evidence "
            "write sequence; calling this function from inside a caller's own "
            "open transaction would silently fold this call's writes into a "
            "transaction it does not own instead of failing loudly, immediately, "
            "here"
        )

    # Cheap-before-expensive ordering (change `gate-aggregate-trust-
    # hardening`, resilience hardening round): the O(1) in_transaction
    # check above runs BEFORE this re-run, so a mis-nested call is
    # refused without paying for a full Monte-Carlo re-run first.
    _validate_monte_carlo_aggregates(candidate, result, series, config)

    passed = bool(criterion(result, real_max_drawdown))
    target = CandidateState.MONTE_CARLO_PASSED if passed else CandidateState.CANDIDATE_REJECTED
    effective_reason = reason or ("montecarlo:passed" if passed else "montecarlo:rejected")

    # STANDALONE step, OUTSIDE and BEFORE the atomic block below --
    # `enforce_campaign_limits()` owns its own top-level transaction
    # (it requires `conn.in_transaction` to be False at entry) and is a
    # fully terminal action on its own: it either rejects the campaign
    # and raises `CampaignLimitExceededError` (nothing below ever runs,
    # candidate stays SENSITIVITY_PASSED), or it is a pure no-op and
    # the atomic MC write block below runs untouched. See the module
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
                "ACTIVE: no Monte-Carlo evaluation accepted"
            )

        candidate_row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        fresh_candidate_state = candidate_row[0] if candidate_row is not None else None
        if fresh_candidate_state is None or (
            CandidateState(fresh_candidate_state) is not CandidateState.SENSITIVITY_PASSED
        ):
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r} is {fresh_candidate_state!r}, not "
                "SENSITIVITY_PASSED: the Monte-Carlo gate only evaluates candidates at "
                "that state -- without this guard a candidate at almost any other "
                "non-terminal state could reach CANDIDATE_REJECTED through this "
                "function too, which is not this gate's job to decide"
            )

        current = CandidateState.SENSITIVITY_PASSED
        legal_targets = CANDIDATE_TRANSITIONS[current]
        if target not in legal_targets:
            raise IllegalTransitionError(
                f"{current.value} -> {target.value} is not a legal candidate transition "
                f"(legal targets from {current.value}: "
                f"{sorted(s.value for s in legal_targets) or 'none (terminal state)'})"
            )

        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            backtest_id=backtest_id,
            passed=passed,
            real_max_drawdown=real_max_drawdown,
            result_json=result.to_json(),
            recorded_at_utc=now_utc,
        )

        conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ?", (target.value, candidate.id)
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
            # (spec `campaign-state-machine` delta, scenario "MC gate
            # fails and rejects campaign") -- kept LAST, same transaction
            # as the candidate write and the result insert above.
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
