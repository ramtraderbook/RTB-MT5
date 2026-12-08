from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest

from rtb.orchestrator import producers, staged_optimization, staged_screening_metrics
from rtb.storage.final_results_screening import screening_projection
from rtb.tester.performance import summarize_backtest_report
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as Deal
from tests.test_staged_optimization_resume import _db

NOW = "2026-08-27T00:00:00Z"
EXTRA = {"profit_factor", "max_drawdown_percent", "expected_payoff", "max_stagnation_days"}


def _report(index):
    metrics = BacktestMetrics(100.0 - 20 * index, 200.0, -100.0, None if index == 1 else 2.0,
                              5.0, 0 if index == 2 else 20, 10.0, 4.0)
    deal = Deal(time=datetime(2025, 1, 3), deal=1, symbol="EURUSD", type="buy",
                      direction="in", volume=1.0, price=1.0, order=1, commission=0.0,
                      swap=0.0, profit=0.0, balance=990.0, comment="")
    return BacktestReport(metrics=metrics, deals=(deal,), opening_balance=1000.0,
                          opening_balance_at=datetime(2025, 1, 1))


def _run(monkeypatch, conn, *, legacy=False, stop=False):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    points = tuple(SimpleNamespace(index=i, params={"p": i}, offsets={"p": i}) for i in range(3))
    monkeypatch.setattr(producers, "generate_optimization_grid", lambda *_: points)
    monkeypatch.setattr(producers, "ExecutionProfileRepository", lambda _: SimpleNamespace(
        project_for_campaign=lambda _: SimpleNamespace(profile_id=1),
        runtime_projection=lambda _: SimpleNamespace(runtime_profile=object())))
    monkeypatch.setattr(producers, "GenerationAttemptRepository", lambda _: SimpleNamespace(
        selected=lambda _: None))
    monkeypatch.setattr(producers, "objective_from_config", lambda _: lambda p: (
        p.net_profit / p.max_drawdown if p.total_trades else None))
    original = staged_optimization._execute_point
    calls = []

    def wrapped(*args, **kwargs):
        if stop and kwargs["ordinal"] == 1:
            raise RuntimeError("stop before next dispatch")
        execute = kwargs["execute"]
        def adapt(stage, point, dispatch):
            outcome, receipt = execute(stage, point, dispatch)
            if legacy:
                outcome = {k: v for k, v in outcome.items() if k not in EXTRA}
            return outcome, receipt
        kwargs["execute"] = adapt
        return original(*args, **kwargs)

    monkeypatch.setattr(staged_optimization, "_execute_point", wrapped)

    class Boundary:
        def execute_exploratory(self, **kw):
            index = kw["parameters"]["p"]
            calls.append(index)
            receipt = SimpleNamespace(require_non_decisive=lambda: None,
                                      canonical_json=lambda: json.dumps({"point": index}))
            return SimpleNamespace(report=_report(index), receipt=receipt)

    config = SimpleNamespace(axes=[SimpleNamespace(name="p")], promotion_quantum="0.01",
        promotion_plateau_radius="1", promotion_plateau_epsilon="0",
        promotion_minimum_neighbours=0, promotion_shortlist_k=2, promotion_minimum_k=1,
        min_trades_per_point=1)
    produce = producers.build_optimization_producer(Boundary())
    args = dict(conn=conn, approved=None, campaign=SimpleNamespace(id=1,
        train_start_utc="2025-01-01", oos_start_utc="2025-02-01"),
        candidate=SimpleNamespace(id=1, candidate_id="cand-1"), artifacts=None,
        parameters={}, config=config, execution_fidelity=object(), now_fn=lambda: NOW)
    try:
        result = produce(**args)
    finally:
        monkeypatch.setattr(staged_optimization, "_execute_point", original)
    return result, calls


def _rows(conn):
    return [json.loads(row[0]) for row in conn.execute(
        "SELECT o.outcome_json FROM staged_attempt_outcomes o JOIN staged_attempt_dispatches d "
        "ON d.dispatch_id=o.dispatch_id ORDER BY d.point_ordinal")]


def test_screening_metrics_and_selection_are_additive(monkeypatch):
    baseline = _db()
    result_old, _ = _run(monkeypatch, baseline, legacy=True)
    actual = _db()
    result, _ = _run(monkeypatch, actual)
    old_rows, rows = _rows(baseline), _rows(actual)
    assert rows[0] == {
        "dispatch_id": "28527aa24c54228fb1aec1a664080a32ac3dfca7455573ea437ba439864eaca0",
        "max_drawdown": 10.0, "net_profit": 100.0, "objective": 10.0,
        "selectable": True, "total_trades": 20, "profit_factor": 2.0,
        "max_drawdown_percent": 4.0, "expected_payoff": 5.0, "max_stagnation_days": 2.0,
    }
    assert result == result_old
    assert actual.execute("SELECT shortlist_json FROM staged_promotions").fetchone() == (
        baseline.execute("SELECT shortlist_json FROM staged_promotions").fetchone())
    for index, (old, row) in enumerate(zip(old_rows, rows, strict=True)):
        assert {k: v for k, v in row.items() if k not in EXTRA} == old
        summary = summarize_backtest_report(_report(index))
        for name in EXTRA:
            assert row.get(name) == getattr(summary, name)
    assert rows[1].get("profit_factor") is None
    assert rows[2]["selectable"] is False
    assert rows[2]["expected_payoff"] == 5.0


def test_resume_preserves_old_screening_rows(monkeypatch):
    conn = _db()
    with pytest.raises(RuntimeError, match="stop before next dispatch"):
        _run(monkeypatch, conn, legacy=True, stop=True)
    before = _rows(conn)[0]
    result, calls = _run(monkeypatch, conn)
    assert result is not None
    assert calls == [1, 2]
    rows = _rows(conn)
    assert rows[0] == before
    assert not EXTRA.intersection(rows[0])
    assert rows[1].get("expected_payoff") == 5.0


def test_resumed_screening_projects_retained_metrics(monkeypatch):
    conn = _db()
    with pytest.raises(RuntimeError, match="stop before next dispatch"):
        _run(monkeypatch, conn, legacy=True, stop=True)
    original_report = _report

    def complete_report(index):
        report = original_report(index)
        return replace(report, metrics=replace(report.metrics, profit_factor=2.0))

    monkeypatch.setattr(__import__(__name__, fromlist=["_report"]), "_report", complete_report)
    _run(monkeypatch, conn)
    points = {p["ordinal"]: p for p in screening_projection(conn, 1)["points"]}
    assert points[0]["metrics"] == {}
    for ordinal, selectable in [(1, True), (2, False)]:
        assert points[ordinal]["status"] == "PASS"
        assert points[ordinal]["selectable"] is selectable
        assert points[ordinal]["metrics"] == {
            "profit_factor": 2.0, "max_drawdown_percent": 4.0,
            "expected_payoff": 5.0, "max_stagnation_days": 2.0,
        }


def test_screening_report_metrics_omits_nonfinite_and_preserves_zero():
    report = _report(0)
    report = replace(report, metrics=replace(report.metrics, profit_factor=float("nan"),
                     max_drawdown_percent=float("inf"), expected_payoff=0.0))
    assert staged_screening_metrics.screening_report_metrics(report) == {"expected_payoff": 0.0}


def test_screening_report_metrics_falls_back_on_inconsistent_deals():
    report = _report(0)
    report = replace(report, deals=(replace(report.deals[0], direction="out"),))
    assert staged_screening_metrics.screening_report_metrics(report) == {
        "profit_factor": 2.0, "max_drawdown_percent": 4.0, "expected_payoff": 5.0,
    }


def test_screening_report_metrics_propagates_unexpected_type_error(monkeypatch):
    def fail(_):
        raise TypeError("unexpected bug")

    monkeypatch.setattr(staged_screening_metrics, "summarize_backtest_report", fail)
    with pytest.raises(TypeError, match="unexpected bug"):
        staged_screening_metrics.screening_report_metrics(_report(0))
