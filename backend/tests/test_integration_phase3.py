"""End-to-end integration test tying together PR1-PR4 of Phase 3 (task
6.1): `BacktestReport` -> ingest -> load -> analytics -> approve
baseline -> compare. Exercises the full public boundary each PR
established without any PR reaching around another — ingestion never
touches analytics, analytics never issues SQL, baseline comparison
consumes `DealAnalytics` + `rtb.storage.repositories` only.

Also closes design's open question (task 6.4): float reconciliation
between two independently-derived net-profit figures (the report's own
`total_net_profit` metric vs. `compute_deal_analytics()`'s per-deal
sum) is asserted with `abs <= 1e-6` tolerance — confirming the design's
proposed tolerance is sufficient for this pipeline's float arithmetic.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from rtb.analytics.baseline import compare_run_to_active_baseline
from rtb.analytics.deals import compute_deal_analytics
from rtb.storage import db
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.repositories import (
    BacktestRepository,
    BaselineRepository,
    DealRepository,
    StrategyRepository,
)
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal


def _report(*, total_net_profit: float) -> BacktestReport:
    metrics = BacktestMetrics(
        total_net_profit=total_net_profit,
        gross_profit=total_net_profit + 20.0,
        gross_loss=-20.0,
        profit_factor=(total_net_profit + 20.0) / 20.0,
        expected_payoff=total_net_profit,
        total_trades=1,
        max_drawdown=-5.0,
        max_drawdown_percent=-0.5,
    )
    deals = (
        _TesterDeal(
            time=datetime(2026, 1, 1, 10, 0, 0),
            deal=1,
            symbol="EURUSD",
            type="buy",
            direction="in",
            volume=0.1,
            price=1.1000,
            order=1,
            commission=0.0,
            swap=0.0,
            profit=0.0,
            balance=10000.0,
            comment="open",
        ),
        _TesterDeal(
            time=datetime(2026, 1, 1, 12, 0, 0),
            deal=2,
            symbol="EURUSD",
            type="sell",
            direction="out",
            volume=0.1,
            price=1.1000 + total_net_profit / 1000.0,
            order=2,
            commission=0.0,
            swap=0.0,
            profit=total_net_profit,
            balance=10000.0 + total_net_profit,
            comment="close",
        ),
    )
    return BacktestReport(metrics=metrics, deals=deals)


def test_full_pipeline_ingest_load_analytics_approve_compare() -> None:
    conn = db.connect(":memory:")
    StrategyRepository(conn).register(
        strategy_id="ea_pipeline",
        version=1,
        magic_number=500001,
        symbol="EURUSD",
        timeframe="H1",
        created_at_utc="2026-01-01T00:00:00Z",
    )
    binding = StrategyBinding(
        strategy_id="ea_pipeline",
        version=1,
        magic_number=500001,
        symbol="EURUSD",
        timeframe="H1",
    )

    # 1. Ingest the baseline run's report.
    baseline_report = _report(total_net_profit=50.0)
    baseline_ingest = ingest_report(
        conn, baseline_report, binding, ingested_at_utc="2026-01-02T00:00:00Z"
    )

    # 2. Load its deals back and compute deterministic analytics.
    baseline_deals = DealRepository(conn).list_for_backtest(baseline_ingest.backtest_id)
    baseline_analytics = compute_deal_analytics(baseline_deals)

    # Task 6.4: computed net_profit reconciles with the persisted
    # backtests summary metric within abs<=1e-6.
    stored_baseline_backtest = BacktestRepository(conn).get(baseline_ingest.backtest_id)
    assert baseline_analytics.net_profit == pytest.approx(
        stored_baseline_backtest.total_net_profit, abs=1e-6
    )

    # 3. Manually approve this run as the strategy's baseline.
    BaselineRepository(conn).approve(
        strategy_id="ea_pipeline",
        backtest_id=baseline_ingest.backtest_id,
        analytics_json=baseline_analytics.to_json(),
        created_at_utc="2026-01-02T01:00:00Z",
    )

    # 4. Ingest + analyze a second ("current") run.
    current_report = _report(total_net_profit=80.0)
    current_ingest = ingest_report(
        conn, current_report, binding, ingested_at_utc="2026-01-03T00:00:00Z"
    )
    current_deals = DealRepository(conn).list_for_backtest(current_ingest.backtest_id)
    current_analytics = compute_deal_analytics(current_deals)

    # 5. Compare the current run against the active baseline.
    comparison = compare_run_to_active_baseline(
        baseline_repo=BaselineRepository(conn),
        deal_repo=DealRepository(conn),
        strategy_id="ea_pipeline",
        strategy_version=1,
        current=current_analytics,
    )

    net_profit_deviation = comparison.get("net_profit")
    assert net_profit_deviation.baseline == pytest.approx(50.0)
    assert net_profit_deviation.current == pytest.approx(80.0)
    assert net_profit_deviation.delta_raw == pytest.approx(30.0)
    assert net_profit_deviation.delta_pct == pytest.approx(60.0)

    # No threshold/pass-fail classification leaked in anywhere in the
    # serialized comparison output (spec `baseline-comparison`,
    # requirement "Comparison Reports Raw and Percentage Deviation
    # Without Thresholds").
    serialized = comparison.to_json()
    assert "threshold" not in serialized
    assert "\"pass\"" not in serialized
    assert "\"fail\"" not in serialized

    # Re-ingesting the same baseline report again is still idempotent
    # even after a baseline has been approved on top of it.
    reingest = ingest_report(
        conn, baseline_report, binding, ingested_at_utc="2026-01-04T00:00:00Z"
    )
    assert reingest.created is False
    assert reingest.backtest_id == baseline_ingest.backtest_id
