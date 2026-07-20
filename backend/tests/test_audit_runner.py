"""Tests for `rtb.audit.runner` (change `phase-7-audit-tooling`, PR3).

Covers spec `audit-verdict` scenarios: full happy path produces a PASS
record; no active baseline / adapter failure block; run_audit() wires
the vertical fail-closed end-to-end; idempotent re-run.

Uses `FakeMT5` (see `conftest.py`) so every test here runs without a
real, running MT5 terminal.

Deviation from the literal task-list wording (documented, see
`rtb.audit.errors.ApprovedPackageNotFoundError`'s own docstring):
"approved package not found" raises BEFORE any persistence attempt --
`audit_results.approved_package_id` is `NOT NULL REFERENCES
approved_packages`, so there is no valid FK target to write a row
against in that one case. Every other BLOCKED path writes exactly one
persisted row, per spec.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from rtb.audit.config import AuditThresholdConfig, MetricTolerance
from rtb.audit.criterion import VERDICT_BLOCKED, VERDICT_PASS
from rtb.audit.errors import ApprovedPackageNotFoundError
from rtb.audit.runner import run_audit
from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.mt5client.connection import MT5Connection, TerminalConnectionConfig
from rtb.storage import db
from rtb.storage.audits import AuditResultRepository
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import (
    BacktestRepository,
    BaselineRepository,
    DealRepository,
    StrategyRepository,
)
from tests.conftest import FakeMT5

_LIMITS = {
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

_VALID_CODE_SHA256 = "c" * 64

_NET_PROFIT_ONLY_CONFIG = AuditThresholdConfig(
    tolerances=(MetricTolerance("net_profit", "below", 50.0),),
    min_trades=1,
)


def _iso(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _setup_approved_package(conn: sqlite3.Connection, *, suffix: str, with_baseline: bool = True):
    """Register a strategy, optionally approve one offline baseline
    backtest for it (one round-trip trade, net_profit=100), then stage
    and freeze a candidate all the way to an `approved_packages` row.
    Returns `(strategy, package)`."""
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strat_{suffix}",
        version=1,
        magic_number=hash(suffix) % 100_000 + 700_000,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )

    if with_baseline:
        backtest = BacktestRepository(conn).create(
            run_hash=f"run_{suffix}",
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            magic_number=strategy.magic_number,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=100.0,
            gross_profit=100.0,
            gross_loss=0.0,
            total_trades=1,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 101,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 201,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": None,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 102,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 202,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 100.0,
                    "balance": None,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy.strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
        )

    campaign = CampaignRepository(conn).create(
        campaign_id=f"camp_{suffix}",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id=f"cand_{suffix}",
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign.id, candidate.id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2020-01-02T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    candidate = CandidateRepository(conn).get(candidate.candidate_id)

    _, package = freeze_approved_package(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        code_sha256=_VALID_CODE_SHA256,
        usage=_SAFE_USAGE,
        now_utc="2020-01-05T00:00:00Z",
    )
    return strategy, candidate, package


def _sound_fake_mt5(*, sell_profit: float = 100.0, trade_mode: int = 0) -> FakeMT5:
    """A `FakeMT5` double whose deal history is a verified balance
    anchor followed by one closed round-trip trade, and whose account
    balance matches the reconstructed total exactly."""
    fake = FakeMT5()
    fake._account.trade_mode = trade_mode
    fake._account.balance = 1_000.0 + sell_profit
    fake._deals = [
        _raw_deal(fake, ticket=1, time=1_700_000_000.0, type=2, entry=0, profit=1_000.0),
        _raw_deal(
            fake, ticket=2, time=1_700_000_100.0, type=0, entry=0, profit=0.0, position_id=10
        ),
        _raw_deal(
            fake,
            ticket=3,
            time=1_700_000_200.0,
            type=1,
            entry=1,
            profit=sell_profit,
            position_id=10,
        ),
    ]
    return fake


def _raw_deal(fake: FakeMT5, **kwargs: object):
    from tests.conftest import _RawDeal

    defaults = {
        "order": 0,
        "symbol": "EURUSD",
        "volume": 0.1,
        "price": 1.1,
        "commission": 0.0,
        "swap": 0.0,
        "fee": 0.0,
        "position_id": 0,
    }
    defaults.update(kwargs)
    return _RawDeal(**defaults)


def _connected(fake_mt5: FakeMT5) -> MT5Connection:
    cfg = TerminalConnectionConfig(path="C:/fake/terminal64.exe", installed=True)
    conn = MT5Connection(api=fake_mt5, cfg=cfg)
    conn.connect()
    return conn


_WINDOW_START = _iso(1_700_000_050.0)
_WINDOW_END = _iso(1_700_000_300.0)


class TestHappyPath:
    """Spec scenario: Full happy path produces a PASS record."""

    def test_valid_window_sound_adaptation_passing_comparison_yields_pass(
        self, conn: sqlite3.Connection
    ) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="happy")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_PASS
        assert result.blocked_reason is None
        rows = AuditResultRepository(conn).list_for_package(package.id)
        assert len(rows) == 1
        assert rows[0].id == result.id


class TestBlockedPaths:
    """Spec scenarios: no active baseline blocks; adapter failure
    blocks -- one case per BLOCKED path, each writes exactly one row
    (except "approved package not found", which raises before any
    persistence attempt -- see module docstring)."""

    def test_approved_package_not_found_raises_before_persistence(
        self, conn: sqlite3.Connection
    ) -> None:
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        with pytest.raises(ApprovedPackageNotFoundError):
            run_audit(
                conn,
                mt5_conn,
                candidate_id=999_999,
                terminal_id="darwinex_demo",
                window_start_utc=_WINDOW_START,
                window_end_utc=_WINDOW_END,
                config=_NET_PROFIT_ONLY_CONFIG,
                now_utc="2020-06-01T00:00:00Z",
            )

    def test_no_active_baseline_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(
            conn, suffix="no_baseline", with_baseline=False
        )
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert result.blocked_reason is not None
        assert "no active baseline" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_adapter_failure_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="adapter_fail")
        fake_mt5 = FakeMT5()
        fake_mt5._account.trade_mode = 0
        fake_mt5._account.balance = 999.0
        # No balance-anchor deal at all -- adapter must refuse.
        fake_mt5._deals = [
            _raw_deal(
                fake_mt5,
                ticket=1,
                time=1_700_000_100.0,
                type=0,
                entry=0,
                profit=0.0,
                position_id=10,
            ),
        ]
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "live-deal adaptation failed" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_zero_window_deals_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="zero_window")
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            # a window that ends before the trade even opens
            window_start_utc=_iso(1_699_000_000.0),
            window_end_utc=_iso(1_699_000_100.0),
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "zero deals" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1

    def test_trade_count_below_min_trades_blocks(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="min_trades")
        fake_mt5 = _sound_fake_mt5()
        mt5_conn = _connected(fake_mt5)
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),), min_trades=5
        )

        result = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=config,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert result.verdict == VERDICT_BLOCKED
        assert "trade_count" in result.blocked_reason
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1


class TestIdempotentReRun:
    """Identical re-audit is a no-op: same row returned, no duplicate
    insert."""

    def test_identical_re_audit_returns_same_row(self, conn: sqlite3.Connection) -> None:
        _, candidate, package = _setup_approved_package(conn, suffix="idempotent")
        fake_mt5 = _sound_fake_mt5(sell_profit=100.0)
        mt5_conn = _connected(fake_mt5)

        first = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )
        second = run_audit(
            conn,
            mt5_conn,
            candidate_id=candidate.id,
            terminal_id="darwinex_demo",
            window_start_utc=_WINDOW_START,
            window_end_utc=_WINDOW_END,
            config=_NET_PROFIT_ONLY_CONFIG,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert first.id == second.id
        assert len(AuditResultRepository(conn).list_for_package(package.id)) == 1
