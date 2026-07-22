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
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.machine import transition
from rtb.campaign.service import guard_candidate_generation_allowed
from rtb.campaign.states import CandidateState
from rtb.storage.campaigns import Campaign, Candidate, CandidateRepository
from rtb.tester.report import BacktestReport

__all__ = [
    "generate_candidate",
    "record_backtest_result",
    "record_compile_result",
    "record_smoke_result",
]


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
