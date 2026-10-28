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
  0.7. Evidence-binding guard (JD round-1 FIX 1,
     `_validate_monte_carlo_evidence()`; extended by the JD round-1
     "Residual A" config-binding closure): binds the caller-supplied
     `series`/`real_max_drawdown`/`backtest_id` to the candidate's frozen
     `sensitivity:0` baseline -- requires the exact point-0 parameters,
     backtest identity, canonical inputs, training window, metrics, and deals
     (matching the caller-supplied `backtest_id` when one is given),
     requires `real_max_drawdown` to exactly equal the persisted
     backtest's own `max_drawdown`, and requires `series` to exactly
     equal `extract_pnl_series()` re-derived from that pre-OOS backtest's own
     deals -- else `MonteCarloEvidenceError`, no mutation. ALSO binds
     `config` to the campaign's own persisted canonical robustness
     config (`rtb.storage.campaigns.
     CampaignRobustnessConfigRepository`, migration 013): requires a
     persisted row to exist and `rtb.campaign.robustness_config_store.
     canonical_monte_carlo_json(config)` to exactly equal that row's
     `monte_carlo_json` -- else `MonteCarloEvidenceError`, no mutation.
     Without the first half of this guard, a caller could pass
     `real_max_drawdown=0.0` (trivially `<=` any non-negative `dd_p90`)
     alongside a fabricated but self-consistent `series`/`config`/
     `result` triple and pass this gate for ANY candidate; without the
     config-binding half, a caller could pass an inflated `per_trade_
     cost`/`slippage_max` (inflating `dd_p90`) and still pass a
     candidate whose real drawdown is genuinely too deep -- this was
     the only one of the three robustness gates that bound neither its
     numeric evidence nor its config to the candidate's/campaign's own
     persisted inputs (walk-forward confines fold dates, sensitivity
     binds base_params + window; both now also bind config the same
     way). Runs AFTER the O(1) in_transaction guard and BEFORE the
     expensive aggregate re-run below (cheap-reject a forged input
     before paying for a full Monte-Carlo re-run), read-only, no
     mutation, OUTSIDE the transaction. Returns the VERIFIED
     `backtest_id`, persisted by step 4d below instead of the raw
     caller-supplied parameter.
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
       b. Re-reads the candidate's current `state` AND `campaign_id`
          fresh from `conn`: `state` must be `SENSITIVITY_PASSED` --
          else `IllegalTransitionError`, no mutation (without this
          guard, a candidate at almost any other non-terminal state
          could reach `CANDIDATE_REJECTED` through this function too --
          every non-terminal state has that edge in the transition
          table -- which is not this gate's job to decide);
          `campaign_id` must equal `campaign.id` -- else
          `CandidateOwnershipError` (Judgment Day Phase-9 audit round 2,
          item CF3, mirroring `rtb.campaign.optimization_gate`/
          `sensitivity_gate`'s own items 9/11 hardening -- the guard-0
          ownership check above only trusts the CALLER-supplied
          `candidate` snapshot's own `campaign_id` field, not a fresh
          re-read).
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
       e. `UPDATE candidates SET state = ? WHERE id = ? AND campaign_id
          = ?` -- the `AND campaign_id = ?` predicate (Judgment Day
          Phase-9 audit round 2, item CF3) re-asserts step b's ownership
          check as the CAS write predicate itself, not merely a
          pre-check; a 0-row UPDATE raises `CandidateOwnershipError`.
          Otherwise a plain UPDATE, so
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

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    MonteCarloEvidenceError,
    _raise_if_aggregate_mismatch,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.robustness_config_store import canonical_monte_carlo_json
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.robustness.config import MonteCarloConfig, MonteCarloRiskPolicy
from rtb.robustness.engine import run_monte_carlo_with_visualization
from rtb.robustness.errors import DegradedInputError, EmptyInputError, InsufficientTradesError
from rtb.robustness.input import (
    PnLSeries,
    cost_inputs_for_evaluation,
    extract_pnl_series,
    opening_balance_for,
)
from rtb.robustness.models import MonteCarloResult, MonteCarloVisualizationV1
from rtb.sensitivity.models import sensitivity_stage
from rtb.serialization import canonical_json_matches
from rtb.storage.campaigns import (
    Campaign,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction
from rtb.storage.repositories import BacktestRepository, DealRepository
from rtb.walkforward.errors import WalkForwardError
from rtb.walkforward.folds import parse_utc_date

__all__ = [
    "MonteCarloCriterion",
    "MonteCarloPolicyOutcome",
    "default_monte_carlo_criterion",
    "evaluate_monte_carlo_gate",
    "evaluate_monte_carlo_policy",
    "monte_carlo_criterion_from_config",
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


@dataclass(frozen=True, slots=True)
class MonteCarloPolicyOutcome:
    """The verdict of a declared risk policy and the checks it failed."""

    passed: bool
    failed_checks: tuple[str, ...]


def evaluate_monte_carlo_policy(
    result: MonteCarloResult, policy: MonteCarloRiskPolicy
) -> MonteCarloPolicyOutcome:
    """Judge `result` against a declared policy (T2a).

    Reads only simulated tails, never the observed drawdown, so more adverse
    cost on the same draws can only deepen drawdowns, lower P10 and raise ruin
    frequency: it can never turn a failure into a pass. Both percentages are
    of `result.starting_balance`, the evidenced starting capital the series
    was built from. Boundaries are inclusive; a NaN never passes.
    """
    capital = result.starting_balance
    failed: list[str] = []
    drawdown = getattr(result, f"dd_p{policy.drawdown_percentile}")
    if not drawdown <= policy.max_drawdown_pct / 100.0 * capital:
        failed.append("drawdown")
    if not result.profit_p10 >= policy.min_profit_p10_pct / 100.0 * capital:
        failed.append("profit_p10")
    if policy.ruin_enabled and not (
        result.risk_of_ruin <= float(policy.ruin_max_frequency_pct) / 100.0
    ):
        failed.append("ruin")
    return MonteCarloPolicyOutcome(passed=not failed, failed_checks=tuple(failed))


def monte_carlo_criterion_from_config(config: MonteCarloConfig) -> MonteCarloCriterion:
    """The criterion a campaign's own pinned config declares.

    No declared policy keeps `default_monte_carlo_criterion` unchanged, so
    legacy pins keep their exact verdicts. A declared policy replaces it; the
    observed-drawdown argument is then not part of the decision.
    """
    policy = config.risk_policy
    if policy is None:
        return default_monte_carlo_criterion

    def _criterion(result: MonteCarloResult, real_max_drawdown: float) -> bool:
        return evaluate_monte_carlo_policy(result, policy).passed

    return _criterion


def _validate_monte_carlo_evidence(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    real_max_drawdown: float,
    series: PnLSeries,
    config: MonteCarloConfig,
    backtest_id: int | None,
) -> int:
    """Bind Monte Carlo exclusively to sensitivity grid point 0.

    The frozen `sensitivity_results` row, `candidate_backtests` stage
    `sensitivity:0`, exact candidate parameters, canonical inputs, full
    training window, stored metrics, deals, and optional caller cross-check
    must all identify the same pre-OOS backtest. A backtest also classified
    as `out-of-sample` is rejected. Without this guard, a caller could pass
    `real_max_drawdown=0.0` (trivially `<=` any non-negative `dd_p90`,
    since `default_monte_carlo_criterion()` is `real_max_drawdown <=
    result.dd_p90`) alongside a fabricated, self-consistent `series` and
    pass the gate for ANY candidate, regardless of its real OOS outcome.

    Runs AFTER the O(1) ownership + in_transaction guards (cheap-before-
    expensive) and BEFORE `_validate_monte_carlo_aggregates()`'s full
    Monte-Carlo re-run (cheap-reject a forged input before paying for
    that). Read-only, no mutation, OUTSIDE the transaction.

    Raises `MonteCarloEvidenceError` if:
      - no complete same-candidate sensitivity baseline exists;
      - the caller-supplied `backtest_id` (when not `None`) disagrees
        with the persisted sensitivity baseline `backtest_id`;
      - the persisted backtest's own `max_drawdown` is `None`, or does
        not EXACTLY equal the caller-supplied `real_max_drawdown` (the
        honest driver always passes the exact stored float -- this is
        what kills the `real_max_drawdown=0.0` exploit);
      - re-deriving `extract_pnl_series()` from the persisted backtest's
        own deals does not EXACTLY equal the caller-supplied `series`
        (`PnLSeries` is a frozen dataclass -- value equality binds
        `series` to the candidate's real pre-OOS deals; the existing
        aggregate guard then still validates `result` matches
        `run_monte_carlo(series, config)`);
      - no persisted canonical robustness config row exists for
        `campaign` yet (`rtb.storage.campaigns.
        CampaignRobustnessConfigRepository.get()` -- the honest System-A
        driver always persists one, write-once, before its dispatch loop
        (`rtb.orchestrator.driver.run_candidate_pipeline()`), so a
        missing row here means this call did not go through that
        sanctioned path); or
      - `canonical_monte_carlo_json(config)` does not EXACTLY equal the
        persisted row's own `monte_carlo_json` (Judgment Day round-1
        "Residual A" closure, `rtb.campaign.robustness_config_store`):
        `config` itself is now bound to the campaign's own canonical
        robustness config, not merely caller-supplied -- a caller can no
        longer pass an inflated `per_trade_cost`/`slippage_max` (deepening
        every simulated path, inflating `dd_p90`, so the default criterion
        `real_max_drawdown <= dd_p90` would otherwise still pass a
        candidate whose real drawdown is genuinely too deep) and still
        satisfy this guard. `canonical_monte_carlo_json()` normalizes
        `MonteCarloConfig.seed` to `None` before comparing -- the
        per-candidate derived seed (`rtb.robustness.input.derive_seed()`)
        is deliberately EXCLUDED from this binding, so two honest calls
        for the same campaign that differ only in `seed` still match.

    The `starting_balance` fallback in `extract_pnl_series()` (used only
    when the baseline deals carry no leading `type='balance'` row) is also
    bound by the config-binding check above (it is one of `config`'s own
    fields) -- it only ever affects the opt-in ruin-ceiling criterion; the
    default drawdown criterion is `starting_balance`-shift invariant.

    Never lets `rtb.storage.repositories.BacktestRepository.get()`'s
    `KeyError`, or `rtb.robustness.errors.DegradedInputError`/
    `EmptyInputError`/`InsufficientTradesError` from
    `extract_pnl_series()`, escape this module -- laundered into
    `MonteCarloEvidenceError` (repository/engine internals never leak
    out of this gate).

    Returns the VERIFIED sensitivity baseline `backtest_id` -- callers persist the
    evidence row with THIS value, never the raw `backtest_id` parameter,
    which is only ever used here as an optional cross-check."""
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    if sensitivity is None:
        raise MonteCarloEvidenceError("frozen sensitivity result is missing")
    try:
        candidate_params = json.loads(candidate.params_json)
        points = json.loads(sensitivity.grid_points_json)
        metrics = json.loads(sensitivity.grid_metrics_json)
        expected_from = parse_utc_date(campaign.train_start_utc).isoformat()
        expected_to = min(
            parse_utc_date(campaign.train_end_utc),
            parse_utc_date(campaign.oos_start_utc) - timedelta(days=1),
        ).isoformat()
    except (json.JSONDecodeError, TypeError, WalkForwardError) as exc:
        raise MonteCarloEvidenceError("sensitivity context is malformed") from exc
    if not isinstance(candidate_params, dict) or not points or not metrics:
        raise MonteCarloEvidenceError("frozen sensitivity baseline is incomplete")
    expected_point = {
        "index": 0,
        "param_name": None,
        "offset": 0,
        "params": candidate_params,
    }
    if points[0] != expected_point:
        raise MonteCarloEvidenceError("sensitivity grid point 0 is not the exact baseline")
    baseline_metric = metrics[0]
    if not isinstance(baseline_metric, dict):
        raise MonteCarloEvidenceError("sensitivity baseline metric is malformed")
    baseline_backtest_id = baseline_metric.get("backtest_id")
    if isinstance(baseline_backtest_id, bool) or not isinstance(baseline_backtest_id, int):
        raise MonteCarloEvidenceError("sensitivity baseline has no backtest")
    evidence = CandidateBacktestRepository(conn).get_evidence(candidate.id, sensitivity_stage(0))
    canonical_inputs = json.dumps(candidate_params, sort_keys=True, separators=(",", ":"))
    if (
        evidence is None
        or evidence.backtest_id != baseline_backtest_id
        or evidence.inputs_json != canonical_inputs
        or evidence.evaluation_from_utc != sensitivity.evaluation_from_utc
        or evidence.evaluation_to_utc != sensitivity.evaluation_to_utc
        or sensitivity.evaluation_from_utc != expected_from
        or sensitivity.evaluation_to_utc != expected_to
    ):
        raise MonteCarloEvidenceError("sensitivity baseline context is not canonical")
    if CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") == baseline_backtest_id:
        raise MonteCarloEvidenceError("sensitivity baseline is also classified as out-of-sample")
    if backtest_id is not None and baseline_backtest_id != backtest_id:
        raise MonteCarloEvidenceError("backtest_id does not match the sensitivity baseline")
    try:
        real_backtest = BacktestRepository(conn).get(baseline_backtest_id)
    except KeyError as exc:
        raise MonteCarloEvidenceError("sensitivity baseline backtest is missing") from exc
    expected_metric = {
        "index": 0,
        "param_name": None,
        "offset": 0,
        "net_profit": real_backtest.total_net_profit,
        "profit_factor": real_backtest.profit_factor,
        "expected_payoff": real_backtest.expected_payoff,
        "total_trades": real_backtest.total_trades,
        "max_drawdown": real_backtest.max_drawdown,
        "max_drawdown_percent": real_backtest.max_drawdown_percent,
        "backtest_id": real_backtest.id,
    }
    if (
        baseline_metric != expected_metric
        or sensitivity.baseline_net_profit != real_backtest.total_net_profit
    ):
        raise MonteCarloEvidenceError("sensitivity baseline metrics do not match its backtest")

    if real_backtest.max_drawdown is None or real_max_drawdown != real_backtest.max_drawdown:
        raise MonteCarloEvidenceError(
            f"candidate {candidate.candidate_id!r}'s caller-supplied real_max_drawdown "
            f"{real_max_drawdown!r} does not exactly equal the persisted backtest "
            f"{baseline_backtest_id!r}'s own max_drawdown {real_backtest.max_drawdown!r} -- "
            "refusing to evaluate against a fabricated real-max-drawdown figure"
        )

    try:
        deals = DealRepository(conn).list_for_backtest(baseline_backtest_id)
        # A declared cost stress re-binds the campaign's own immutable profile
        # facts (and, for an unequal currency, the exact-close conversion
        # evidence bound to this baseline); a missing or unsupported fact is a
        # coverage refusal here.
        cost_facts, cost_conversion = cost_inputs_for_evaluation(
            conn, campaign.id, config, candidate_row_id=candidate.id,
            backtest_id=baseline_backtest_id,
        )
        derived_series = extract_pnl_series(
            deals,
            config,
            opening_balance=opening_balance_for(conn, baseline_backtest_id),
            cost_facts=cost_facts,
            cost_conversion=cost_conversion,
        )
    except (DegradedInputError, EmptyInputError, InsufficientTradesError) as exc:
        raise MonteCarloEvidenceError(
            f"candidate {candidate.candidate_id!r}'s persisted backtest "
            f"{baseline_backtest_id!r} deals could not be re-derived into a PnLSeries: {exc}"
        ) from exc

    if derived_series != series:
        raise MonteCarloEvidenceError(
            f"candidate {candidate.candidate_id!r}'s caller-supplied series does not "
            f"equal the PnLSeries re-derived from its own persisted backtest "
            f"{baseline_backtest_id!r}'s deals -- refusing to evaluate a fabricated or "
            "unbound P&L series"
        )

    # Config-binding guard (Judgment Day round-1 "Residual A" closure):
    # `config` itself is now bound to the campaign's own persisted
    # canonical robustness config, not merely caller-supplied -- see this
    # function's own docstring for the exact exploit this closes.
    persisted_config = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    if persisted_config is None:
        raise MonteCarloEvidenceError(
            f"campaign {campaign.campaign_id!r} has no persisted canonical robustness "
            "config row -- refusing to evaluate Monte-Carlo evidence against an "
            "unbound config"
        )
    if not canonical_json_matches(
        canonical_monte_carlo_json(config), persisted_config.monte_carlo_json
    ):
        raise MonteCarloEvidenceError(
            f"candidate {candidate.candidate_id!r}'s caller-supplied MonteCarloConfig "
            f"does not canonically equal campaign {campaign.campaign_id!r}'s own "
            "persisted canonical monte_carlo config -- refusing to evaluate against an "
            "unbound or altered config"
        )

    return baseline_backtest_id


def _validate_monte_carlo_aggregates(
    candidate: Candidate,
    result: MonteCarloResult,
    visualization: MonteCarloVisualizationV1 | None,
    series: PnLSeries,
    config: MonteCarloConfig,
) -> MonteCarloVisualizationV1:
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
        fresh, fresh_visualization = run_monte_carlo_with_visualization(series, config)
    except ValueError as exc:
        raise AggregateMismatchError(
            f"Monte-Carlo aggregate-consistency guard for candidate "
            f"{candidate.candidate_id!r}: the supplied MonteCarloResult could not be "
            f"re-run from its own series/config: {exc}"
        ) from exc

    _raise_if_aggregate_mismatch("Monte-Carlo", candidate.candidate_id, fresh, result)
    if visualization is not None and fresh_visualization.to_json() != visualization.to_json():
        raise AggregateMismatchError(
            f"Monte-Carlo visualization mismatch for candidate "
            f"{candidate.candidate_id!r}: supplied artifact does not equal the exact rerun"
        )
    return fresh_visualization if visualization is None else visualization


def evaluate_monte_carlo_gate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    result: MonteCarloResult,
    visualization: MonteCarloVisualizationV1 | None = None,
    real_max_drawdown: float,
    series: PnLSeries,
    config: MonteCarloConfig,
    usage: CampaignUsage,
    now_utc: str,
    criterion: MonteCarloCriterion | None = None,
    reason: str = "",
    backtest_id: int | None = None,
) -> Candidate:
    """Evaluate `candidate` (which MUST be `SENSITIVITY_PASSED`) against
    `result`/`real_max_drawdown`, drive the resulting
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

    `series`/`real_max_drawdown` are ALSO bound to the candidate's frozen
    pre-OOS sensitivity baseline (`_validate_monte_carlo_evidence()`),
    BEFORE `_validate_monte_carlo_aggregates()` runs -- a caller can no
    longer buy a pass by supplying a fabricated, merely self-consistent
    `(series, real_max_drawdown, result)` triple. `backtest_id` is
    OPTIONAL (an informational cross-check only): when supplied, it must
    match the persisted `sensitivity:0` backtest; the evidence row always
    uses that VERIFIED baseline identity, never this raw parameter.

    `usage` is checked against `campaign`'s six limits via
    `rtb.campaign.limits.enforce_campaign_limits()`, called as a
    STANDALONE step BEFORE this function's own atomic write block (see
    the module docstring for the exact ordering and why it never
    produces a two-transaction half-state). A violated limit rejects
    the campaign and this function lets `CampaignLimitExceededError`
    propagate; the candidate is left untouched at `SENSITIVITY_PASSED`.

    The criterion is the campaign's own pinned config (T2a): a declared
    `config.risk_policy` decides through `evaluate_monte_carlo_policy()` and
    persists a `montecarlo:policy-v1:...` reason naming each failed check, and
    a caller-supplied `criterion` is then refused before any work. With no
    declared policy, `criterion` (default `default_monte_carlo_criterion`)
    decides exactly as before.

    See the module docstring for the exact guard/write-sequence order
    and the retry-safety guarantee."""
    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): Monte-Carlo gate evaluation refused"
        )

    if criterion is not None and config.risk_policy is not None:
        raise ValueError(
            "the campaign's declared risk policy is the Monte Carlo criterion; a caller "
            "criterion would bypass it, so the gate refuses before any work"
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

    # Evidence-binding guard (JD round-1 FIX 1): binds series/
    # real_max_drawdown/backtest_id to the candidate's frozen sensitivity
    # baseline backtest -- cheap-before-expensive,
    # BEFORE the full Monte-Carlo re-run below (module docstring step
    # 0.7). Returns the VERIFIED backtest_id -- used below for the
    # persisted evidence row, never the raw `backtest_id` parameter.
    verified_backtest_id = _validate_monte_carlo_evidence(
        conn,
        campaign=campaign,
        candidate=candidate,
        real_max_drawdown=real_max_drawdown,
        series=series,
        config=config,
        backtest_id=backtest_id,
    )

    # Cheap-before-expensive ordering (change `gate-aggregate-trust-
    # hardening`, resilience hardening round): the O(1) in_transaction
    # check above runs BEFORE this re-run, so a mis-nested call is
    # refused without paying for a full Monte-Carlo re-run first.
    verified_visualization = _validate_monte_carlo_aggregates(
        candidate, result, visualization, series, config
    )

    policy = config.risk_policy
    if policy is not None:
        # The pinned policy IS the criterion: its verdict and the reason
        # naming each failed check come from one evaluation.
        outcome = evaluate_monte_carlo_policy(result, policy)
        passed = outcome.passed
        verdict = "passed" if passed else "rejected:" + ",".join(outcome.failed_checks)
        effective_reason = reason or f"montecarlo:policy-v{policy.version}:{verdict}"
    else:
        selected = default_monte_carlo_criterion if criterion is None else criterion
        passed = bool(selected(result, real_max_drawdown))
        effective_reason = reason or ("montecarlo:passed" if passed else "montecarlo:rejected")
    target = CandidateState.MONTE_CARLO_PASSED if passed else CandidateState.CANDIDATE_REJECTED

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
            "SELECT state, campaign_id FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        fresh_candidate_state, fresh_campaign_id = (
            candidate_row if candidate_row is not None else (None, None)
        )
        if fresh_candidate_state is None or CandidateState(fresh_candidate_state) not in {
            CandidateState.OPTIMIZED,
            CandidateState.SENSITIVITY_PASSED,
        }:
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r} is {fresh_candidate_state!r}, not "
                "OPTIMIZED or SENSITIVITY_PASSED: Monte-Carlo gate requires that state "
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
                "snapshot Monte-Carlo evaluation"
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

        repository = MonteCarloResultRepository(conn)
        existing = repository.get(candidate.id)
        identity = (verified_backtest_id, passed, real_max_drawdown, result.to_json())
        if existing is None:
            repository.insert(
                candidate_id=candidate.id,
                backtest_id=verified_backtest_id,
                passed=passed,
                real_max_drawdown=real_max_drawdown,
                result_json=result.to_json(),
                recorded_at_utc=now_utc,
            )
            MonteCarloVisualizationArtifactRepository(conn).insert(
                candidate_id=candidate.id,
                schema_version=verified_visualization.schema_version,
                artifact_json=verified_visualization.to_json(),
                artifact_sha256=verified_visualization.sha256,
                created_at_utc=now_utc,
            )
        elif identity != (
            existing.backtest_id,
            existing.passed,
            existing.real_max_drawdown,
            existing.result_json,
        ):
            raise MonteCarloEvidenceError("persisted Monte Carlo evidence is not identical")
        else:
            artifact = MonteCarloVisualizationArtifactRepository(conn).get(candidate.id)
            if getattr(artifact, "artifact_sha256", None) != verified_visualization.sha256:
                raise MonteCarloEvidenceError("persisted Monte Carlo visualization differs")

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
                f"not updated (0 rows affected) by the Monte-Carlo-gate UPDATE scoped "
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

        if not passed and current is CandidateState.SENSITIVITY_PASSED:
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
