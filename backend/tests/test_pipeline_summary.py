"""Read-only closure projection contract without a terminal or operational database."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

import rtb.reporting.pipeline_summary as summary_module
from rtb.reporting.pipeline_summary import Measurement, project, render


def test_missing_database_is_not_created_and_active_job_is_not_reported_stopped(tmp_path):
    path = tmp_path / "missing.db"
    result = project(path, "candidate", {
        "status": "error", "stage": "job_progress",
        "outcome": {"job_state": "running"},
    })
    text = render(result)
    assert "| job | running |" in text
    assert "| IS | unavailable |" in text
    assert "| OOS | unavailable |" in text
    assert "stopped" not in text
    assert not path.exists()


def test_unreadable_database_and_untrusted_fields_are_safe(tmp_path):
    path = tmp_path / "invalid.db"
    path.write_bytes(b"not sqlite")
    before = path.read_bytes()
    result = project(path, "candidate", {"status": "error", "stage": "bad|\nsecret"})
    text = render(result)
    assert "Persisted evidence unavailable or unreadable" in text
    assert "bad|" not in text
    assert path.read_bytes() == before


def test_candidate_transition_and_measurements_are_projected_without_writes(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE marker (value TEXT)")
    conn.execute("INSERT INTO marker VALUES ('unchanged')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")
    ))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(
            to_state="CANDIDATE_REJECTED",
            reason="optimization:rejected:profit:value=-1:threshold=0",
        )]
    ))
    monkeypatch.setattr(summary_module, "_measurement", lambda conn, candidate, stage, **kwargs:
                        Measurement("not recorded"))
    before = path.read_bytes()
    result = project(path, "candidate", {"status": "success"})
    assert result.outcome == "REJECTED"
    assert "value=-1:threshold=0" in render(result)
    assert "| OOS | unavailable |" in render(result)
    assert path.read_bytes() == before


def test_pre_oos_robustness_and_unreached_oos_are_visible(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="OPTIMIZED")
    ))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: []
    ))
    monkeypatch.setattr(summary_module, "_measurement", lambda conn, candidate, stage, **kwargs:
                        Measurement("not recorded"))
    result = project(path, "candidate", {"status": "success"})
    text = render(result)
    assert "| monte-carlo | unknown |" in text
    assert "| out-of-sample | unknown |" in text


def test_oos_authority_does_not_query_candidate_stage_attribution(monkeypatch):
    def forbidden(*args):
        raise AssertionError("OOS must use the campaign result authority")

    monkeypatch.setattr(summary_module, "CandidateBacktestRepository", forbidden)
    monkeypatch.setattr(summary_module, "BacktestRepository", lambda conn: SimpleNamespace(
        get=lambda backtest_id: SimpleNamespace(total_net_profit=1.0, gross_profit=1.0,
            gross_loss=0.0, expected_payoff=1.0, max_drawdown=1.0,
            max_drawdown_percent=1.0)
    ))
    monkeypatch.setattr(summary_module, "BacktestOpeningRepository", lambda conn: SimpleNamespace(
        get=lambda backtest_id: None
    ))
    assert (
        summary_module._measurement(None, 1, "out-of-sample", backtest_id=1).status
        == "unavailable"
    )


def test_real_persisted_measurements_and_oos_authority(tmp_path):
    from rtb.storage import db
    from rtb.storage.campaigns import CandidateBacktestRepository, CandidateRepository
    from rtb.storage.repositories import BacktestOpeningRepository, StrategyRepository
    from tests.recall_fixtures import _seed_campaign, _seed_out_of_sample
    from tests.test_reporting_approval import _backtest, _deals

    path = tmp_path / "test.db"
    conn = db.connect(path)
    StrategyRepository(conn).register(strategy_id="s", version=1, magic_number=990500,
        symbol="EURUSD", timeframe="D1", created_at_utc="2020-01-01T00:00:00Z")
    _seed_campaign(conn, lineage_strategy_id="s")
    candidate = CandidateRepository(conn).get("cand-recall")
    for name in ("is", "oos"):
        backtest = _backtest(conn, "summary-" + name, trades=1)
        _deals(conn, backtest, [("buy", "in", 0.0), ("sell", "out", 10.0)])
        BacktestOpeningRepository(conn).record(backtest_id=backtest, opening_balance=10000.0,
            opening_balance_at_utc="2020-01-01T00:00:00Z")
        if name == "is":
            CandidateBacktestRepository(conn).record(candidate_id=candidate.id,
                stage="in-sample", backtest_id=backtest, recorded_at_utc="2020-01-01T00:00:00Z")
            conn.commit()
            first = project(path, "cand-recall", {"status": "success"})
            assert first.in_sample.summary.net_profit == 10.0
            assert first.out_of_sample.status == "not recorded"
            assert "IS opening capital: 10000.0; currency: unavailable" in render(first)
            from datetime import UTC, datetime

            from rtb.backtest_snapshot_contract import RunRole, SnapshotIdentity
            from rtb.native_report import parse_report_bytes
            from rtb.reporting.models import RunIdentity
            from rtb.storage.backtest_snapshot_service import build_snapshot_write
            from rtb.storage.backtest_snapshots import record_snapshot
            from tests.test_backtest_snapshot import deal, raw_report

            raw = raw_report((deal(2, "in"), deal(3, "out")))
            write = build_snapshot_write(
                raw, parse_report_bytes(raw),
                identity=SnapshotIdentity(candidate_id="cand-recall", run_identity="summary-is",
                    stage="in-sample", role=RunRole.INITIAL_IS, attempt_identity=None),
                run_identity=RunIdentity(symbol="EURUSD", period="D1",
                    candidate_id="cand-recall", stage="in-sample",
                    window_from="2024-01-01", window_to="2024-03-01"),
                created_at=datetime(2026, 9, 30, tzinfo=UTC), evidence_locator="fixture:report",
            )
            record_snapshot(conn, backtest_id=backtest, candidate_db_id=candidate.id,
                recorded_at_utc="2026-09-30T00:00:00Z", write=write,
                expected_stage="in-sample")
            conn.commit()
            assert "IS opening capital: 10000.0; currency: USD" in render(
                project(path, "cand-recall", {"status": "success"}))
        else:
            _seed_out_of_sample(conn, backtest_id=backtest)
    conn.close()
    result = project(path, "cand-recall", {"status": "success"})
    assert result.in_sample.summary.net_profit == 10.0
    assert result.out_of_sample.summary.net_profit == 10.0
    assert result.out_of_sample.capital == 10000.0
    assert result.out_of_sample.currency is None


@pytest.mark.parametrize(("reason", "expected"), [
    ("optimization:rejected:all_points_unprofitable:points=1:min_trades=30",
     "all_points_unprofitable: 1 grid point(s), none profitable with >= 30 trades "
     "(optimization:rejected:all_points_unprofitable:points=1:min_trades=30)"),
    ("smoke:rejected:trades=1:min=30",
     "smoke: observed 1 trades; required >= 30 (smoke:rejected:trades=1:min=30)"),
    ("optimization:rejected:profit:value=-1:threshold=0",
     "profit: observed -1; required 0 (optimization:rejected:profit:value=-1:threshold=0)"),
    ("optimization:rejected:other", "optimization:rejected:other (detail unavailable)"),
    ("", "Rejection detail unavailable"),
])
def test_rejection_reasons_through_closure(tmp_path, monkeypatch, reason, expected):
    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(
            to_state="CANDIDATE_REJECTED", reason=reason)]))
    assert f"Reason: {expected}" in render(project(path, "candidate", {"status": "success"}))


def test_retained_report_index_and_gate_reason_are_rendered():
    evidence = {"status": "error", "stage": "job_progress", "events": [
        {"event": "response", "tool": "get_operator_job_progress", "payload": {
            "state": "running", "report_index_url": "http://127.0.0.1:8010/reports/index.html"
        }}
    ]}
    result = project(None, None, evidence)
    assert "Reports: http://127.0.0.1:8010/reports/index.html" in render(result)
    assert "observed 0.5; required 1.0" in summary_module._reason(
        "montecarlo:rejected:robust_point_fraction:value=0.5:threshold=1.0")


def test_terminal_rejection_marks_oos_not_reached_only_with_funnel_authority(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(to_state="CANDIDATE_REJECTED",
            reason="optimization:rejected:net:value=-1:threshold=0")]))
    monkeypatch.setattr(summary_module, "OOSResultRepository", lambda conn: SimpleNamespace(
        get=lambda campaign: None))
    monkeypatch.setattr(summary_module, "ExecutionFidelityRepository", lambda conn: SimpleNamespace(
        require=lambda campaign: True))
    result = project(path, "candidate", {"status": "success"})
    assert "| out-of-sample | not reached | no OOS result |" in render(result)


def test_candidate_verdict_survives_unreadable_transition_log(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    result = project(path, "candidate", {"status": "error", "stage": "transport"})
    assert result.outcome == "REJECTED"
    assert "Persisted evidence unavailable" in result.reason


def test_candidate_state_alone_does_not_establish_approval(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="APPROVED_FOR_DEMO")))
    result = project(path, "candidate", {"status": "success"})
    assert result.outcome == "unknown"


def test_candidate_approval_requires_final_evaluation_authority(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="APPROVED_FOR_DEMO")))
    monkeypatch.setattr(summary_module, "get_final_evaluation", lambda conn, candidate:
                        SimpleNamespace(verdict="approved"))
    assert project(path, "candidate", {"status": "success"}).outcome == "APPROVED"


def test_revalidation_attempts_are_visible_without_asserting_pass(tmp_path, monkeypatch):
    path = tmp_path / "state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE professional_stage_attempts (candidate_id INTEGER, stage TEXT, "
                 "ordinal INTEGER, state TEXT, verdict TEXT)")
    conn.execute("INSERT INTO professional_stage_attempts VALUES (1, 'winner-revalidation', "
                 "1, 'COMMITTED', 'PASS')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="OPTIMIZED")))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: []))
    result = project(path, "candidate", {"status": "success"})
    assert (
        "| winner-revalidation | recorded | committed PASS (not authenticated) |" in render(result)
    )
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO professional_stage_attempts VALUES (1, 'winner-revalidation', "
                 "2, 'DISPATCHED', NULL)")
    conn.commit()
    conn.close()
    result = project(path, "candidate", {"status": "success"})
    assert (
        "| winner-revalidation | recorded | dispatch reservation; execution unknown |"
        in render(result)
    )


def test_positive_inconclusive_closure_and_sample_advisory(tmp_path):
    from rtb.storage import db
    from rtb.storage.campaigns import CandidateBacktestRepository
    from rtb.storage.repositories import StrategyRepository
    from tests.test_campaign_machine import _make_candidate, make_v4_campaign
    from tests.test_reporting_approval import _backtest, _deals

    path = tmp_path / "positive.db"
    conn = db.connect(path)
    StrategyRepository(conn).register(strategy_id="s", version=1, magic_number=990500,
        symbol="EURUSD", timeframe="D1", created_at_utc="2020-01-01T00:00:00Z")
    campaign_id = make_v4_campaign(conn, "camp-positive").id
    candidate = _make_candidate(conn, campaign_id, state="CANDIDATE_POSITIVE_INCONCLUSIVE",
                                candidate_id="positive-summary")
    backtest = _backtest(conn, "positive-summary-is", trades=2)
    _deals(conn, backtest, [("buy", "in", 0.0), ("sell", "out", 10.0),
                            ("buy", "in", 0.0), ("sell", "out", -5.0)])
    CandidateBacktestRepository(conn).record(candidate_id=candidate.id, stage="in-sample",
        backtest_id=backtest, recorded_at_utc="2020-01-01T00:00:00Z")
    conn.commit()
    conn.close()
    text = render(project(path, "positive-summary", {"status": "success"}))
    assert text == "\n".join([
        "RUN: unknown | Asset: unknown | Timeframe: unknown",
        "Outcome: POSITIVE_INCONCLUSIVE",
        "| Stage | Status | Detail |",
        "| --- | --- | --- |",
        "| out-of-sample | positive-inconclusive |  |",
        *[f"| {name} | unknown |  |" for name in (
            "generation", "compile", "static", "smoke", "semantic", "mint", "in-sample",
            "optimization", "walk-forward", "sensitivity", "monte-carlo",
            "winner-revalidation", "approval")],
        "| Measurement | Status | Net profit | Profit factor | Trades | Max DD % | "
        "Return/DD | Stagnation days |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        "| IS | unavailable | unavailable | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |",
        "IS opening capital: unavailable; currency: unavailable",
        "| OOS | unavailable | unavailable | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |",
        "OOS opening capital: unavailable; currency: unavailable",
        # Only the initial in-sample run exists here, so the caveat says so.
        "OOS sample advisory: likely_inconclusive; expected OOS trades 1.169398907103825 "
        "vs trades needed 35; Estimate from the initial (pre-optimization) in-sample run; "
        "the selected parameters may trade differently, and in-sample edges are usually "
        "optimistic. Advisory only; it never changes a verdict.",
        "Reason: Positivo no concluyente: ganó no disponible en el OOS y cumplió todas las "
        "condiciones salvo la significancia estadística. Acierto no disponible frente a no "
        "disponible necesario para el equilibrio; el intervalo del 95% (no disponible a no "
        "disponible) incluye el equilibrio, así que con no disponible operaciones la ventaja "
        "todavía no se distingue de la suerte. Operaciones necesarias: no disponible. "
        "No es una aprobación ni un rechazo.",
        "Reports: unavailable",
        "Next: No aprobado ni rechazado: el OOS ya se usó. Puede observarse en demo "
        "(decisión del operador) o evaluarse con más historia en una campaña nueva.",
    ])


@pytest.mark.parametrize(("mission_state", "job_state"), [
    ("NEEDS_DECISION", "lost"), ("unknown", "lost"), ("unknown", "refused"),
])
def test_a_technical_or_ambiguous_stop_keeps_precedence_over_the_outcome(
    tmp_path, mission_state, job_state,
):
    from rtb.storage import db
    from rtb.storage.campaigns import CandidateRepository
    from tests.test_campaign_machine import _make_candidate, make_v4_campaign

    path = tmp_path / "ambiguous.db"
    conn = db.connect(path)
    campaign_id = make_v4_campaign(conn, "camp-ambiguous").id
    _make_candidate(conn, campaign_id, state="CANDIDATE_POSITIVE_INCONCLUSIVE",
                    candidate_id="ambiguous-summary")
    assert CandidateRepository(conn).get("ambiguous-summary").state == (
        "CANDIDATE_POSITIVE_INCONCLUSIVE"
    )
    conn.commit()
    conn.close()
    summary = project(path, "ambiguous-summary", {
        "status": "success",
        "outcome": {"mission_state": mission_state, "job_state": job_state},
    })
    assert summary.outcome != "POSITIVE_INCONCLUSIVE"
    assert "Positivo no concluyente" not in summary.reason
    assert "observarse en demo" not in summary.next_action
    # The persisted stage fact is still shown, never hidden.
    assert any(stage.name == "out-of-sample" and stage.status == "positive-inconclusive"
               for stage in summary.stages)


def test_positive_inconclusive_exit_three_is_not_a_failed_job(tmp_path, monkeypatch):
    from tests.test_oos_outcome_explanation import _envelope

    path = tmp_path / "job.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE operator_jobs (id TEXT, candidate_public_id TEXT, "
                 "kind TEXT, state TEXT, exit_code INTEGER)")
    conn.execute("INSERT INTO operator_jobs VALUES ('job', 'candidate', 'drive', 'failed', 3)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1,
                                             state="CANDIDATE_POSITIVE_INCONCLUSIVE")))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(
            to_state="CANDIDATE_REJECTED", reason="oos:failed")]))
    monkeypatch.setattr(summary_module, "OOSResultRepository", lambda conn: SimpleNamespace(
        get=lambda campaign: SimpleNamespace(candidate_id=1, backtest_id=None,
                                               metrics_json=_envelope("POSITIVE_INCONCLUSIVE"))))
    result = project(path, "candidate", {"status": "success", "outcome": {
        "job_state": "failed", "job_id": "job"}})
    text = render(result)
    assert "| job | finished | exit 3: positive-inconclusive, not a technical failure |" in text
    assert "| job | failed |" not in text
    assert text.count("| out-of-sample |") == 1
    assert "| oos | rejected |" not in text


def test_unrelated_success_is_not_an_approval(tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    result = project(path, "candidate", {"status": "success", "outcome": {"ok": True}})
    assert result.outcome == "unknown"
    assert "| pipeline | unknown |" in render(result)


def test_multi_term_rejection_reason_lists_every_failed_term():
    code = ("sensitivity:rejected:profitable_neighbor_fraction:value=0.6875:threshold=0.8;"
            "p25_neighbor_net_profit:value=-60.535:threshold=0")

    assert summary_module._reason(code) == (
        "profitable_neighbor_fraction: observed 0.6875; required 0.8 and "
        f"p25_neighbor_net_profit: observed -60.535; required 0 ({code})"
    )


def test_monte_carlo_policy_reason_names_the_failed_checks():
    assert summary_module._reason("montecarlo:policy-v1:rejected:profit_p10,drawdown") == (
        "Monte Carlo risk policy v1 failed: profit_p10, drawdown "
        "(montecarlo:policy-v1:rejected:profit_p10,drawdown)"
    )


_MC_POLICY = {"version": 1, "max_drawdown_pct": 25.0, "drawdown_percentile": 95,
              "min_profit_p10_pct": 1.0, "ruin_enabled": True,
              "ruin_critical_loss_pct": 75.0, "ruin_max_frequency_pct": 5.0}
_MC_RESULT = {"starting_balance": 10000.0, "dd_p95": 2600.0, "profit_p10": 65.93192683464645,
              "risk_of_ruin": 0.07}


def _monte_carlo_closure(tmp_path, monkeypatch, reason, *, policy=_MC_POLICY, result=_MC_RESULT):
    import json

    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(
            to_state="CANDIDATE_REJECTED", reason=reason)]))
    monkeypatch.setattr(summary_module, "MonteCarloResultRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(passed=False, result_json=json.dumps(result))))
    monkeypatch.setattr(summary_module, "CampaignRobustnessConfigRepository",
                        lambda conn: SimpleNamespace(get=lambda campaign: SimpleNamespace(
                            monte_carlo_json=json.dumps({"risk_policy": policy}))))
    return render(project(path, "candidate", {"status": "success"}))


def test_monte_carlo_policy_closure_reports_measured_values_and_frozen_limits(
        tmp_path, monkeypatch):
    code = "montecarlo:policy-v1:rejected:drawdown,profit_p10,ruin"

    closure = _monte_carlo_closure(tmp_path, monkeypatch, code)

    assert (
        "Reason: Monte Carlo risk policy v1 failed: "
        "drawdown: dd_p95 observed 2600.00 (26.00% of starting capital 10000.00); "
        "limit <= 25.0% and "
        "profit_p10: observed 65.93 (0.66% of starting capital 10000.00); required >= 1.0% and "
        f"ruin: observed 7.00% of simulations; limit <= 5.0% ({code})"
    ) in closure


def test_monte_carlo_policy_closure_without_readable_evidence_keeps_the_check_names(
        tmp_path, monkeypatch):
    code = "montecarlo:policy-v1:rejected:profit_p10"

    closure = _monte_carlo_closure(tmp_path, monkeypatch, code, policy=None)

    assert f"Reason: Monte Carlo risk policy v1 failed: profit_p10 ({code})" in closure


_WF_CONFIG = {"n_folds": 3, "min_fold_days": 365, "min_trades_per_fold": 10,
              "min_profitable_fold_fraction": 0.6, "max_fold_profit_share": 0.65}


def _walk_forward_closure(tmp_path, monkeypatch, reason, *, folds, fraction, share,
                          config=_WF_CONFIG):
    import json

    path = tmp_path / "state.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(summary_module, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    monkeypatch.setattr(summary_module, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(
            to_state="CANDIDATE_REJECTED", reason=reason)]))
    monkeypatch.setattr(summary_module, "WalkForwardResultRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(
            passed=False, fold_metrics_json=json.dumps([{"net_profit": n} for n in folds]),
            profitable_fold_fraction=fraction, max_fold_profit_share=share)))
    monkeypatch.setattr(summary_module, "CampaignRobustnessConfigRepository",
                        lambda conn: SimpleNamespace(get=lambda campaign: SimpleNamespace(
                            walk_forward_json=None if config is None else json.dumps(config),
                            monte_carlo_json=None)))
    return render(project(path, "candidate", {"status": "success"}))


def test_walk_forward_closure_reports_the_failed_profit_share_and_its_frozen_limit(
        tmp_path, monkeypatch):
    closure = _walk_forward_closure(tmp_path, monkeypatch, "walkforward:rejected",
                                    folds=[2303.02, 813.76, 331.06], fraction=1.0,
                                    share=0.6679602301730938)

    assert ("Reason: walk-forward failed: max_fold_profit_share: observed 0.6680; "
            "limit <= 0.65 (walkforward:rejected)") in closure
    assert "detail unavailable" not in closure


def test_walk_forward_closure_lists_every_failed_condition(tmp_path, monkeypatch):
    closure = _walk_forward_closure(tmp_path, monkeypatch, "walkforward:rejected",
                                    folds=[-300.0, -20.0, 100.0], fraction=1 / 3, share=1.0)

    assert ("Reason: walk-forward failed: profitable_fold_fraction: observed 0.3333; "
            "required >= 0.6 and total_net_profit: observed -220.00; required > 0 and "
            "max_fold_profit_share: observed 1.0000; limit <= 0.65 "
            "(walkforward:rejected)") in closure


def test_walk_forward_closure_without_readable_config_keeps_the_fallback(tmp_path, monkeypatch):
    closure = _walk_forward_closure(tmp_path, monkeypatch, "walkforward:rejected",
                                    folds=[2303.02, 813.76, 331.06], fraction=1.0,
                                    share=0.67, config=None)

    assert "Reason: walkforward:rejected (detail unavailable)" in closure


def test_walk_forward_empty_fold_evidence_keeps_fallback(tmp_path, monkeypatch):
    closure = _walk_forward_closure(tmp_path, monkeypatch, "walkforward:rejected",
                                    folds=[], fraction=1.0, share=0.5)

    assert "Reason: walkforward:rejected (detail unavailable)" in closure


def test_walk_forward_zero_total_fails_but_equal_limits_do_not(tmp_path, monkeypatch):
    closure = _walk_forward_closure(tmp_path, monkeypatch, "walkforward:rejected",
                                    folds=[100.0, -100.0, 0.0], fraction=0.6, share=0.65)

    assert ("Reason: walk-forward failed: total_net_profit: observed 0.00; "
            "required > 0 (walkforward:rejected)") in closure
