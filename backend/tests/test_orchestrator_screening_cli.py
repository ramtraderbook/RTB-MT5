from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.fidelity import ExecutionFidelityPolicy
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateBacktestRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OptimizationResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import (
    BacktestOpeningRepository,
    BacktestRepository,
    DealRepository,
    StrategyRepository,
)

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}


def _screening_args(path: Path) -> argparse.Namespace:
    return argparse.Namespace(
        db=str(path), candidate_id="cand_review", screening_review=True,
        screening_decision=None, actor=None, report_base_url="http://reports.example",
    )


def test_screening_review_reconstructs_the_persisted_report_and_is_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review uses stored in-sample evidence and never opens an MT5 boundary."""
    import rtb.orchestrator.__main__ as orchestrator_main
    import rtb.reports_root as reports_root

    path = tmp_path / "screening.db"
    conn = db.connect(path)
    campaign = CampaignRepository(conn).create(
        campaign_id="camp_review", spec_json="{}", limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2020-02-01T00:00:00Z",
        validation_start_utc="2020-01-01T00:00:00Z", validation_end_utc="2020-02-01T00:00:00Z",
        oos_start_utc="2020-02-01T00:00:00Z", oos_end_utc="2020-03-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z", screening_opt_in=True,
        execution_fidelity=ExecutionFidelityPolicy(),
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="cand_review", state="IDEA", params_json="{}",
        generation=1, parameter_count=1, complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    StrategyRepository(conn).register(
        strategy_id="strategy", version=1, magic_number=1, symbol="EURUSD", timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest = BacktestRepository(conn).create(
        run_hash="a" * 64, strategy_id="strategy", strategy_version=1, magic_number=1,
        symbol="EURUSD", timeframe="M15", ingested_at_utc="2020-01-02T00:00:00Z",
        total_net_profit=10.0, gross_profit=10.0, gross_loss=0.0, profit_factor=1.0,
        expected_payoff=10.0, total_trades=1, max_drawdown=1.0, max_drawdown_percent=0.1,
    )
    DealRepository(conn).create_many(backtest.id, [{
        "seq": 0, "time_utc": "2020-01-02T00:00:00Z", "deal_ticket": 1, "symbol": "EURUSD",
        "type": "sell", "direction": "out", "volume": 1.0, "price": 1.0, "order_ticket": 1,
        "commission": 0.0, "swap": 0.0, "profit": 10.0, "balance": 10010.0, "comment": "",
    }])
    BacktestOpeningRepository(conn).record(
        backtest_id=backtest.id, opening_balance=10000.0,
        opening_balance_at_utc="2020-01-01T00:00:00Z",
    )
    CandidateBacktestRepository(conn).record(
        candidate_id=candidate.id, stage="in-sample", backtest_id=backtest.id,
        recorded_at_utc="2020-01-02T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate.id,))
    OptimizationResultRepository(conn).insert(
        candidate_id=candidate.id, pass_number=1, base_params_json='{"period": 14}',
        grid_points_json='[{"period": 14}, {"period": 21}]',
        grid_metrics_json='[{"net_profit": 10.0}, {"net_profit": 25.0}]',
        scores_json="[1.0, 2.5]", objective_name="net_profit_over_max_drawdown",
        best_index=1, best_params_json='{"period": 21}', best_score=2.5,
        evaluation_from_utc="2020-01-01T00:00:00Z",
        evaluation_to_utc="2020-02-01T00:00:00Z", passed=True,
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state='OPTIMIZED' WHERE id=?", (candidate.id,))
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', ?)",
        (campaign.id, candidate.id, "2020-01-03T00:00:00Z"),
    )
    conn.execute("UPDATE candidates SET state='OUT_OF_SAMPLE_PASSED' WHERE id=?", (candidate.id,))
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id, fold_windows_json='[{"fold": 1}]',
        fold_metrics_json='[{"net_profit": 12.0}]', profitable_fold_fraction=0.75,
        max_fold_profit_share=0.4, passed=True, recorded_at_utc="2020-01-04T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state='WALK_FORWARD_PASSED' WHERE id=?", (candidate.id,))
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id, base_params_json='{"period": 21}',
        grid_points_json='[{"period": 20}, {"period": 22}]',
        grid_metrics_json='[{"net_profit": 20.0}, {"net_profit": 21.0}]',
        robust_point_fraction=0.8, baseline_net_profit=25.0,
        evaluation_from_utc="2020-01-01T00:00:00Z",
        evaluation_to_utc="2020-02-01T00:00:00Z", passed=True,
        recorded_at_utc="2020-01-05T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state='SENSITIVITY_PASSED' WHERE id=?", (candidate.id,))
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id, passed=True, real_max_drawdown=7.5,
        result_json='{"risk_of_ruin": 0.02}', recorded_at_utc="2020-01-06T00:00:00Z",
    )
    conn.commit()
    conn.close()

    report = tmp_path / "reports" / candidate.candidate_id / "screening.html"
    report.parent.mkdir(parents=True)
    report.write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(reports_root, "default_reports_root", lambda: report.parents[1])

    calls = []
    from rtb.tester import performance

    real_summary = performance.summarize_backtest_report

    def summarize(report):
        calls.append(report)
        return real_summary(report)

    monkeypatch.setattr(performance, "summarize_backtest_report", summarize)
    document, code = orchestrator_main._screening_document(_screening_args(path))

    assert code == 0
    assert len(calls) == 1
    review = document["screening_review"]
    assert set(review["in_sample_performance"]) == {
        "net_profit", "gross_profit", "gross_loss", "profit_factor",
        "return_to_max_drawdown", "trade_count", "deal_count", "max_drawdown",
        "max_drawdown_percent", "max_stagnation_days", "expected_payoff",
        "win_rate_percent", "average_win", "average_loss", "final_balance",
        "first_trade_at", "last_trade_at", "balance_series_starts_at",
        "balance_series_ends_at",
    }
    assert review["in_sample_performance"]["final_balance"] == 10010.0
    assert review["in_sample_performance"]["return_to_max_drawdown"] == 10.0
    assert review["selected_grid_point"] == {
        "pass_number": 1, "best_index": 1, "best_params": {"period": 21},
        "best_score": 2.5, "objective_name": "net_profit_over_max_drawdown",
        "evaluation_from_utc": "2020-01-01T00:00:00Z",
        "evaluation_to_utc": "2020-02-01T00:00:00Z", "passed": True,
        "recorded_at_utc": "2020-01-03T00:00:00Z",
    }
    assert review["robustness"] == {
        "walk_forward": {
            "passed": True, "profitable_fold_fraction": 0.75, "max_fold_profit_share": 0.4,
            "fold_windows": [{"fold": 1}], "fold_metrics": [{"net_profit": 12.0}],
            "recorded_at_utc": "2020-01-04T00:00:00Z",
        },
        "sensitivity": {
            "passed": True, "robust_point_fraction": 0.8, "baseline_net_profit": 25.0,
            "grid_points": [{"period": 20}, {"period": 22}],
            "grid_metrics": [{"net_profit": 20.0}, {"net_profit": 21.0}],
            "evaluation_from_utc": "2020-01-01T00:00:00Z",
            "evaluation_to_utc": "2020-02-01T00:00:00Z",
            "recorded_at_utc": "2020-01-05T00:00:00Z",
        },
        "monte_carlo": {
            "passed": True, "real_max_drawdown": 7.5, "result": {"risk_of_ruin": 0.02},
            "recorded_at_utc": "2020-01-06T00:00:00Z",
        },
    }
    assert review["report_links"] == [{
        "file": report.resolve().as_uri(),
        "http": "http://reports.example/reports/cand_review/screening.html",
    }]
    assert review["calibration"] == {
        "observations": 0,
        "first_passes": 0,
        "second_passes": 0,
        "failures": 0,
        "first_choice_pass_rate": None,
        "second_choice_pass_rate": None,
        "no_pass_rate": None,
        "status": "CALIBRATING",
    }
    assert review["calibration_warnings"] == [
        "Global scope: calibration aggregates all candidates under the policy, "
        "not this campaign alone.",
        "Operator-continuation selection bias: only candidates continued by an "
        "operator acquire Model4 results.",
        "No rate while CALIBRATING: counts are shown, but pass rates remain "
        "unavailable until the policy minimum observations.",
        "Swap drift: Model1 and Model4 runs use swap rates in force at different times.",
    ]
    # The count is the number the operator weighs against ~7 hours, so it names
    # BOTH decisive runs: the earlier wording counted only the shortlist
    # revalidations and silently dropped the final Model4 OOS run.
    assert review["model4_continuation_cost"] == (
        "Continuation spends one Model4 shortlist revalidation over the full training "
        "window plus the final Model4 OOS run -- two decisive runs -- and a third if "
        "the first shortlist member fails and the predeclared second is attempted. "
        "M1 screening never approves."
    )

    from rtb.storage.screening import ScreeningRepository

    recorded: dict[str, object] = {}

    def record(_self, **kwargs):
        recorded.update(kwargs)
        return SimpleNamespace(decision="continue", actor="operator", recorded_at_utc="now")

    monkeypatch.setattr(ScreeningRepository, "record", record)
    decision, decision_code = orchestrator_main._screening_document(
        argparse.Namespace(
            db=str(path), candidate_id="cand_review", screening_review=False,
            screening_decision="continue", actor="operator", report_base_url="unused",
        )
    )
    assert decision_code == 0
    assert decision["actor"] == "operator"
    assert recorded == {
        "candidate_id": candidate.id, "campaign_id": campaign.id, "decision": "continue",
        "actor": "operator", "recorded_at_utc": recorded["recorded_at_utc"],
    }


def test_screening_decision_requires_actor_before_a_database_write(tmp_path: Path) -> None:
    import rtb.orchestrator.__main__ as orchestrator_main

    with pytest.raises(SystemExit) as error:
        orchestrator_main._parse_args([
            "--screening-decision", "continue", "--candidate-id", "cand", "--db",
            str(tmp_path / "x.db"),
        ])

    assert error.value.code == 2
