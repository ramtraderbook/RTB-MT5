"""Tests for `rtb.analytics.baseline` + `BaselineRepository.approve()` /
`get_active_for_version()` (PR4, Phase 5).

Covers spec `baseline-comparison` scenarios: manual-approval-only
demote-then-promote (exactly one active baseline per `strategy_id`
lineage, enforced atomically), no auto-promotion, no auto-carry to a
new strategy version, raw + percentage deviation comparison with NO
threshold/pass-fail field, and an explicit error (never a silent
zero-deviation result) when no active baseline exists for the run's
version.

Mandatory RED tests (tasks 5.1-5.5): written before
`rtb.analytics.baseline` / `rtb.analytics.errors` existed, and before
`BaselineRepository.approve()` / `get_active_for_version()` existed on
the already-shipped (PR1) `BaselineRepository` class. Confirmed RED at
collection time (`ModuleNotFoundError: No module named
'rtb.analytics.baseline'`) before `repositories.py` (task 5.6) and
`analytics/baseline.py` (task 5.7) landed.
"""

from __future__ import annotations

import sqlite3

import pytest

from rtb.analytics.baseline import compare_run_to_active_baseline, compare_to_baseline
from rtb.analytics.deals import compute_deal_analytics
from rtb.analytics.errors import NoActiveBaselineError
from rtb.storage import db
from rtb.storage.repositories import (
    BacktestRepository,
    BaselineRepository,
    DealRepository,
    StrategyRepository,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _register_strategy(
    conn: sqlite3.Connection, *, strategy_id: str, version: int, magic_number: int
) -> None:
    StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=version,
        magic_number=magic_number,
        symbol="EURUSD",
        timeframe="H1",
        created_at_utc="2026-01-01T00:00:00Z",
    )


def _seed_backtest_with_deals(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    version: int,
    magic_number: int,
    run_hash: str,
    profit: float,
) -> int:
    """Create one backtest row (the strategy must already be
    registered) plus a clean pair of deals (one 'in', one 'out' with
    `profit`) so `compute_deal_analytics()` has real data to work
    with. Returns the new `backtest_id`."""
    backtests = BacktestRepository(conn)
    deals = DealRepository(conn)
    backtest = backtests.create(
        run_hash=run_hash,
        strategy_id=strategy_id,
        strategy_version=version,
        magic_number=magic_number,
        symbol="EURUSD",
        timeframe="H1",
        ingested_at_utc="2026-01-02T00:00:00Z",
        total_net_profit=profit,
        gross_profit=max(profit, 0.0),
        gross_loss=min(profit, 0.0),
        total_trades=1,
    )
    deals.create_many(
        backtest.id,
        [
            {
                "seq": 0,
                "time_utc": "2026-01-01T10:00:00",
                "deal_ticket": 1,
                "symbol": "EURUSD",
                "type": "buy",
                "direction": "in",
                "volume": 0.1,
                "price": 1.1000,
                "order_ticket": 1,
                "commission": 0.0,
                "swap": 0.0,
                "profit": 0.0,
                "balance": 10000.0,
                "comment": None,
            },
            {
                "seq": 1,
                "time_utc": "2026-01-01T12:00:00",
                "deal_ticket": 2,
                "symbol": "EURUSD",
                "type": "sell",
                "direction": "out",
                "volume": 0.1,
                "price": 1.1050,
                "order_ticket": 2,
                "commission": 0.0,
                "swap": 0.0,
                "profit": profit,
                "balance": 10000.0 + profit,
                "comment": None,
            },
        ],
    )
    return backtest.id


class TestApproveBaselineDemoteThenPromote:
    """Spec scenarios (task 5.1): approve with no prior baseline ->
    active; a second approval demotes the first, in one transaction --
    never two active rows for the same lineage at once."""

    def test_approve_with_no_prior_baseline_becomes_active(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        backtest_id = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-a",
            profit=50.0,
        )
        analytics_json = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(backtest_id)
        ).to_json()

        baseline = BaselineRepository(conn).approve(
            strategy_id="ea_alpha",
            backtest_id=backtest_id,
            analytics_json=analytics_json,
            created_at_utc="2026-01-02T01:00:00Z",
        )

        assert baseline.approved is True
        active = BaselineRepository(conn).get_active("ea_alpha")
        assert active is not None
        assert active.id == baseline.id

    def test_second_approval_demotes_first_never_two_active(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        run_a = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-a",
            profit=50.0,
        )
        run_b = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-b",
            profit=80.0,
        )
        repo = BaselineRepository(conn)
        first = repo.approve(
            strategy_id="ea_alpha",
            backtest_id=run_a,
            analytics_json="{}",
            created_at_utc="2026-01-02T01:00:00Z",
        )
        second = repo.approve(
            strategy_id="ea_alpha",
            backtest_id=run_b,
            analytics_json="{}",
            created_at_utc="2026-01-03T01:00:00Z",
        )

        active_rows = conn.execute(
            "SELECT id FROM baselines WHERE strategy_id = ? AND approved = 1", ("ea_alpha",)
        ).fetchall()
        assert len(active_rows) == 1
        assert active_rows[0][0] == second.id

        first_reloaded = repo.get(first.id)
        assert first_reloaded.approved is False
        active = repo.get_active("ea_alpha")
        assert active is not None
        assert active.id == second.id


class TestDirectDoubleActiveInsertStillRejected:
    """Mandated RED (PR4): the DB constraint itself rejects a direct
    double-active INSERT that bypasses `approve()`'s demote step --
    the partial unique index is the ultimate backstop, not just
    `approve()`'s own discipline."""

    def test_two_direct_approved_creates_violate_partial_unique_index(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        run_a = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-a",
            profit=50.0,
        )
        run_b = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-b",
            profit=80.0,
        )
        repo = BaselineRepository(conn)
        repo.create(
            strategy_id="ea_alpha",
            backtest_id=run_a,
            analytics_json="{}",
            approved=1,
            created_at_utc="2026-01-02T01:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            repo.create(
                strategy_id="ea_alpha",
                backtest_id=run_b,
                analytics_json="{}",
                approved=1,
                created_at_utc="2026-01-03T01:00:00Z",
            )


class TestNoAutoPromotion:
    """Spec scenario (task 5.2): the best-performing run stays
    baseline-less absent explicit approval -- computing analytics
    never itself inserts a baseline row."""

    def test_computing_analytics_never_creates_a_baseline_row(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        backtest_id = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-best",
            profit=999.0,
        )
        compute_deal_analytics(DealRepository(conn).list_for_backtest(backtest_id))

        assert BaselineRepository(conn).get_active("ea_alpha") is None
        total_baselines = conn.execute("SELECT COUNT(*) FROM baselines").fetchone()[0]
        assert total_baselines == 0


class TestBaselineDoesNotAutoCarryToNewVersion:
    """Spec scenario (task 5.3): a new strategy version sharing the
    same `strategy_id` lineage starts with NO active baseline until
    explicitly re-approved, even though v1's approval is still the
    lineage's one `approved = 1` row in the table."""

    def test_new_version_has_no_active_baseline_until_reapproved(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        run_v1 = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-v1",
            profit=50.0,
        )
        BaselineRepository(conn).approve(
            strategy_id="ea_alpha",
            backtest_id=run_v1,
            analytics_json="{}",
            created_at_utc="2026-01-02T01:00:00Z",
        )

        _register_strategy(conn, strategy_id="ea_alpha", version=2, magic_number=100002)

        repo = BaselineRepository(conn)
        assert repo.get_active_for_version("ea_alpha", 1) is not None
        assert repo.get_active_for_version("ea_alpha", 2) is None
        # The lineage-wide row is still technically approved=1 -- it
        # just doesn't apply to v2's comparisons until re-approved.
        assert repo.get_active("ea_alpha") is not None

    def test_reapproving_for_new_version_demotes_the_prior_version_baseline(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        run_v1 = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-v1",
            profit=50.0,
        )
        _register_strategy(conn, strategy_id="ea_alpha", version=2, magic_number=100002)
        run_v2 = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=2,
            magic_number=100002,
            run_hash="run-v2",
            profit=70.0,
        )
        repo = BaselineRepository(conn)
        repo.approve(
            strategy_id="ea_alpha",
            backtest_id=run_v1,
            analytics_json="{}",
            created_at_utc="2026-01-02T01:00:00Z",
        )
        repo.approve(
            strategy_id="ea_alpha",
            backtest_id=run_v2,
            analytics_json="{}",
            created_at_utc="2026-02-02T01:00:00Z",
        )

        assert repo.get_active_for_version("ea_alpha", 1) is None
        assert repo.get_active_for_version("ea_alpha", 2) is not None


class TestCompareToBaselineRawAndPercentDeviationNoThresholds:
    """Spec scenario (task 5.4): compare run to baseline -> per-metric
    raw diff + % deviation; NO pass/fail/threshold field anywhere;
    deterministic."""

    def test_comparison_has_raw_and_percent_deviation_no_threshold_field(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        baseline_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-baseline",
            profit=50.0,
        )
        current_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-current",
            profit=75.0,
        )
        baseline_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(baseline_backtest)
        )
        current_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(current_backtest)
        )

        comparison = compare_to_baseline(baseline=baseline_analytics, current=current_analytics)

        net_profit_deviation = comparison.get("net_profit")
        assert net_profit_deviation.baseline == 50.0
        assert net_profit_deviation.current == 75.0
        assert net_profit_deviation.delta_raw == pytest.approx(25.0)
        assert net_profit_deviation.delta_pct == pytest.approx(50.0)

        serialized = comparison.to_dict()
        assert set(serialized.keys()) == {"deviations"}
        for deviation_dict in serialized["deviations"]:
            assert set(deviation_dict.keys()) == {
                "name",
                "baseline",
                "current",
                "delta_raw",
                "delta_pct",
            }
            for forbidden in ("pass", "fail", "threshold", "passed", "status"):
                assert forbidden not in deviation_dict

    def test_comparison_is_deterministic_across_repeated_calls(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        baseline_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-baseline",
            profit=50.0,
        )
        current_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-current",
            profit=75.0,
        )
        baseline_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(baseline_backtest)
        )
        current_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(current_backtest)
        )

        first = compare_to_baseline(baseline=baseline_analytics, current=current_analytics)
        second = compare_to_baseline(baseline=baseline_analytics, current=current_analytics)

        assert first.to_json() == second.to_json()


class TestZeroBaselineGivesNonePercentDeviation:
    """`delta_pct` is explicitly `None` when the baseline value is
    zero -- division by zero avoided, never a silently substituted
    `0.0`."""

    def test_zero_baseline_net_profit_gives_none_delta_pct_not_a_crash(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        baseline_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-baseline-zero",
            profit=0.0,
        )
        current_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-current",
            profit=30.0,
        )
        baseline_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(baseline_backtest)
        )
        current_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(current_backtest)
        )

        comparison = compare_to_baseline(baseline=baseline_analytics, current=current_analytics)
        net_profit_deviation = comparison.get("net_profit")

        assert net_profit_deviation.baseline == 0.0
        assert net_profit_deviation.delta_raw == pytest.approx(30.0)
        assert net_profit_deviation.delta_pct is None


class TestCompareWithNoActiveBaselineRaisesExplicitError:
    """Spec scenario (task 5.5): comparison requested with no active
    baseline -> explicit error, never a silent zero-deviation
    comparison."""

    def test_raises_no_active_baseline_error_when_none_approved(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        current_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-current",
            profit=75.0,
        )
        current_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(current_backtest)
        )

        with pytest.raises(NoActiveBaselineError):
            compare_run_to_active_baseline(
                baseline_repo=BaselineRepository(conn),
                deal_repo=DealRepository(conn),
                strategy_id="ea_alpha",
                strategy_version=1,
                current=current_analytics,
            )

    def test_raises_when_active_baseline_exists_only_for_a_different_version(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        run_v1 = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-v1",
            profit=50.0,
        )
        BaselineRepository(conn).approve(
            strategy_id="ea_alpha",
            backtest_id=run_v1,
            analytics_json="{}",
            created_at_utc="2026-01-02T01:00:00Z",
        )
        _register_strategy(conn, strategy_id="ea_alpha", version=2, magic_number=100002)
        current_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=2,
            magic_number=100002,
            run_hash="run-v2-current",
            profit=75.0,
        )
        current_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(current_backtest)
        )

        with pytest.raises(NoActiveBaselineError):
            compare_run_to_active_baseline(
                baseline_repo=BaselineRepository(conn),
                deal_repo=DealRepository(conn),
                strategy_id="ea_alpha",
                strategy_version=2,
                current=current_analytics,
            )

    def test_compare_run_to_active_baseline_succeeds_once_approved(
        self, conn: sqlite3.Connection
    ) -> None:
        _register_strategy(conn, strategy_id="ea_alpha", version=1, magic_number=100001)
        run_v1 = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-v1",
            profit=50.0,
        )
        BaselineRepository(conn).approve(
            strategy_id="ea_alpha",
            backtest_id=run_v1,
            analytics_json="{}",
            created_at_utc="2026-01-02T01:00:00Z",
        )
        current_backtest = _seed_backtest_with_deals(
            conn,
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            run_hash="run-v1-current",
            profit=90.0,
        )
        current_analytics = compute_deal_analytics(
            DealRepository(conn).list_for_backtest(current_backtest)
        )

        comparison = compare_run_to_active_baseline(
            baseline_repo=BaselineRepository(conn),
            deal_repo=DealRepository(conn),
            strategy_id="ea_alpha",
            strategy_version=1,
            current=current_analytics,
        )

        assert comparison.get("net_profit").baseline == 50.0
        assert comparison.get("net_profit").current == 90.0
