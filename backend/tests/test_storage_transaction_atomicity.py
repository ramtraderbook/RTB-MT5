"""Mandatory failure-injection RED tests for WU-1 (`phase-4b-resilience-hardening`,
Phase 5, spec `storage-transactions`) — the shared `rtb.storage.db.transaction()`
primitive and every writer refactored to compose inside it.

Each test here monkeypatches or proxies a REAL mid-sequence failure into a
multi-statement write path and asserts the ENTIRE write rolls back — no
partial/orphaned row survives, and the underlying connection is left
usable (not stuck mid-transaction) afterward.

RED/GREEN discipline (STRICT TDD: false, but demonstrated per the task):
these tests were run against a deliberately no-op stand-in for
`transaction()` (a context manager that neither issues `BEGIN IMMEDIATE`
nor rolls back on exception — the exact shape of the PRE-WU-1 code, where
each repository method committed its own statement independently) and
FAILED (RED) — the same assertions this file makes now PASS (GREEN)
against the real `rtb.storage.db.transaction()` implementation. See this
change's `apply-progress` Engram artifact for the exact RED output
captured from that run.
"""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from rtb.campaign.errors import CampaignLimitExceededError
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.service import record_oos_result
from rtb.campaign.states import CandidateState
from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CandidateRepository, OOSResultRepository
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.repositories import (
    BaselineRepository,
    DealRepository,
    StrategyRepository,
)
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal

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


# ---------------------------------------------------------------------------
# 1. ingest_report: mid-deals failure rolls back the backtests row AND
#    every deal, and a subsequent clean ingest is not blocked by a phantom
#    run_hash (spec `report-ingestion`, "Ingestion is atomic").
# ---------------------------------------------------------------------------


class TestIngestReportMidDealsFailureRollsBackEverything:
    def _binding(self) -> StrategyBinding:
        return StrategyBinding(
            strategy_id="ea_atomic",
            version=1,
            magic_number=555001,
            symbol="EURUSD",
            timeframe="H1",
        )

    def _report(self) -> BacktestReport:
        metrics = BacktestMetrics(
            total_net_profit=20.0,
            gross_profit=142.5,
            gross_loss=-100.0,
            profit_factor=1.425,
            expected_payoff=4.25,
            total_trades=3,
            max_drawdown=-12.3,
            max_drawdown_percent=-1.23,
        )
        from datetime import datetime

        deals = tuple(
            _TesterDeal(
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
                profit=10.0,
                balance=10010.0,
                comment=f"deal-{seq}",
            )
            for seq in range(3)
        )
        return BacktestReport(metrics=metrics, deals=deals)

    @pytest.fixture
    def conn(self) -> sqlite3.Connection:
        connection = db.connect(":memory:")
        StrategyRepository(connection).register(
            strategy_id="ea_atomic",
            version=1,
            magic_number=555001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        return connection

    def test_failure_after_first_deal_rolls_back_backtest_and_all_deals(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report = self._report()
        binding = self._binding()

        def failing_create_many(
            self: DealRepository, backtest_id: int, deals: Any
        ) -> tuple[Any, ...]:
            rows = list(deals)
            first = rows[0]
            # Insert the FIRST deal for real (proving a partial write also
            # gets rolled back, not just the un-attempted remainder), then
            # fail before the rest -- a genuine "mid-deals" crash.
            self._conn.execute(
                "INSERT INTO deals "
                "(backtest_id, seq, time_utc, deal_ticket, symbol, type, direction, "
                "volume, price, order_ticket, commission, swap, profit, balance, "
                "comment) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    backtest_id,
                    first["seq"],
                    first["time_value"],
                    first["deal_ticket"],
                    first["symbol"],
                    first["type"],
                    first.get("direction"),
                    first["volume"],
                    first["price"],
                    first.get("order_ticket"),
                    first["commission"],
                    first["swap"],
                    first["profit"],
                    first.get("balance"),
                    first.get("comment"),
                ),
            )
            raise RuntimeError("simulated mid-deals failure")

        monkeypatch.setattr(DealRepository, "create_many", failing_create_many)

        with pytest.raises(RuntimeError, match="simulated mid-deals failure"):
            ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T00:00:00Z")

        assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 0
        assert conn.in_transaction is False

        monkeypatch.undo()

        # A subsequent CLEAN ingest for the identical content must succeed
        # -- never blocked by a phantom run_hash left behind by the rolled
        # back attempt (spec: idempotency only ever matches a COMPLETE
        # prior run).
        result = ingest_report(conn, report, binding, ingested_at_utc="2026-01-02T01:00:00Z")
        assert result.created is True
        assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 3


# ---------------------------------------------------------------------------
# 2. record_oos_result: failure after the oos_results INSERT, before the
#    candidate UPDATE, rolls back the insert -- no orphaned oos_results
#    row, campaign NOT locked (spec `oos-write-once-lock`, "recording ...
#    is now atomic").
# ---------------------------------------------------------------------------


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection`. After the
    first `execute()` call whose SQL text contains `fail_after_substring`
    (that statement is allowed to run for real first), raises
    `RuntimeError` -- simulating a process crash/exception immediately
    after that statement lands, before the caller's next statement runs.
    Every other call is forwarded unchanged (`sqlite3.Connection` is a C
    extension type and cannot be monkeypatched directly)."""

    def __init__(self, real_conn: sqlite3.Connection, *, fail_after_substring: str) -> None:
        self._real = real_conn
        self._fail_after_substring = fail_after_substring
        self._triggered = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        cursor = self._real.execute(sql, params)
        if not self._triggered and self._fail_after_substring in sql:
            self._triggered = True
            raise RuntimeError(f"simulated failure after: {self._fail_after_substring!r}")
        return cursor

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestRecordOOSResultMidSequenceFailureRollsBackCompletely:
    @pytest.fixture
    def conn(self) -> sqlite3.Connection:
        return db.connect(":memory:")

    def _make_campaign(self, conn: sqlite3.Connection, *, campaign_id: str = "camp_atomic"):
        return CampaignRepository(conn).create(
            campaign_id=campaign_id,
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

    def _make_optimized_candidate(
        self, conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str = "cand_atomic"
    ):
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign_row_id,
            candidate_id=candidate_id,
            params_json='{"period": 14}',
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
        conn.execute(
            "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
            "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
            "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
            "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
            "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
            "'2020-01-01T00:00:00Z')",
            (candidate.id,),
        )
        conn.execute(
            "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
        )
        return CandidateRepository(conn).get(candidate_id)

    def test_failure_after_oos_insert_before_candidate_update_leaves_no_orphan(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = self._make_campaign(conn)
        candidate = self._make_optimized_candidate(conn, campaign.id)

        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO oos_results")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            record_oos_result(
                proxy,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        # No orphaned oos_results row -- the campaign is NOT locked.
        assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
        assert OOSResultRepository(conn).locked(campaign.id) is False
        assert conn.in_transaction is False

        # The candidate was never advanced past OPTIMIZED either -- the
        # UPDATE never ran (it comes after the INSERT that failed).
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.OPTIMIZED.value

        # The legitimate path still works afterward, preserving JD
        # semantics (INSERT-before-UPDATE order; the BEFORE UPDATE
        # state-binding trigger still sees the in-transaction passed=1
        # row) -- a real connection, no proxy.
        updated, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-02T00:00:00Z",
        )
        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos_result.passed is True
        assert OOSResultRepository(conn).locked(campaign.id) is True
        assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 1


# ---------------------------------------------------------------------------
# 3. BaselineRepository.approve(): failure on promote rolls back the
#    demote too -- the prior baseline is NOT left demoted with no
#    replacement (spec `baseline-comparison`, "approve = demote-then-
#    promote atomic").
# ---------------------------------------------------------------------------


class _FailOnSQLProxy:
    """Duck-typed proxy: the first `execute()` whose SQL text contains
    `fail_on_substring` raises `RuntimeError` WITHOUT running -- simulates
    that exact statement itself failing (e.g. a disk-full error), rather
    than a later step."""

    def __init__(self, real_conn: sqlite3.Connection, *, fail_on_substring: str) -> None:
        self._real = real_conn
        self._fail_on_substring = fail_on_substring
        self._triggered = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        if not self._triggered and self._fail_on_substring in sql:
            self._triggered = True
            raise RuntimeError(f"simulated failure on: {self._fail_on_substring!r}")
        return self._real.execute(sql, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestBaselineApprovePromoteFailureRollsBackDemote:
    @pytest.fixture
    def conn(self) -> sqlite3.Connection:
        connection = db.connect(":memory:")
        StrategyRepository(connection).register(
            strategy_id="ea_baseline_atomic",
            version=1,
            magic_number=555002,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        return connection

    def _make_backtest(self, conn: sqlite3.Connection, *, run_hash_value: str) -> int:
        from rtb.storage.repositories import BacktestRepository

        backtest = BacktestRepository(conn).create(
            run_hash=run_hash_value,
            strategy_id="ea_baseline_atomic",
            strategy_version=1,
            magic_number=555002,
            symbol="EURUSD",
            timeframe="H1",
            ingested_at_utc="2026-01-01T00:00:00Z",
            total_net_profit=20.0,
            gross_profit=142.5,
            gross_loss=-100.0,
            total_trades=1,
        )
        return backtest.id

    def test_promote_failure_leaves_prior_baseline_active_not_demoted(
        self, conn: sqlite3.Connection
    ) -> None:
        first_backtest_id = self._make_backtest(conn, run_hash_value="run-1")
        repo = BaselineRepository(conn)
        original = repo.create(
            strategy_id="ea_baseline_atomic",
            backtest_id=first_backtest_id,
            analytics_json='{"score": 1}',
            created_at_utc="2026-01-01T00:00:00Z",
            approved=True,
        )
        assert original.approved is True

        second_backtest_id = self._make_backtest(conn, run_hash_value="run-2")
        proxy_repo = BaselineRepository(
            _FailOnSQLProxy(conn, fail_on_substring="INSERT INTO baselines")
        )

        with pytest.raises(RuntimeError, match="simulated failure on"):
            proxy_repo.approve(
                strategy_id="ea_baseline_atomic",
                backtest_id=second_backtest_id,
                analytics_json='{"score": 2}',
                created_at_utc="2026-01-02T00:00:00Z",
            )

        assert conn.in_transaction is False

        # The ORIGINAL baseline is still the active one -- the demote
        # UPDATE that ran before the failed promote INSERT was rolled
        # back along with it. Exactly one baseline row total, still
        # approved.
        active = repo.get_active("ea_baseline_atomic")
        assert active is not None
        assert active.id == original.id
        assert active.backtest_id == first_backtest_id
        assert active.approved is True

        total_baselines = conn.execute("SELECT COUNT(*) FROM baselines").fetchone()[0]
        assert total_baselines == 1

        # A subsequent, real approve() still works normally afterward.
        promoted = repo.approve(
            strategy_id="ea_baseline_atomic",
            backtest_id=second_backtest_id,
            analytics_json='{"score": 2}',
            created_at_utc="2026-01-03T00:00:00Z",
        )
        assert promoted.approved is True
        reloaded_original = repo.get(original.id)
        assert reloaded_original.approved is False


# ---------------------------------------------------------------------------
# 4. enforce_campaign_limits: called inside an already-open transaction ->
#    raises RuntimeError, fail-loud, before touching anything.
# ---------------------------------------------------------------------------


class TestEnforceCampaignLimitsFailsLoudInsideOpenTransaction:
    @pytest.fixture
    def conn(self) -> sqlite3.Connection:
        return db.connect(":memory:")

    def _make_campaign(self, conn: sqlite3.Connection):
        return CampaignRepository(conn).create(
            campaign_id="camp_nested_guard",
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

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = self._make_campaign(conn)
        violating_usage = CampaignUsage(
            candidate_count=_LIMITS["max_candidates"] + 1,
            generation=1,
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                enforce_campaign_limits(
                    conn, campaign=campaign, usage=violating_usage, now_utc="2022-01-01T00:00:00Z"
                )

        # No mutation at all -- the guard fired before touching `conn`;
        # the campaign is untouched, still ACTIVE.
        reloaded = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded.state == "ACTIVE"

    def test_raises_runtime_error_even_when_limits_are_not_violated(
        self, conn: sqlite3.Connection
    ) -> None:
        # The guard is unconditional -- it fires before the limits check
        # even runs, regardless of whether usage would violate anything.
        campaign = self._make_campaign(conn)

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                enforce_campaign_limits(
                    conn, campaign=campaign, usage=_SAFE_USAGE, now_utc="2022-01-01T00:00:00Z"
                )

    def test_standalone_call_outside_any_transaction_still_raises_the_domain_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """Sanity check: the guard only fires when nested -- a normal,
        standalone call (the only way every current caller invokes it)
        still raises the ordinary `CampaignLimitExceededError`, not
        `RuntimeError`, and still commits its rejection."""
        campaign = self._make_campaign(conn)
        violating_usage = CampaignUsage(
            candidate_count=_LIMITS["max_candidates"] + 1,
            generation=1,
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )

        with pytest.raises(CampaignLimitExceededError):
            enforce_campaign_limits(
                conn, campaign=campaign, usage=violating_usage, now_utc="2022-01-01T00:00:00Z"
            )

        reloaded = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded.state == "CAMPAIGN_REJECTED"


# ---------------------------------------------------------------------------
# 5. Migration atomicity: a partial migration failure rolls back --
#    user_version unchanged, no partial schema, connection stays usable.
# ---------------------------------------------------------------------------


class TestMigrationAtomicity:
    def test_partial_migration_failure_rolls_back_ddl_and_version(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        db_path = tmp_path / "partial_migration.sqlite3"
        conn = sqlite3.connect(str(db_path), isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 5000")

        broken_migration_sql = (
            "CREATE TABLE partial_migration_marker (id INTEGER PRIMARY KEY);\n"
            "THIS IS NOT VALID SQL AT ALL;\n"
        )
        monkeypatch.setattr(schema, "MIGRATIONS", ((1, broken_migration_sql),))

        with pytest.raises(sqlite3.OperationalError):
            schema.apply_migrations(conn)

        # user_version unchanged (still 0 -- never advanced).
        assert schema.current_version(conn) == 0

        # No partial schema -- the CREATE TABLE that DID run before the
        # syntax error rolled back along with everything else.
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'partial_migration_marker'"
        ).fetchall()
        assert tables == []

        # Connection is left usable (not stuck mid-transaction) -- a
        # retry after fixing the migration script would succeed.
        assert conn.in_transaction is False
        conn.execute("SELECT 1")
        conn.close()

    def test_db_connect_closes_connection_when_a_real_migration_partially_fails(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        """End-to-end: `db.connect()` on a fresh database, with a broken
        migration injected, still closes the connection on failure (spec
        `storage-transactions`, "Connection is closed on migration-failure
        path") -- composing WU-1's migration atomicity with WU-5's
        close-on-failure fix."""
        db_path = tmp_path / "connect_partial_migration.sqlite3"
        broken_migration_sql = (
            "CREATE TABLE another_marker (id INTEGER PRIMARY KEY);\nNOT VALID SQL;\n"
        )
        monkeypatch.setattr(schema, "MIGRATIONS", ((1, broken_migration_sql),))

        with pytest.raises(sqlite3.OperationalError):
            db.connect(db_path)

        # Reopening (with the broken migration still monkeypatched) must
        # behave identically -- no stale partial state survived on disk.
        with pytest.raises(sqlite3.OperationalError):
            db.connect(db_path)

        monkeypatch.undo()
        # With the REAL migrations restored, the same file opens clean
        # from scratch (nothing partial was ever persisted to it).
        conn = db.connect(db_path)
        assert schema.current_version(conn) == schema.latest_version()
        conn.close()
