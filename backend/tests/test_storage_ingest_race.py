"""RED tests for the ingest-atomicity fix in `rtb.storage.ingest`
(Judgment Day Phases 1-3 audit fix pass, Engram
`rtb-mt5/phase1-3-audit`, FIX 3 — confirmed by both judges).

`ingest_report()`'s idempotency check (`get_by_run_hash()` then
`create()`) was check-then-act, not atomic: a concurrent duplicate
insert for the SAME `run_hash` (in the window between the check and
the create) raised `sqlite3.IntegrityError` on the `backtests.run_hash
UNIQUE` constraint instead of the promised idempotent
`IngestResult(created=False, ...)`.

These tests simulate the race by monkeypatching
`BacktestRepository.get_by_run_hash` so its FIRST call (inside
`ingest_report()`) reports "not found" (as the real check would, right
before losing the race) while a competing writer inserts the same
`run_hash` row directly, immediately before `ingest_report()` reaches
its own `create()` call. They were written BEFORE the fix and are
expected to FAIL (RED) with an unhandled `sqlite3.IntegrityError`; once
`ingest_report()` catches that specific uniqueness violation and
re-reads the existing row, they PASS with `created=False`, no
exception, and no duplicate row.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from rtb.storage import db
from rtb.storage.ingest import (
    CandidateStageBinding,
    IngestResult,
    StrategyBinding,
    ingest_report,
    run_hash,
)
from rtb.storage.repositories import BacktestRepository, StrategyRepository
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


def _report() -> BacktestReport:
    metrics = BacktestMetrics(
        total_net_profit=20.0,
        gross_profit=142.5,
        gross_loss=-100.0,
        profit_factor=1.425,
        expected_payoff=4.25,
        total_trades=1,
        max_drawdown=-12.3,
        max_drawdown_percent=-1.23,
    )
    deal = _TesterDeal(
        time=datetime(2026, 1, 1, 10, 0, 0),
        deal=1001,
        symbol="EURUSD",
        type="buy",
        direction="in",
        volume=0.1,
        price=1.1001,
        order=5001,
        commission=-0.5,
        swap=0.0,
        profit=10.0,
        balance=10010.0,
        comment="deal-1",
    )
    return BacktestReport(metrics=metrics, deals=(deal,))


def _insert_racing_duplicate(
    conn: sqlite3.Connection, hash_value: str, binding: StrategyBinding
) -> None:
    """Simulate a concurrent writer that already inserted a `backtests`
    row for the SAME `run_hash`, in the window right after our own
    `get_by_run_hash()` check reported "not found" but before our own
    `create()` call runs."""
    BacktestRepository(conn).create(
        run_hash=hash_value,
        strategy_id=binding.strategy_id,
        strategy_version=binding.version,
        magic_number=binding.magic_number,
        symbol=binding.symbol,
        timeframe=binding.timeframe,
        ingested_at_utc="2026-01-02T00:00:00Z",
        total_net_profit=20.0,
        gross_profit=142.5,
        gross_loss=-100.0,
        profit_factor=1.425,
        expected_payoff=4.25,
        total_trades=1,
        max_drawdown=-12.3,
        max_drawdown_percent=-1.23,
    )


def _candidate_id(conn: sqlite3.Connection) -> int:
    conn.execute(
        "INSERT INTO campaigns "
        "(campaign_id, spec_json, state, limits_json, train_start_utc, "
        "train_end_utc, validation_start_utc, validation_end_utc, "
        "oos_start_utc, oos_end_utc, created_at_utc) VALUES "
        "('race', '{}', 'ACTIVE', ?, '2020-01-01', '2020-06-01', "
        "'2020-06-01', '2020-07-01', '2020-07-01', '2020-08-01', 'x')",
        ('{"max_candidates":1,"max_generations":1,"max_optimization_passes":1}',),
    )
    cursor = conn.execute(
        "INSERT INTO candidates "
        "(campaign_id, candidate_id, state, params_json, generation, "
        "parameter_count, complexity_score, created_at_utc) VALUES "
        "(1, 'race-candidate', 'IDEA', '{}', 1, 1, 1.0, 'x')"
    )
    conn.commit()
    return int(cursor.lastrowid)


class TestConcurrentDuplicateIngestIsIdempotentNotAnException:
    """MANDATORY RED test: a duplicate `run_hash` insert racing with
    `ingest_report()`'s own check-then-act must surface as
    `IngestResult(created=False, ...)` for the pre-existing row — never
    an unhandled `sqlite3.IntegrityError` — and must never create a
    second `backtests` row for the same run identity."""

    def test_race_between_check_and_create_returns_created_false(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report = _report()
        binding = _binding()
        hash_value = run_hash(report, binding)

        original_get_by_run_hash = BacktestRepository.get_by_run_hash
        state = {"calls": 0}

        def racy_get_by_run_hash(self: BacktestRepository, queried_hash: str):
            state["calls"] += 1
            if state["calls"] == 1:
                # First call: mimic the real pre-race check reporting
                # "not found", then let a concurrent writer win the
                # race by inserting the same run_hash row right here —
                # immediately before ingest_report()'s own create().
                _insert_racing_duplicate(self._conn, hash_value, binding)
                return None
            return original_get_by_run_hash(self, queried_hash)

        monkeypatch.setattr(BacktestRepository, "get_by_run_hash", racy_get_by_run_hash)

        result: IngestResult = ingest_report(
            conn, report, binding, ingested_at_utc="2026-01-02T01:00:00Z"
        )

        assert result.created is False
        assert result.run_hash == hash_value

        total_backtests = conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0]
        assert total_backtests == 1

    def test_calling_ingest_report_twice_for_same_content_never_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        """Simpler non-monkeypatched sanity check: two straight calls
        for identical content must both succeed without a raised
        `sqlite3.IntegrityError`, the second returning `created=False`."""
        report = _report()
        binding = _binding()

        first = ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")
        second = ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T01:00:00Z")

        assert first.created is True
        assert second.created is False
        assert first.backtest_id == second.backtest_id

    def test_race_recovery_persists_requested_candidate_stage(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report = _report()
        binding = _binding()
        candidate_id = _candidate_id(conn)
        stage = CandidateStageBinding(candidate_id, "optimization", "2026-01-02")
        hash_value = run_hash(report, binding, stage)
        original_get = BacktestRepository.get_by_run_hash
        calls = 0

        def racy_get(self: BacktestRepository, queried_hash: str):
            nonlocal calls
            calls += 1
            if calls == 1:
                _insert_racing_duplicate(self._conn, hash_value, binding)
                return None
            return original_get(self, queried_hash)

        monkeypatch.setattr(BacktestRepository, "get_by_run_hash", racy_get)
        result = ingest_report(
            conn,
            report,
            binding,
            ingested_at_utc="2026-01-02T01:00:00Z",
            candidate_stage=stage,
        )

        assert result.created is False
        assert conn.execute(
            "SELECT candidate_id, stage, backtest_id FROM candidate_backtests"
        ).fetchone() == (candidate_id, "optimization", result.backtest_id)
