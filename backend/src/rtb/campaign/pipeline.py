"""Integration wiring (task 6.1, change `phase-4-campaign-state-machine`,
PR4 -- the final, thin integration slice).

Two call sites the design's `rtb/campaign/__init__.py` docstring flagged
as PR4's job, both additive and both built entirely on top of PR2's
`rtb.campaign.machine`/`rtb.campaign.limits` and PR3's
`rtb.campaign.service` -- neither is modified here:

1. `record_backtest_result()` -- wires `rtb.tester.report.BacktestReport`
   (Phase 2) as the SOLE evidence source for the `BACKTESTED` transition.
   Unlike `OUT_OF_SAMPLE_PASSED` (hard-blocked inside
   `machine.transition()` itself, PR2 guard 2, because a second OOS look
   is the one invariant this whole change exists to protect), `BACKTESTED`
   stays a normal table-driven edge in `rtb.campaign.states.
   CANDIDATE_TRANSITIONS` -- `machine.transition()` is intentionally left
   untouched (explicit instruction: PR2 machine/limits are import-only for
   PR4). Enforcement here is at the INTEGRATION boundary instead: this
   function is the one and only place in the codebase that supplies a
   `BACKTESTED` target to `transition()`, and it refuses to run at all
   unless its `report` argument is a genuine `rtb.tester.report.
   BacktestReport` instance -- `isinstance()`-checked, not duck-typed --
   so an arbitrary caller-supplied boolean/string "it backtested fine"
   flag can never substitute for a real parsed tester report. Callers are
   expected to obtain that `BacktestReport` from
   `rtb.tester.pipeline.run_research_pipeline()` or
   `rtb.tester.report.parse_report()` -- this module never re-implements
   compilation, backtesting, or report parsing; it only threads Phase 2's
   own return type through PR2's existing `transition()`.

2. `generate_candidate()` -- the candidate-generation call site PR3's
   apply-progress explicitly noted as deferred ("the candidate-CREATION
   call site still doesn't exist until PR4's generation orchestrator
   calls `guard_candidate_generation_allowed()` + `enforce_campaign_
   limits()` itself"). Wires, in this exact order: PR3's
   `guard_candidate_generation_allowed()` (refuses if the campaign is not
   ACTIVE, or if its OOS is already locked -- a DERIVED closure, no
   persisted `OOS_CLOSED` state) -> PR2's `enforce_campaign_limits()`
   (refuses -- rejecting the campaign, in the same transaction -- if
   caller-supplied `usage` already exceeds any of the six limits) ->
   `rtb.storage.campaigns.CandidateRepository.create()` (the storage
   layer's own independent, trigger-backed refusal, PR1). No candidate
   row is ever inserted if either guard raises.

Both functions are THIN orchestration only -- no new SQL, no new state,
no new guard logic; every actual decision is delegated to PR1/PR2/PR3
code, imported unchanged.

`record_compile_result()`/`record_smoke_result()` (change
`phase-9-compile-smoke-front`) extend this same pattern to the
`GENERATED -> COMPILED` and `COMPILED -> SMOKE_TEST_PASSED` edges: two
more thin boundary writers mirroring `record_backtest_result()`'s
exactly-one-of/`isinstance()` discipline, so `rtb.orchestrator.driver`
never calls `machine.transition()` directly for these edges either.

`record_optimization_rejection()` extends it once more, to
`BACKTESTED -> CANDIDATE_REJECTED` for the one optimization outcome that
is a verdict rather than an absence of evidence (every measured grid
point failed to make money -- `net_profit <= 0`, loss or exact
breakeven). Same discipline again: the verdict is RE-DERIVED here
from the raw per-point evidence through `rtb.optimization.models.
whole_grid_unprofitable()`, never accepted as a caller-supplied flag.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Callable
from pathlib import Path

from rtb.analytics.pairing import pair_deals
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.machine import transition
from rtb.campaign.sensitivity_gate import require_persisted_sensitivity_failure
from rtb.campaign.service import guard_candidate_generation_allowed
from rtb.campaign.states import CandidateState
from rtb.optimization.models import OptimizationPointResult, whole_grid_unprofitable
from rtb.sensitivity.config import SensitivityConfig
from rtb.sensitivity.models import SensitivityResult
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    CandidateBacktestRepository,
    CandidateRepository,
)
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.storage.funnel import FunnelCalibrationRepository
from rtb.storage.repositories import DealRepository
from rtb.tester.report import BacktestReport
from rtb.walkforward.config import ProfessionalWalkForwardConfig
from rtb.walkforward.professional import (
    require_authenticated_true_walk_forward_failure,
    true_walk_forward_measurements,
)

__all__ = [
    "generate_candidate",
    "record_backtest_result",
    "record_compile_result",
    "record_optimization_rejection",
    "reject_exhausted_revalidation_retries",
    "record_revalidation_rejection",
    "record_smoke_result",
    "record_sensitivity_rejection",
    "record_true_walk_forward_rejection",
]


def reject_exhausted_revalidation_retries(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
) -> Candidate | None:
    """Make a write-once decisive dead end terminal and operator-visible.

    Part A deliberately does not classify retryability or create another
    attempt. It recognizes only the existing position-one terminal evidence
    that currently has no retry axis, then uses the already-defined rejection
    state and records the persisted failure cause in the transition audit log.
    """
    attempts = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=candidate.id,
        stage="winner-revalidation",
    ).attempts
    blocked = next(
        (
            attempt
            for attempt in attempts
            if attempt.shortlist_position == 1
            and attempt.retry_ordinal >= 2
            and attempt.state == "COMMITTED"
            and attempt.verdict == "INCONCLUSIVE"
            and attempt.receipt_json is None
            and attempt.evidence_valid
        ),
        None,
    )
    if blocked is None:
        return None
    outcome = json.loads(blocked.outcome_json or "{}")
    if outcome.get("status") != "execution_failed":
        return None
    error = outcome.get("error")
    if isinstance(error, dict):
        error_type = error.get("type")
        message = error.get("message")
        detail = ":".join(
            str(value) for value in (error_type, message) if isinstance(value, str) and value
        )
    elif isinstance(error, str):
        detail = error
    else:
        detail = "unknown-error"
    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_fn(),
        usage=usage,
        reason=(
            "winner-revalidation:inconclusive:retries-exhausted:"
            f"position=1:error={detail}"
        ),
    )


def record_revalidation_rejection(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    now_utc: str,
) -> Candidate:
    """Reject only from a persisted two-attempt decisive NONE_PASS."""
    outcome = FunnelCalibrationRepository(conn).outcome(candidate.id)
    if outcome is None or outcome.verdict != "FAIL":
        raise TypeError("revalidation rejection requires persisted NONE_PASS evidence")
    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_utc,
        usage=usage,
        reason="winner-revalidation:rejected:shortlist-two-none-pass",
    )


def record_selected_revalidation_expectancy_rejection(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    selected_parameters_json: str,
    attempt_id: str,
    backtest_id: int,
    now_utc: str,
) -> Candidate:
    """Reject only a selected authenticated winner with non-positive paired expectancy."""
    funnel = FunnelCalibrationRepository(conn)
    outcome = funnel.outcome(candidate.id)
    evidence = CandidateBacktestRepository(conn).get_evidence(
        candidate.id, "winner-revalidation"
    )
    if (
        outcome is None
        or outcome.verdict != "PASS"
        or outcome.selected_shortlist_position not in (1, 2)
        or outcome.selected_parameters_json != selected_parameters_json
        or evidence is None
        or evidence.backtest_id != backtest_id
    ):
        raise TypeError("selected expectancy rejection requires accepted decisive evidence")
    decisive = funnel.get_attempt(candidate.id, outcome.selected_shortlist_position)
    if (
        decisive is None
        or decisive.professional_attempt_id != attempt_id
        or decisive.parameters_json != selected_parameters_json
    ):
        raise TypeError("selected expectancy rejection requires selected attempt identity")
    attempt = ProfessionalAttemptRepository(conn).require_passing_attempt(
        attempt_id=attempt_id, candidate_id=candidate.id, stage="winner-revalidation"
    )
    try:
        context = json.loads(evidence.inputs_json or "")
        paired = pair_deals(DealRepository(conn).list_for_backtest(backtest_id))
        nets = tuple(
            float(trade.profit + trade.commission + trade.swap) for trade in paired.trades
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TypeError("selected expectancy rejection requires complete paired evidence") from exc
    if (
        attempt.shortlist_position != outcome.selected_shortlist_position
        or context.get("attempt_id") != attempt_id
        or context.get("parameters_json") != selected_parameters_json
        or not paired.pairing_ok
        or not nets
        or not all(math.isfinite(net) for net in nets)
        or math.fsum(nets) / len(nets) > 0
    ):
        raise TypeError("selected expectancy rejection requires non-positive paired expectancy")
    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_utc,
        usage=usage,
        reason="winner-revalidation:rejected:selected-expectancy-non-positive",
    )

def record_backtest_result(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    report: BacktestReport,
    now_utc: str,
    reason: str = "",
) -> Candidate:
    """Advance `candidate` (must currently be `SMOKE_TEST_PASSED`, per
    `rtb.campaign.states.CANDIDATE_TRANSITIONS`) to `BACKTESTED`, using
    `report` as the sole evidence. Raises `TypeError` immediately --
    before `transition()` is even called, no mutation of any kind -- if
    `report` is not a real `rtb.tester.report.BacktestReport` instance.
    Every other failure mode (illegal source state, campaign not
    ACTIVE, a limits violation) is `rtb.campaign.machine.transition()`'s
    own fail-closed behavior, unchanged and delegated to it entirely."""
    if not isinstance(report, BacktestReport):
        raise TypeError(
            "record_backtest_result() requires a real "
            "rtb.tester.report.BacktestReport as `report` "
            f"(got {type(report)!r}) -- the BACKTESTED transition may "
            "never be driven by an arbitrary caller-supplied flag"
        )

    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.BACKTESTED,
        now_utc=now_utc,
        usage=usage,
        reason=reason
        or (
            f"backtest:trades={report.metrics.total_trades}:"
            f"net_profit={report.metrics.total_net_profit}"
        ),
    )


def record_compile_result(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    now_utc: str,
    ex5_path: Path | None = None,
    failure: str | None = None,
    reason: str = "",
) -> Candidate:
    """Advance `candidate` (must currently be `GENERATED`, per
    `rtb.campaign.states.CANDIDATE_TRANSITIONS`) to `COMPILED` on a
    successful compile, or reject it to `CANDIDATE_REJECTED` on a
    genuine (log-reported) compile failure (change
    `phase-9-compile-smoke-front`) -- mirrors `record_backtest_result()`
    above exactly one boundary writer per gate-owned/plain-edge target.

    EXACTLY one of `ex5_path`/`failure` must be supplied -- `TypeError`
    otherwise, before `transition()` is even called, no mutation of any
    kind. `ex5_path` must be a real `pathlib.Path` (`TypeError`
    otherwise, mirrors `record_backtest_result()`'s own `isinstance()`
    discipline) -- an arbitrary caller-supplied boolean/string "it
    compiled fine" flag can never substitute for the produced artifact
    path. Every other failure mode (illegal source state, campaign not
    ACTIVE, a limits violation) is `rtb.campaign.machine.transition()`'s
    own fail-closed behavior, unchanged and delegated to it entirely."""
    if (ex5_path is None) == (failure is None):
        raise TypeError(
            "record_compile_result() requires EXACTLY ONE of `ex5_path` "
            "or `failure` (got "
            f"ex5_path={ex5_path!r}, failure={failure!r}) -- a compile "
            "either succeeded (with a real produced artifact path) or "
            "failed (with a descriptive reason), never both and never "
            "neither"
        )

    if ex5_path is not None:
        if not isinstance(ex5_path, Path):
            raise TypeError(
                "record_compile_result() requires `ex5_path` to be a real "
                f"pathlib.Path (got {type(ex5_path)!r}) -- the COMPILED "
                "transition may never be driven by an arbitrary "
                "caller-supplied flag"
            )
        return transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.COMPILED,
            now_utc=now_utc,
            usage=usage,
            reason=reason or f"compile:ok:{ex5_path.name}",
        )

    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_utc,
        usage=usage,
        # `failure[:500]`: a defensive bound on an otherwise-unbounded
        # compiler error string folded into the transition reason -- the
        # full compile log still persists on disk in the job dir.
        reason=reason or ("compile:rejected:" + failure[:500]),
    )


def record_smoke_result(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    report: BacktestReport,
    min_smoke_trades: int,
    now_utc: str,
    reason: str = "",
) -> Candidate:
    """Advance `candidate` (must currently be `COMPILED`, per
    `rtb.campaign.states.CANDIDATE_TRANSITIONS`) to `SMOKE_TEST_PASSED`
    when the smoke backtest produced at least `min_smoke_trades` trades,
    or reject it to `CANDIDATE_REJECTED` otherwise (change
    `phase-9-compile-smoke-front`). Deliberately does NOT call
    `ingest_report()` -- the smoke run is a throwaway mechanical sanity
    check over a partial window, never evidence; the full in-sample
    backtest at the NEXT step (`SMOKE_TEST_PASSED -> BACKTESTED`) is the
    real ingested evidence.

    Raises `TypeError` immediately -- before `transition()` is even
    called, no mutation of any kind -- if `report` is not a real
    `rtb.tester.report.BacktestReport` instance (mirrors
    `record_backtest_result()`'s own `isinstance()` discipline). The
    pass/fail decision (`report.metrics.total_trades >=
    min_smoke_trades`) is always derived from the REAL parsed report,
    never a caller-supplied flag."""
    if not isinstance(report, BacktestReport):
        raise TypeError(
            "record_smoke_result() requires a real "
            "rtb.tester.report.BacktestReport as `report` "
            f"(got {type(report)!r}) -- the SMOKE_TEST_PASSED transition "
            "may never be driven by an arbitrary caller-supplied flag"
        )
    if (
        not isinstance(min_smoke_trades, int)
        or isinstance(min_smoke_trades, bool)
        or min_smoke_trades < 1
    ):
        # Mirrors `record_compile_result()`/`record_backtest_result()`'s
        # own writer-enforces-its-own-evidence-discipline precedent: a
        # `0` threshold makes `trades >= min_smoke_trades` always true,
        # voiding the dud-rejection path -- fail closed here too, not
        # only in `SmokeConfig.__post_init__`, so a direct caller can't
        # bypass it. Also fail closed on a non-`int` (JD R2 finding G7):
        # `float('nan') < 1` is `False`, so the plain `< 1` check above
        # alone is silently bypassed by a NaN threshold -- requiring a
        # real `int >= 1` closes that gap.
        raise TypeError(
            "record_smoke_result() requires min_smoke_trades to be an int >= 1 (got "
            f"{min_smoke_trades!r}) -- a value < 1, a non-int, or a nan/float threshold "
            "would void the dud-rejection path"
        )

    trades = report.metrics.total_trades
    passed = trades >= min_smoke_trades
    target = CandidateState.SMOKE_TEST_PASSED if passed else CandidateState.CANDIDATE_REJECTED
    default_reason = (
        f"smoke:{'passed' if passed else 'rejected'}:trades={trades}:min={min_smoke_trades}"
    )

    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=target,
        now_utc=now_utc,
        usage=usage,
        reason=reason or default_reason,
    )


def record_optimization_rejection(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    point_results: tuple[OptimizationPointResult, ...],
    min_trades_per_point: int,
    now_utc: str,
    reason: str = "",
) -> Candidate:
    """Reject `candidate` (must currently be `BACKTESTED`, per
    `rtb.campaign.states.CANDIDATE_TRANSITIONS`) to `CANDIDATE_REJECTED`
    because EVERY point of its in-sample optimization grid was measured
    and failed to make money (`net_profit <= 0`) -- the one
    `zero selectable points` cause that is a
    verdict on the candidate rather than an absence of evidence (see
    `rtb.optimization.errors.AllPointsUnprofitableError`).

    A fourth thin boundary writer in this module's existing family, for
    an edge the state machine ALREADY defines: `CANDIDATE_TRANSITIONS`
    lists `BACKTESTED -> CANDIDATE_REJECTED`, so nothing here introduces
    a state or an edge. Note this is the only rejection this module owns
    for that source state: `rtb.campaign.optimization_gate` has no
    `CANDIDATE_REJECTED` edge at all (its own docstring, step 2 --
    `passed` is always `True` there because it only ever sees a fully
    aggregated result with a real selected best point), and it cannot
    grow one, because on this path there IS no `OptimizationResult` to
    hand it: the builder raised instead of returning one.

    EVIDENCE DISCIPLINE, mirroring `record_smoke_result()`'s
    `isinstance()` check and its "the pass/fail decision is always
    derived from the REAL parsed report, never a caller-supplied flag":
    this writer does not accept "it was unprofitable" as an assertion. It
    re-derives the verdict itself from the raw `point_results`, through
    the SAME `whole_grid_unprofitable()` predicate the raise site used,
    and raises `TypeError` -- before `transition()` is called, no
    mutation of any kind -- if the evidence does not support it. Sharing
    one predicate rather than restating the rule is deliberate: a second
    copy of "what counts as unprofitable" is exactly how a gate rule and
    its consumer drift apart.

    `min_trades_per_point` must be a real `int >= 1` (`TypeError`
    otherwise, mirroring this module's own `min_smoke_trades` guard and
    for the same NaN-fail-open reason): callers should pass the
    CAMPAIGN's own `OptimizationConfig.min_trades_per_point`, not a value
    echoed back from the exception, so a floor that disagrees with the
    campaign's declared one fails this writer's re-derivation loudly
    instead of buying a rejection.

    Every other failure mode (illegal source state, campaign not ACTIVE,
    a limits violation) is `rtb.campaign.machine.transition()`'s own
    fail-closed behavior, unchanged and delegated to it entirely."""
    if (
        not isinstance(min_trades_per_point, int)
        or isinstance(min_trades_per_point, bool)
        or min_trades_per_point < 1
    ):
        raise TypeError(
            "record_optimization_rejection() requires min_trades_per_point to be an "
            f"int >= 1 (got {min_trades_per_point!r}) -- a non-int/nan floor makes the "
            "`total_trades >= floor` evidence check vacuously true and would buy a "
            "rejection verdict with no measured points behind it"
        )
    if not all(isinstance(result, OptimizationPointResult) for result in point_results):
        raise TypeError(
            "record_optimization_rejection() requires real "
            "rtb.optimization.models.OptimizationPointResult evidence as "
            "`point_results` -- the CANDIDATE_REJECTED transition may never be driven "
            "by an arbitrary caller-supplied flag"
        )
    if not whole_grid_unprofitable(point_results, min_trades_per_point=min_trades_per_point):
        raise TypeError(
            "record_optimization_rejection() re-derived the whole-grid unprofitability "
            f"verdict from the supplied {len(point_results)} point result(s) at "
            f"min_trades_per_point={min_trades_per_point!r} and it does NOT hold -- "
            "refusing to reject a candidate on evidence that does not support the "
            "verdict (an unmeasured, profitable, or degenerate point means "
            "INCONCLUSIVE, not rejected)"
        )

    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_utc,
        usage=usage,
        reason=reason
        or (
            f"optimization:rejected:all_points_unprofitable:points={len(point_results)}:"
            f"min_trades={min_trades_per_point}"
        ),
    )


def record_true_walk_forward_rejection(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    config: ProfessionalWalkForwardConfig,
    now_utc: str,
    reason: str = "",
) -> Candidate:
    """Reject an optimized candidate only from persisted, re-derived true-WFO FAIL evidence."""
    result = require_authenticated_true_walk_forward_failure(
        conn,
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        config=config,
    )
    measured = true_walk_forward_measurements(result)
    failures = []
    if measured.total_forward_net_profit <= 0:
        failures.append(
            f"quantity=total_forward_net_profit:value={measured.total_forward_net_profit}:"
            "threshold=0.0"
        )
    if measured.profitable_forward_fraction < config.min_profitable_fold_fraction:
        failures.append(
            f"quantity=profitable_forward_fraction:value={measured.profitable_forward_fraction}:"
            f"threshold={config.min_profitable_fold_fraction}"
        )
    if measured.max_forward_profit_share > config.max_fold_profit_share:
        failures.append(
            f"quantity=max_forward_profit_share:value={measured.max_forward_profit_share}:"
            f"threshold={config.max_fold_profit_share}"
        )
    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_utc,
        usage=usage,
        reason="true_walk_forward:rejected:" + ";".join(failures),
    )


def record_sensitivity_rejection(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    result: SensitivityResult,
    config: SensitivityConfig,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
    now_utc: str,
) -> Candidate:
    require_persisted_sensitivity_failure(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=config,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
    )
    reason = _sensitivity_rejection_reason(result, config)
    return transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=now_utc,
        usage=usage,
        reason=reason,
    )


def _sensitivity_rejection_reason(result: SensitivityResult, config: SensitivityConfig) -> str:
    """Describe exactly the failed configured sensitivity terms.

    A declared distribution criterion names its own terms, the ones the gate
    applied (`sensitivity_criterion_from_config`); the legacy robust-point
    fraction is never cited for it.
    """
    failures: list[str] = []
    if result.baseline_net_profit <= 0:
        failures.append(f"baseline_net_profit:value={result.baseline_net_profit}:threshold=0")
    policy = getattr(config, "criterion", None)
    if policy is not None:
        from rtb.sensitivity.profile_config import distribution_statistics

        stats = distribution_statistics(result)
        if stats is None:
            failures.append("neighbor_distribution:unavailable")
        else:
            fraction, median, p25 = stats
            if fraction < policy.min_profitable_neighbor_fraction:
                failures.append(
                    f"profitable_neighbor_fraction:value={fraction}:"
                    f"threshold={policy.min_profitable_neighbor_fraction}"
                )
            median_floor = policy.min_median_retention * result.baseline_net_profit
            if median < median_floor:
                failures.append(
                    f"median_neighbor_net_profit:value={median}:threshold={median_floor}"
                )
            if p25 <= 0:
                failures.append(f"p25_neighbor_net_profit:value={p25}:threshold=0")
    elif result.robust_point_fraction < config.min_robust_point_fraction:
        failures.append(
            "robust_point_fraction:"
            f"value={result.robust_point_fraction}:"
            f"threshold={config.min_robust_point_fraction}"
        )
    if not failures:
        raise ValueError(
            "persisted sensitivity failure did not identify a failed configured criterion"
        )
    return "sensitivity:rejected:" + ";".join(failures)


def generate_candidate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    usage: CampaignUsage,
    candidate_id: str,
    params_json: str,
    generation: int,
    parameter_count: int,
    complexity_score: float,
    created_at_utc: str,
    lineage_strategy_id: str | None = None,
) -> Candidate:
    """Create one new `IDEA`-state candidate for `campaign`. Guard
    order: `guard_candidate_generation_allowed()` (PR3) first, then
    `enforce_campaign_limits()` (PR2) against caller-supplied `usage`,
    then -- only if both pass -- `CandidateRepository.create()` (PR1),
    which layers its own independent, trigger-backed refusal on top.
    No candidate row is ever inserted if either guard raises."""
    guard_candidate_generation_allowed(conn, campaign)
    enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=created_at_utc)

    return CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id=candidate_id,
        params_json=params_json,
        generation=generation,
        parameter_count=parameter_count,
        complexity_score=complexity_score,
        created_at_utc=created_at_utc,
        lineage_strategy_id=lineage_strategy_id,
    )
