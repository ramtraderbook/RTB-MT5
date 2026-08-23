"""Unit tests for the `phase-9-compile-smoke-front` boundary writers in
`rtb.campaign.pipeline`: `record_compile_result()` (`GENERATED ->
COMPILED` / `CANDIDATE_REJECTED`) and `record_smoke_result()`
(`COMPILED -> SMOKE_TEST_PASSED` / `CANDIDATE_REJECTED`), plus
`record_optimization_rejection()` (`BACKTESTED -> CANDIDATE_REJECTED`
for a wholly-unprofitable optimization grid).

Mirrors `test_campaign_integration.py`'s own established convention:
campaign/candidate setup helpers are duplicated locally rather than
imported across test files. Entirely against real `sqlite3` (`:memory:`)
-- no fakes needed for these thin writers, only a real
`rtb.tester.report.BacktestReport` for `record_smoke_result()`'s
`isinstance()` check."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import (
    _sensitivity_rejection_reason,
    generate_candidate,
    record_compile_result,
    record_optimization_rejection,
    record_smoke_result,
    record_true_walk_forward_rejection,
)
from rtb.campaign.states import CandidateState
from rtb.optimization.models import OptimizationPointResult
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.models import SensitivityResult
from rtb.storage import db
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    Candidate,
    CandidateRepository,
    TransitionLogRepository,
)
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.walkforward.errors import FoldExecutionError
from rtb.walkforward.professional import (
    ForwardMetrics,
    FrozenSelection,
    ProfessionalWalkForwardConfig,
    TrueWalkForwardEvidenceRepository,
    WalkForwardMode,
    build_forward_windows,
    run_true_walk_forward,
)

_GENEROUS_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)


def test_sensitivity_rejection_reason_names_only_baseline_failure() -> None:
    result = SensitivityResult(
        n_points=0,
        base_params={},
        grid_points=(),
        point_results=(),
        baseline_net_profit=0.0,
        robust_point_fraction=1.0,
        neighbor_degradation_threshold=0.5,
        worst_point_net_profit=0.0,
    )

    reason = _sensitivity_rejection_reason(
        result,
        SensitivityConfig(perturbations=(ParameterPerturbation(name="period", step=1, n_steps=1),)),
    )

    assert "baseline_net_profit:value=0.0:threshold=0" in reason
    assert "robust_point_fraction" not in reason


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate_at_generated(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str
) -> Candidate:
    candidate = generate_candidate(
        conn,
        campaign=campaign,
        usage=_SAFE_USAGE,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
    )
    return machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.GENERATED,
        now_utc="2020-01-03T00:00:00Z",
        usage=_SAFE_USAGE,
    )


def _make_candidate_at_compiled(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str
) -> Candidate:
    candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id=candidate_id)
    return machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.COMPILED,
        now_utc="2020-01-04T00:00:00Z",
        usage=_SAFE_USAGE,
    )


def _make_report(n_trades: int) -> BacktestReport:
    deals: list[_TesterDeal] = []
    base_time = datetime(2020, 1, 1)
    for i in range(n_trades):
        deals.append(
            _TesterDeal(
                time=base_time,
                deal=i + 1,
                symbol="EURUSD",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
                order=i + 1,
                commission=0.0,
                swap=0.0,
                profit=0.0,
                balance=10000.0,
                comment="",
            )
        )
    metrics = BacktestMetrics(
        total_net_profit=1.0,
        gross_profit=1.0,
        gross_loss=0.0,
        profit_factor=1.0,
        expected_payoff=1.0,
        total_trades=n_trades,
        max_drawdown=0.0,
        max_drawdown_percent=0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


class TestRecordCompileResultExactlyOneOf:
    """Neither/both of `ex5_path`/`failure` is a caller programming
    error -- `TypeError` before any mutation."""

    def test_neither_supplied_raises_type_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_neither")
        candidate = _make_candidate_at_generated(
            conn, campaign=campaign, candidate_id="cand_neither"
        )

        with pytest.raises(TypeError, match="EXACTLY ONE"):
            record_compile_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                now_utc="2020-01-05T00:00:00Z",
            )

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == ["GENERATED"]

    def test_both_supplied_raises_type_error_no_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_both")
        candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id="cand_both")

        with pytest.raises(TypeError, match="EXACTLY ONE"):
            record_compile_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                now_utc="2020-01-05T00:00:00Z",
                ex5_path=Path("fake.ex5"),
                failure="boom",
            )

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == ["GENERATED"]

    def test_non_path_ex5_path_raises_type_error(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_bad_path")
        candidate = _make_candidate_at_generated(
            conn, campaign=campaign, candidate_id="cand_bad_path"
        )

        with pytest.raises(TypeError, match="pathlib.Path"):
            record_compile_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                now_utc="2020-01-05T00:00:00Z",
                ex5_path="fake.ex5",  # type: ignore[arg-type]
            )


class TestRecordCompileResultSuccessAndFailure:
    def test_ex5_path_success_transitions_to_compiled_with_reason(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_compile_ok")
        candidate = _make_candidate_at_generated(
            conn, campaign=campaign, candidate_id="cand_compile_ok"
        )

        result = record_compile_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            now_utc="2020-01-05T00:00:00Z",
            ex5_path=Path("MyEA.ex5"),
        )

        assert result.state == CandidateState.COMPILED.value
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert log[-1].to_state == "COMPILED"
        assert log[-1].reason == "compile:ok:MyEA.ex5"

    def test_failure_rejects_candidate_with_truncated_reason(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_compile_fail")
        candidate = _make_candidate_at_generated(
            conn, campaign=campaign, candidate_id="cand_compile_fail"
        )
        long_failure = "x" * 900

        result = record_compile_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            now_utc="2020-01-05T00:00:00Z",
            failure=long_failure,
        )

        assert result.state == CandidateState.CANDIDATE_REJECTED.value
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert log[-1].to_state == "CANDIDATE_REJECTED"
        assert log[-1].reason == "compile:rejected:" + long_failure[:500]
        assert len(log[-1].reason) == len("compile:rejected:") + 500


class TestRecordSmokeResultRequiresARealReport:
    @pytest.mark.parametrize("bogus_report", [True, "smoke-ok", 1, None, {"passed": True}])
    def test_non_backtestreport_argument_raises_type_error_no_mutation(
        self, conn: sqlite3.Connection, bogus_report: object
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_smoke_bad_report")
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_smoke_bad_report"
        )

        with pytest.raises(TypeError, match="BacktestReport"):
            record_smoke_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                report=bogus_report,  # type: ignore[arg-type]
                min_smoke_trades=1,
                now_utc="2020-01-06T00:00:00Z",
            )

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == ["GENERATED", "COMPILED"]


class TestRecordSmokeResultRejectsNonPositiveMinSmokeTrades:
    """FIX 7 (Judgment Day): `min_smoke_trades=0` would make the pass
    condition `trades >= 0` always true, silently voiding the
    dud-rejection path -- `record_smoke_result()` must fail closed
    itself, mirroring `SmokeConfig.__post_init__`'s own guard, so a
    direct caller can't bypass it."""

    @pytest.mark.parametrize("bad_min_smoke_trades", [0, -1])
    def test_non_positive_min_smoke_trades_raises_no_mutation(
        self, conn: sqlite3.Connection, bad_min_smoke_trades: int
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_smoke_zero_min")
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_smoke_zero_min"
        )
        report = _make_report(n_trades=0)

        with pytest.raises(TypeError, match="min_smoke_trades"):
            record_smoke_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                report=report,
                min_smoke_trades=bad_min_smoke_trades,
                now_utc="2020-01-06T00:00:00Z",
            )

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == ["GENERATED", "COMPILED"]

    def test_nan_min_smoke_trades_raises_no_mutation(self, conn: sqlite3.Connection) -> None:
        """G7 (JD R2): `float('nan') < 1` is `False`, so the plain
        `< 1` check alone would silently accept a NaN threshold and void
        the dud-rejection path -- `record_smoke_result()` must require a
        real `int` too."""
        campaign = _make_campaign(conn, campaign_id="camp_smoke_nan_min")
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_smoke_nan_min"
        )
        report = _make_report(n_trades=0)

        with pytest.raises(TypeError, match="min_smoke_trades"):
            record_smoke_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                report=report,
                min_smoke_trades=float("nan"),  # type: ignore[arg-type]
                now_utc="2020-01-06T00:00:00Z",
            )

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == ["GENERATED", "COMPILED"]


class TestRecordSmokeResultPassAndReject:
    def test_trades_at_or_above_threshold_passes_to_smoke_test_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_smoke_pass")
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_smoke_pass"
        )
        report = _make_report(n_trades=3)

        result = record_smoke_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            report=report,
            min_smoke_trades=3,
            now_utc="2020-01-06T00:00:00Z",
        )

        assert result.state == CandidateState.SMOKE_TEST_PASSED.value
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert log[-1].to_state == "SMOKE_TEST_PASSED"
        assert log[-1].reason == "smoke:passed:trades=3:min=3"

    def test_trades_below_threshold_rejects_candidate(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_smoke_dud")
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_smoke_dud"
        )
        report = _make_report(n_trades=0)

        result = record_smoke_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            report=report,
            min_smoke_trades=1,
            now_utc="2020-01-06T00:00:00Z",
        )

        assert result.state == CandidateState.CANDIDATE_REJECTED.value
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert log[-1].to_state == "CANDIDATE_REJECTED"
        assert log[-1].reason == "smoke:rejected:trades=0:min=1"


def _make_candidate_at_backtested(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str
) -> Candidate:
    candidate = _make_candidate_at_compiled(conn, campaign=campaign, candidate_id=candidate_id)
    for state, when in (
        (CandidateState.SMOKE_TEST_PASSED, "2020-01-05T00:00:00Z"),
        (CandidateState.BACKTESTED, "2020-01-06T00:00:00Z"),
    ):
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=state,
            now_utc=when,
            usage=_SAFE_USAGE,
        )
    return candidate


def _points(
    n: int = 3, *, net_profit: float = -100.0, max_drawdown: float = 10.0, total_trades: int = 40
) -> tuple[OptimizationPointResult, ...]:
    return tuple(
        OptimizationPointResult(
            index=index,
            offsets={"period": index - 1},
            net_profit=net_profit,
            max_drawdown=max_drawdown,
            total_trades=total_trades,
        )
        for index in range(n)
    )


class TestRecordOptimizationRejection:
    """The `BACKTESTED -> CANDIDATE_REJECTED` boundary writer for the one
    optimization outcome that is a verdict (every measured grid point
    lost money) rather than an absence of evidence."""

    def test_measured_losing_grid_rejects_the_candidate(self, conn: sqlite3.Connection) -> None:
        """PINS the happy path: real evidence -> the terminal rejected
        state, over an edge `CANDIDATE_TRANSITIONS` already defines."""
        campaign = _make_campaign(conn, campaign_id="camp_opt_reject")
        candidate = _make_candidate_at_backtested(
            conn, campaign=campaign, candidate_id="cand_opt_reject"
        )

        result = record_optimization_rejection(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            point_results=_points(),
            min_trades_per_point=10,
            now_utc="2020-01-07T00:00:00Z",
        )

        assert result.state == CandidateState.CANDIDATE_REJECTED.value
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert log[-1].from_state == CandidateState.BACKTESTED.value
        assert log[-1].to_state == CandidateState.CANDIDATE_REJECTED.value
        assert log[-1].reason == (
            "optimization:rejected:all_points_unprofitable:points=3:min_trades=10"
        )

    @pytest.mark.parametrize(
        ("points", "floor"),
        [
            # A profitable point in the grid -- not a unanimous verdict.
            (_points(2) + _points(1, net_profit=5.0), 10),
            # Unmeasured points: 40 trades against a floor of 100.
            (_points(), 100),
            # Degenerate drawdown: the report contradicts itself.
            (_points(max_drawdown=0.0), 10),
            # No evidence at all.
            ((), 10),
        ],
    )
    def test_evidence_that_does_not_support_the_verdict_is_refused(
        self, conn: sqlite3.Connection, points: tuple, floor: int
    ) -> None:
        """PINS the evidence discipline: this writer RE-DERIVES the
        verdict from the raw per-point metrics through the SAME shared
        predicate the raise site used, and refuses -- before any
        mutation -- when the evidence does not support it. A caller
        cannot buy a terminal rejection by asserting one."""
        campaign = _make_campaign(conn, campaign_id="camp_opt_refuse")
        candidate = _make_candidate_at_backtested(
            conn, campaign=campaign, candidate_id="cand_opt_refuse"
        )
        before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))

        with pytest.raises(TypeError):
            record_optimization_rejection(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                point_results=points,
                min_trades_per_point=floor,
                now_utc="2020-01-07T00:00:00Z",
            )
        assert candidate.state == CandidateState.BACKTESTED.value
        assert len(TransitionLogRepository(conn).list_for_campaign(campaign.id)) == before

    @pytest.mark.parametrize("floor", [0, -1, True, 10.0, float("nan")])
    def test_a_floor_that_is_not_a_real_int_is_refused(
        self, conn: sqlite3.Connection, floor: object
    ) -> None:
        """PINS the same NaN-fail-open guard `record_smoke_result()`
        applies to `min_smoke_trades`, in the direction that matters for
        a FLOOR: `total_trades < float('nan')` is `False`, so a NaN floor
        would admit every point as adequately measured and make the
        evidence check vacuous on the PERMISSIVE side. Refused at the
        writer, not only at the config."""
        campaign = _make_campaign(conn, campaign_id="camp_opt_floor")
        candidate = _make_candidate_at_backtested(
            conn, campaign=campaign, candidate_id="cand_opt_floor"
        )

        with pytest.raises(TypeError):
            record_optimization_rejection(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                point_results=_points(),
                min_trades_per_point=floor,  # type: ignore[arg-type]
                now_utc="2020-01-07T00:00:00Z",
            )

    def test_a_fabricated_point_result_is_refused(self, conn: sqlite3.Connection) -> None:
        """PINS the `isinstance()` half, mirroring
        `record_smoke_result()`'s own real-`BacktestReport` check: a
        duck-typed stand-in carrying the right attribute names can never
        substitute for real engine evidence."""
        campaign = _make_campaign(conn, campaign_id="camp_opt_fake")
        candidate = _make_candidate_at_backtested(
            conn, campaign=campaign, candidate_id="cand_opt_fake"
        )
        fake = SimpleNamespace(
            index=0, offsets={}, net_profit=-1.0, max_drawdown=1.0, total_trades=999
        )

        with pytest.raises(TypeError):
            record_optimization_rejection(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                point_results=(fake,),  # type: ignore[arg-type]
                min_trades_per_point=10,
                now_utc="2020-01-07T00:00:00Z",
            )


def test_true_wfo_rejection_refuses_a_forged_fail_before_transition(
    conn: sqlite3.Connection,
) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_true_wfo_forged_fail")
    candidate = _make_candidate_at_backtested(
        conn, campaign=campaign, candidate_id="cand_true_wfo_forged_fail"
    )
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 2, 20, 5, 5)
    result = run_true_walk_forward(
        build_forward_windows(campaign.train_start_utc, campaign.oos_start_utc, config),
        select_fn=lambda window: FrozenSelection({}, window.train_from, window.train_to, "a" * 64),
        evaluate_fn=lambda _window, _parameters: ForwardMetrics(-1.0, 10),
    )
    TrueWalkForwardEvidenceRepository(conn).append(
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        config=config,
        result=result,
        verdict="FAIL",
        recorded_at_utc="2020-01-07T00:00:00Z",
    )
    before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))

    with pytest.raises(FoldExecutionError, match="plan is absent"):
        record_true_walk_forward_rejection(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            config=config,
            now_utc="2020-01-08T00:00:00Z",
        )

    assert CandidateRepository(conn).get(candidate.candidate_id).state == "BACKTESTED"
    assert len(TransitionLogRepository(conn).list_for_campaign(campaign.id)) == before
