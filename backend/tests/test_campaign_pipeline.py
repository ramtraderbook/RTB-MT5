"""Unit tests for the `phase-9-compile-smoke-front` boundary writers in
`rtb.campaign.pipeline`: `record_compile_result()` (`GENERATED ->
COMPILED` / `CANDIDATE_REJECTED`) and `record_smoke_result()`
(`COMPILED -> SMOKE_TEST_PASSED` / `CANDIDATE_REJECTED`).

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

import pytest

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import generate_candidate, record_compile_result, record_smoke_result
from rtb.campaign.states import CandidateState
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository, Candidate, TransitionLogRepository
from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal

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
    deals: list[TesterDeal] = []
    base_time = datetime(2020, 1, 1)
    for i in range(n_trades):
        deals.append(
            TesterDeal(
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
