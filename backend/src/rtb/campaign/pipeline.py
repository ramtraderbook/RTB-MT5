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
"""

from __future__ import annotations

import sqlite3

from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.machine import transition
from rtb.campaign.service import guard_candidate_generation_allowed
from rtb.campaign.states import CandidateState
from rtb.storage.campaigns import Campaign, Candidate, CandidateRepository
from rtb.tester.report import BacktestReport

__all__ = ["generate_candidate", "record_backtest_result"]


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
