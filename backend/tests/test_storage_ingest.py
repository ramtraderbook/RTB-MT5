"""Tests for `rtb.storage.ingest` (PR2, Phase 3).

Covers spec `report-ingestion` scenarios: idempotent re-ingest by
run_hash content identity, per-deal round-trip parity, distinct-content
new run identity, and explicit strategy_id+magic_number linkage (spec
`report-ingestion`, requirements "A BacktestReport Is Persisted Linked
to Strategy and Magic Number", "Ingestion Is Idempotent Per Run
Identity", "Per-Deal Granularity Is Fully Preserved").

Mandatory RED tests (tasks 3.1-3.3 + explicit magic-number binding):
written before `rtb.storage.ingest` existed and fail at collection time
(`ModuleNotFoundError`, same pattern as PR1's schema/repositories
tests). They pass once `ingest.py` (task 3.4) lands.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from rtb.clock import TimestampBasis
from rtb.storage import db
from rtb.storage.errors import CandidateBacktestConflictError, StrategyBindingMismatchError
from rtb.storage.ingest import (
    CandidateStageBinding,
    IngestResult,
    StrategyBinding,
    ingest_report,
)
from rtb.storage.repositories import BacktestRepository, DealRepository, StrategyRepository
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    StrategyRepository(connection).register(
        strategy_id="ea_alpha",
        version=1,
        magic_number=100001,
        symbol="EURUSD",
        timeframe="H1",
        created_at_utc="2026-01-01T00:00:00Z",
    )
    return connection


def _binding() -> StrategyBinding:
    return StrategyBinding(
        strategy_id="ea_alpha",
        version=1,
        magic_number=100001,
        symbol="EURUSD",
        timeframe="H1",
    )


def _deal(seq: int, *, profit: float = 10.0) -> _TesterDeal:
    return _TesterDeal(
        time=datetime(2026, 1, 1, 10, seq, 0),
        deal=1000 + seq,
        symbol="EURUSD",
        type="buy" if seq % 2 == 0 else "sell",
        direction="in" if seq % 2 == 0 else "out",
        volume=0.1,
        price=1.1000 + seq * 0.0001,
        order=5000 + seq,
        commission=-0.5,
        swap=0.0,
        profit=profit,
        balance=10000.0 + profit,
        comment=f"deal-{seq}",
    )


def _report(*, total_net_profit: float = 20.0, n_deals: int = 2) -> BacktestReport:
    metrics = BacktestMetrics(
        total_net_profit=total_net_profit,
        gross_profit=142.5,
        gross_loss=-100.0,
        profit_factor=1.425,
        expected_payoff=4.25,
        total_trades=n_deals,
        max_drawdown=-12.3,
        max_drawdown_percent=-1.23,
    )
    deals = tuple(_deal(seq) for seq in range(n_deals))
    return BacktestReport(metrics=metrics, deals=deals)


def _candidate_id(conn: sqlite3.Connection) -> int:
    limits_json = (
        '{"max_candidates":10,"max_generations":10,'
        '"max_optimization_passes":10,"max_campaign_runtime_seconds":1000,'
        '"max_parameter_count":10,"max_strategy_complexity_score":10.0}'
    )
    conn.execute(
        "INSERT INTO campaigns "
        "(campaign_id, spec_json, state, limits_json, train_start_utc, "
        "train_end_utc, validation_start_utc, validation_end_utc, "
        "oos_start_utc, oos_end_utc, created_at_utc) VALUES "
        "('ingest-context', '{}', 'ACTIVE', ?, '2020-01-01', '2020-06-01', "
        "'2020-06-01', '2020-07-01', '2020-07-01', '2020-08-01', 'x')",
        (limits_json,),
    )
    cursor = conn.execute(
        "INSERT INTO candidates "
        "(campaign_id, candidate_id, state, params_json, generation, "
        "parameter_count, complexity_score, created_at_utc) VALUES "
        "(1, 'ingest-context-candidate', 'IDEA', '{}', 1, 1, 1.0, 'x')"
    )
    conn.commit()
    return int(cursor.lastrowid)


def _sensitivity_binding(candidate_id: int, *, inputs_json: str) -> CandidateStageBinding:
    return CandidateStageBinding(
        candidate_id=candidate_id,
        stage="sensitivity:0",
        recorded_at_utc="2026-01-02T00:00:00Z",
        inputs_json=inputs_json,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-06-01",
    )


class TestCandidateStageContextBinding:
    """Context is part of run identity and the write-once stage fact."""

    def test_identical_context_reuses_the_backtest_and_stage(
        self, conn: sqlite3.Connection
    ) -> None:
        candidate_id = _candidate_id(conn)
        stage = _sensitivity_binding(candidate_id, inputs_json='{"period":14}')

        first = ingest_report(
            conn,
            _report(),
            _binding(),
            ingested_at_utc="2026-01-02T00:00:00Z",
            candidate_stage=stage,
        )
        second = ingest_report(
            conn,
            _report(),
            _binding(),
            ingested_at_utc="2026-01-02T01:00:00Z",
            candidate_stage=stage,
        )

        assert second.backtest_id == first.backtest_id
        assert second.created is False
        assert conn.execute("SELECT COUNT(*) FROM candidate_backtests").fetchone()[0] == 1

    def test_changed_context_conflicts_and_rolls_back_the_new_backtest(
        self, conn: sqlite3.Connection
    ) -> None:
        candidate_id = _candidate_id(conn)
        original = _sensitivity_binding(candidate_id, inputs_json='{"period":14}')
        first = ingest_report(
            conn,
            _report(),
            _binding(),
            ingested_at_utc="2026-01-02T00:00:00Z",
            candidate_stage=original,
        )

        with pytest.raises(CandidateBacktestConflictError, match="backtest/context"):
            ingest_report(
                conn,
                _report(),
                _binding(),
                ingested_at_utc="2026-01-02T01:00:00Z",
                candidate_stage=_sensitivity_binding(
                    candidate_id, inputs_json='{"period":15}'
                ),
            )

        assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 1
        assert conn.execute(
            "SELECT backtest_id, inputs_json FROM candidate_backtests"
        ).fetchone() == (first.backtest_id, '{"period":14}')


class TestIdempotentReingest:
    """Spec scenario: re-ingest identical report -> no new backtests row,
    deal count unchanged (task 3.1)."""

    def test_reingesting_identical_report_creates_one_backtests_row(
        self, conn: sqlite3.Connection
    ) -> None:
        report = _report()
        binding = _binding()

        first: IngestResult = ingest_report(
            conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z"
        )
        second: IngestResult = ingest_report(
            conn, report, binding, ingested_at_utc="2026-01-02T01:00:00Z"
        )

        assert first.created is True
        assert second.created is False
        assert first.backtest_id == second.backtest_id
        assert first.run_hash == second.run_hash

        total_backtests = conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0]
        assert total_backtests == 1

        deals = DealRepository(conn).list_for_backtest(first.backtest_id)
        assert len(deals) == len(report.deals)


class TestDistinctReportCreatesNewRun:
    """Spec scenario: distinct params/content under same strategy+magic ->
    new run identity, deals stored separately (task 3.3)."""

    def test_different_report_content_creates_second_backtests_row(
        self, conn: sqlite3.Connection
    ) -> None:
        binding = _binding()
        report_a = _report(total_net_profit=20.0)
        report_b = _report(total_net_profit=999.0)

        result_a = ingest_report(conn, report_a, binding, ingested_at_utc="2026-01-02T00:00:00Z")
        result_b = ingest_report(conn, report_b, binding, ingested_at_utc="2026-01-03T00:00:00Z")

        assert result_a.backtest_id != result_b.backtest_id
        assert result_a.run_hash != result_b.run_hash

        total_backtests = conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0]
        assert total_backtests == 2

        deals_a = DealRepository(conn).list_for_backtest(result_a.backtest_id)
        deals_b = DealRepository(conn).list_for_backtest(result_b.backtest_id)
        assert len(deals_a) == len(report_a.deals)
        assert len(deals_b) == len(report_b.deals)


class TestRoundTripPreservesFullReport:
    """Spec scenario: round-trip parity -- stored deals match parsed
    deals field-for-field, count N == N (task 3.2)."""

    def test_ingested_report_loads_back_intact(self, conn: sqlite3.Connection) -> None:
        report = _report(n_deals=3)
        binding = _binding()

        result = ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")

        backtest = BacktestRepository(conn).get(result.backtest_id)
        assert backtest.total_net_profit == report.metrics.total_net_profit
        assert backtest.gross_profit == report.metrics.gross_profit
        assert backtest.gross_loss == report.metrics.gross_loss
        assert backtest.profit_factor == report.metrics.profit_factor
        assert backtest.expected_payoff == report.metrics.expected_payoff
        assert backtest.total_trades == report.metrics.total_trades
        assert backtest.max_drawdown == report.metrics.max_drawdown
        assert backtest.max_drawdown_percent == report.metrics.max_drawdown_percent

        stored_deals = DealRepository(conn).list_for_backtest(result.backtest_id)
        assert len(stored_deals) == len(report.deals)

        for seq, (stored, original) in enumerate(zip(stored_deals, report.deals, strict=True)):
            assert stored.seq == seq
            assert stored.time_value == original.time.isoformat()
            assert not hasattr(stored, "time_utc")
            assert stored.timestamp_basis is TimestampBasis.BROKER_SERVER_NAIVE_UNKNOWN_OFFSET
            assert stored.deal_ticket == original.deal
            assert stored.symbol == original.symbol
            assert stored.type == original.type
            assert stored.direction == original.direction
            assert stored.volume == original.volume
            assert stored.price == original.price
            assert stored.order_ticket == original.order
            assert stored.commission == original.commission
            assert stored.swap == original.swap
            assert stored.profit == original.profit
            assert stored.balance == original.balance
            assert stored.comment == original.comment


class TestBindingValidatedAgainstRegisteredStrategy:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`,
    task FIX-3): a binding that contradicts the ALREADY-REGISTERED
    `strategies` row for `(strategy_id, version)` must be refused with
    a typed error, never silently stored via only the loose FK check."""

    def test_binding_with_mismatched_magic_number_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        report = _report()
        binding = StrategyBinding(
            strategy_id="ea_alpha",
            version=1,
            magic_number=999999,  # registered strategy's magic_number is 100001
            symbol="EURUSD",
            timeframe="H1",
        )

        with pytest.raises(StrategyBindingMismatchError):
            ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")

        assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 0

    def test_binding_with_mismatched_symbol_and_timeframe_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        report = _report()
        binding = StrategyBinding(
            strategy_id="ea_alpha",
            version=1,
            magic_number=100001,
            symbol="GBPUSD",  # registered strategy's symbol is EURUSD
            timeframe="M15",  # registered strategy's timeframe is H1
        )

        with pytest.raises(StrategyBindingMismatchError):
            ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")

        assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 0

    def test_matching_binding_happy_path_still_ingests(self, conn: sqlite3.Connection) -> None:
        report = _report()
        binding = _binding()

        result = ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")

        assert result.created is True
        assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 1

    def test_unregistered_binding_still_raises_plain_integrity_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """No pre-emption for a binding naming a strategy that was never
        registered at all -- that still falls through to the existing
        `backtests` foreign-key violation, unchanged."""
        report = _report()
        binding = StrategyBinding(
            strategy_id="ea_never_registered",
            version=1,
            magic_number=555555,
            symbol="USDJPY",
            timeframe="H4",
        )

        with pytest.raises(sqlite3.IntegrityError):
            ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")


class TestExplicitMagicNumberBinding:
    """Spec scenario: deals bound to caller-supplied strategy_id +
    magic_number linkage despite `TesterDeal` having no magic field."""

    def test_ingest_binds_strategy_id_and_magic_number_to_backtest(
        self, conn: sqlite3.Connection
    ) -> None:
        report = _report()
        binding = _binding()

        result = ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")

        backtest = BacktestRepository(conn).get(result.backtest_id)
        assert backtest.strategy_id == binding.strategy_id
        assert backtest.strategy_version == binding.version
        assert backtest.magic_number == binding.magic_number

        # Every persisted deal belongs exclusively to this bound backtest run.
        deals = DealRepository(conn).list_for_backtest(result.backtest_id)
        assert len(deals) == len(report.deals)
        assert all(deal.backtest_id == result.backtest_id for deal in deals)
