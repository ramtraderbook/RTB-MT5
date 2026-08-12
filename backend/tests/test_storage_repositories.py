"""Tests for `rtb.storage.repositories` (PR1, Phase 2).

Covers spec `strategy-persistence` and `baseline-comparison` scenarios:
strategy registration + read-back, duplicate `(strategy_id, version)`
rejection, duplicate `magic_number` rejection, new-version-as-new-row
lineage sharing the SAME `strategy_id` with a NEW `magic_number`, the
single active-baseline-per-strategy partial unique index, and a full
strategy+backtest+deals persist/load round trip preserving per-deal
granularity (report-ingestion "Per-Deal Granularity Is Fully
Preserved").

**CORRECTED identity model** (see Engram `rtb-mt5/strategy-identity-model`
#2860): `strategy_id` is the STABLE lineage key shared across versions;
`(strategy_id, version)` is UNIQUE; `magic_number` is UNIQUE PER
VERSION, globally unique, never a shared lineage key. This file was
updated in the same PR1 slice, before PR2 (ingestion) is built on top
of it.

Mandatory RED tests (tasks 2.1-2.4 + round-trip): written before
`rtb.storage.repositories` existed and failed at collection time
(`ModuleNotFoundError`). They now pass against `repositories.py`
(task 2.5).
"""

from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import db
from rtb.storage.errors import (
    BaselineLineageMismatchError,
    DuplicateMagicNumberError,
    DuplicateStrategyVersionError,
)
from rtb.storage.repositories import (
    BacktestRepository,
    BaselineRepository,
    DealRepository,
    StrategyRepository,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


class TestRegisterStrategy:
    """Spec scenario: register new strategy -> row created, readable back."""

    def test_register_then_read_back_by_strategy_id_and_version(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyRepository(conn)

        created = repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        fetched = repo.get("EURUSD_H1_0021", 1)

        assert fetched.strategy_id == "EURUSD_H1_0021"
        assert fetched.version == 1
        assert fetched.magic_number == 100001
        assert fetched.symbol == "EURUSD"
        assert fetched.timeframe == "H1"
        assert fetched.id == created.id


class TestDuplicateStrategyVersionRejected:
    """Spec scenario: duplicate (strategy_id, version) rejected with
    explicit error."""

    def test_duplicate_strategy_id_and_version_raises(self, conn: sqlite3.Connection) -> None:
        repo = StrategyRepository(conn)
        repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        with pytest.raises(DuplicateStrategyVersionError):
            repo.register(
                strategy_id="EURUSD_H1_0021",
                version=1,
                magic_number=999999,
                symbol="GBPUSD",
                timeframe="M15",
                created_at_utc="2026-01-02T00:00:00Z",
            )


class TestDuplicateMagicNumberRejected:
    """Spec scenario: duplicate magic_number rejected with explicit
    error, even under a different strategy_id/version."""

    def test_duplicate_magic_number_across_different_strategy_id_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyRepository(conn)
        repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        with pytest.raises(DuplicateMagicNumberError):
            repo.register(
                strategy_id="GBPUSD_M15_0099",
                version=1,
                magic_number=100001,
                symbol="GBPUSD",
                timeframe="M15",
                created_at_utc="2026-01-02T00:00:00Z",
            )

    def test_duplicate_magic_number_across_versions_of_same_lineage_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyRepository(conn)
        repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        with pytest.raises(DuplicateMagicNumberError):
            repo.register(
                strategy_id="EURUSD_H1_0021",
                version=2,
                magic_number=100001,
                symbol="EURUSD",
                timeframe="H1",
                created_at_utc="2026-02-01T00:00:00Z",
            )


class TestNewVersionSharesStrategyIdLineage:
    """Spec scenario: new version registered -> new row created, v1 row
    unchanged, both share strategy_id (lineage key) but have distinct
    magic_numbers; lineage queryable by strategy_id."""

    def test_new_version_is_new_row_sharing_strategy_id_with_new_magic_number(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyRepository(conn)
        v1 = repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        v2 = repo.register(
            strategy_id="EURUSD_H1_0021",
            version=2,
            magic_number=100002,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-02-01T00:00:00Z",
        )

        v1_reloaded = repo.get("EURUSD_H1_0021", 1)
        assert v1_reloaded == v1
        assert v2.strategy_id == v1.strategy_id == "EURUSD_H1_0021"
        assert v2.version == 2
        assert v2.magic_number != v1.magic_number
        assert v2.id != v1.id

    def test_registering_new_version_with_new_magic_number_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """Spec scenario: registering a new version succeeds â€” same
        strategy_id, new version, new magic_number is NOT a duplicate."""
        repo = StrategyRepository(conn)
        repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        v2 = repo.register(
            strategy_id="EURUSD_H1_0021",
            version=2,
            magic_number=100002,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-03-01T00:00:00Z",
        )

        assert v2.strategy_id == "EURUSD_H1_0021"
        assert v2.version == 2
        assert v2.magic_number == 100002

    def test_lineage_query_by_strategy_id_returns_all_versions(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyRepository(conn)
        repo.register(
            strategy_id="EURUSD_H1_0021",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        repo.register(
            strategy_id="EURUSD_H1_0021",
            version=2,
            magic_number=100002,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-02-01T00:00:00Z",
        )
        # Unrelated lineage â€” must not be returned.
        repo.register(
            strategy_id="GBPUSD_M15_0099",
            version=1,
            magic_number=200001,
            symbol="GBPUSD",
            timeframe="M15",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        lineage = repo.lineage("EURUSD_H1_0021")

        assert [s.strategy_id for s in lineage] == ["EURUSD_H1_0021", "EURUSD_H1_0021"]
        assert [s.version for s in lineage] == [1, 2]
        assert [s.magic_number for s in lineage] == [100001, 100002]


class TestOneActiveBaselinePerStrategy:
    """Spec scenario (baseline-comparison): a second approved baseline
    for the same strategy_id violates the partial unique index."""

    def _seed_strategy_and_two_backtests(
        self, conn: sqlite3.Connection
    ) -> tuple[str, int, int]:
        strategies = StrategyRepository(conn)
        backtests = BacktestRepository(conn)
        strategies.register(
            strategy_id="ea_alpha_v1",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        run_a = backtests.create(
            run_hash="hash-run-a",
            strategy_id="ea_alpha_v1",
            strategy_version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            ingested_at_utc="2026-01-02T00:00:00Z",
            total_net_profit=100.0,
            gross_profit=200.0,
            gross_loss=-100.0,
            total_trades=10,
        )
        run_b = backtests.create(
            run_hash="hash-run-b",
            strategy_id="ea_alpha_v1",
            strategy_version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            ingested_at_utc="2026-01-03T00:00:00Z",
            total_net_profit=150.0,
            gross_profit=250.0,
            gross_loss=-100.0,
            total_trades=12,
        )
        return "ea_alpha_v1", run_a.id, run_b.id

    def test_second_approved_baseline_for_same_strategy_violates_unique_index(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy_id, run_a_id, run_b_id = self._seed_strategy_and_two_backtests(conn)
        baselines = BaselineRepository(conn)
        baselines.create(
            strategy_id=strategy_id,
            backtest_id=run_a_id,
            analytics_json="{}",
            approved=1,
            created_at_utc="2026-01-02T01:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            baselines.create(
                strategy_id=strategy_id,
                backtest_id=run_b_id,
                analytics_json="{}",
                approved=1,
                created_at_utc="2026-01-03T01:00:00Z",
            )

    def test_second_unapproved_baseline_for_same_strategy_is_allowed(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy_id, run_a_id, run_b_id = self._seed_strategy_and_two_backtests(conn)
        baselines = BaselineRepository(conn)
        baselines.create(
            strategy_id=strategy_id,
            backtest_id=run_a_id,
            analytics_json="{}",
            approved=1,
            created_at_utc="2026-01-02T01:00:00Z",
        )

        second = baselines.create(
            strategy_id=strategy_id,
            backtest_id=run_b_id,
            analytics_json="{}",
            approved=0,
            created_at_utc="2026-01-03T01:00:00Z",
        )

        assert second.approved is False


class TestBaselineLineageMismatchRejected:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`):
    a baseline must not be allowed to point at another lineage's
    backtest -- neither the `backtests (id)` foreign key nor the
    partial unique index on `approved` catches that on their own."""

    def _seed_two_lineages(self, conn: sqlite3.Connection) -> tuple[str, int, str, int]:
        strategies = StrategyRepository(conn)
        backtests = BacktestRepository(conn)
        strategies.register(
            strategy_id="ea_alpha_v1",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        strategies.register(
            strategy_id="ea_beta_v1",
            version=1,
            magic_number=200001,
            symbol="GBPUSD",
            timeframe="M15",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        alpha_run = backtests.create(
            run_hash="hash-alpha",
            strategy_id="ea_alpha_v1",
            strategy_version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            ingested_at_utc="2026-01-02T00:00:00Z",
            total_net_profit=100.0,
            gross_profit=200.0,
            gross_loss=-100.0,
            total_trades=10,
        )
        beta_run = backtests.create(
            run_hash="hash-beta",
            strategy_id="ea_beta_v1",
            strategy_version=1,
            magic_number=200001,
            symbol="GBPUSD",
            timeframe="M15",
            ingested_at_utc="2026-01-02T00:00:00Z",
            total_net_profit=50.0,
            gross_profit=150.0,
            gross_loss=-100.0,
            total_trades=8,
        )
        return "ea_alpha_v1", alpha_run.id, "ea_beta_v1", beta_run.id

    def test_create_with_cross_lineage_backtest_raises(self, conn: sqlite3.Connection) -> None:
        alpha_id, _alpha_backtest_id, _beta_id, beta_backtest_id = self._seed_two_lineages(conn)
        baselines = BaselineRepository(conn)

        with pytest.raises(BaselineLineageMismatchError):
            baselines.create(
                strategy_id=alpha_id,
                backtest_id=beta_backtest_id,
                analytics_json="{}",
                created_at_utc="2026-01-03T00:00:00Z",
            )

        assert conn.execute("SELECT COUNT(*) FROM baselines").fetchone()[0] == 0

    def test_approve_with_cross_lineage_backtest_raises(self, conn: sqlite3.Connection) -> None:
        alpha_id, _alpha_backtest_id, _beta_id, beta_backtest_id = self._seed_two_lineages(conn)
        baselines = BaselineRepository(conn)

        with pytest.raises(BaselineLineageMismatchError):
            baselines.approve(
                strategy_id=alpha_id,
                backtest_id=beta_backtest_id,
                analytics_json="{}",
                created_at_utc="2026-01-03T00:00:00Z",
            )

        assert conn.execute("SELECT COUNT(*) FROM baselines").fetchone()[0] == 0

    def test_approve_cross_lineage_mismatch_does_not_demote_prior_active_baseline(
        self, conn: sqlite3.Connection
    ) -> None:
        """The lineage check runs BEFORE the demote UPDATE -- a rejected
        `approve()` must not silently demote the lineage's real active
        baseline."""
        alpha_id, alpha_backtest_id, _beta_id, beta_backtest_id = self._seed_two_lineages(conn)
        baselines = BaselineRepository(conn)
        approved = baselines.approve(
            strategy_id=alpha_id,
            backtest_id=alpha_backtest_id,
            analytics_json="{}",
            created_at_utc="2026-01-03T00:00:00Z",
        )

        with pytest.raises(BaselineLineageMismatchError):
            baselines.approve(
                strategy_id=alpha_id,
                backtest_id=beta_backtest_id,
                analytics_json="{}",
                created_at_utc="2026-01-04T00:00:00Z",
            )

        still_active = baselines.get_active(alpha_id)
        assert still_active is not None
        assert still_active.id == approved.id
        assert still_active.approved is True

    def test_get_active_for_version_never_returns_cross_lineage_baseline(
        self, conn: sqlite3.Connection
    ) -> None:
        """Defense in depth: even a cross-lineage row that bypasses the
        repository's own lineage check entirely (raw SQL, as if written
        before this fix existed) is never returned by
        `get_active_for_version()`'s version-scoped JOIN."""
        alpha_id, _alpha_backtest_id, _beta_id, beta_backtest_id = self._seed_two_lineages(conn)
        conn.execute(
            "INSERT INTO baselines (strategy_id, backtest_id, analytics_json, approved, "
            "created_at_utc) VALUES (?, ?, ?, 1, ?)",
            (alpha_id, beta_backtest_id, "{}", "2026-01-03T00:00:00Z"),
        )
        conn.commit()

        result = BaselineRepository(conn).get_active_for_version(alpha_id, 1)

        assert result is None


class TestApprovePostCommitRaceRemoved:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`):
    `approve()`/`create()` construct their returned `Baseline` directly
    from the values just written, INSIDE the transaction, rather than a
    post-commit `SELECT` that a concurrent writer could race against."""

    def test_approve_returns_baseline_matching_what_it_just_wrote(
        self, conn: sqlite3.Connection
    ) -> None:
        strategies = StrategyRepository(conn)
        backtests = BacktestRepository(conn)
        strategies.register(
            strategy_id="ea_gamma_v1",
            version=1,
            magic_number=300001,
            symbol="USDJPY",
            timeframe="H4",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        backtest = backtests.create(
            run_hash="hash-gamma",
            strategy_id="ea_gamma_v1",
            strategy_version=1,
            magic_number=300001,
            symbol="USDJPY",
            timeframe="H4",
            ingested_at_utc="2026-01-02T00:00:00Z",
            total_net_profit=42.0,
            gross_profit=142.0,
            gross_loss=-100.0,
            total_trades=5,
        )

        baseline = BaselineRepository(conn).approve(
            strategy_id="ea_gamma_v1",
            backtest_id=backtest.id,
            analytics_json='{"score": 1}',
            created_at_utc="2026-01-03T00:00:00Z",
        )

        assert baseline.approved is True
        assert baseline.strategy_id == "ea_gamma_v1"
        assert baseline.backtest_id == backtest.id
        assert baseline.analytics_json == '{"score": 1}'
        assert baseline.created_at_utc == "2026-01-03T00:00:00Z"
        # Matches what's actually persisted, not just the in-memory value.
        reloaded = BaselineRepository(conn).get(baseline.id)
        assert reloaded == baseline


class TestRoundTripPersistAndLoad:
    """Mandatory RED test: persist strategy + backtest + deals rows, load
    them back intact preserving per-deal granularity (report-ingestion,
    requirement "Per-Deal Granularity Is Fully Preserved")."""

    def test_strategy_backtest_deals_round_trip_preserves_all_fields(
        self, conn: sqlite3.Connection
    ) -> None:
        strategies = StrategyRepository(conn)
        backtests = BacktestRepository(conn)
        deals = DealRepository(conn)

        strategies.register(
            strategy_id="ea_alpha_v1",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        backtest = backtests.create(
            run_hash="hash-round-trip",
            strategy_id="ea_alpha_v1",
            strategy_version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            ingested_at_utc="2026-01-02T00:00:00Z",
            total_net_profit=42.5,
            gross_profit=142.5,
            gross_loss=-100.0,
            profit_factor=1.425,
            expected_payoff=4.25,
            total_trades=2,
            max_drawdown=-12.3,
            max_drawdown_percent=-1.23,
        )

        deal_rows = [
            {
                "seq": 0,
                "time_utc": "2026-01-01T10:00:00",
                "deal_ticket": 1001,
                "symbol": "EURUSD",
                "type": "buy",
                "direction": "in",
                "volume": 0.1,
                "price": 1.10500,
                "order_ticket": 5001,
                "commission": -0.5,
                "swap": 0.0,
                "profit": 0.0,
                "balance": 10000.0,
                "comment": "opened",
            },
            {
                "seq": 1,
                "time_utc": "2026-01-01T14:00:00",
                "deal_ticket": 1002,
                "symbol": "EURUSD",
                "type": "sell",
                "direction": "out",
                "volume": 0.1,
                "price": 1.10800,
                "order_ticket": 5002,
                "commission": -0.5,
                "swap": -0.2,
                "profit": 30.0,
                "balance": 10029.3,
                "comment": "closed",
            },
        ]
        created_deals = deals.create_many(backtest.id, deal_rows)

        assert len(created_deals) == 2

        loaded = deals.list_for_backtest(backtest.id)

        assert len(loaded) == len(deal_rows) == 2
        for expected, actual in zip(deal_rows, loaded, strict=True):
            assert actual.backtest_id == backtest.id
            assert actual.seq == expected["seq"]
            assert actual.time_value == expected["time_utc"]
            assert actual.deal_ticket == expected["deal_ticket"]
            assert actual.symbol == expected["symbol"]
            assert actual.type == expected["type"]
            assert actual.direction == expected["direction"]
            assert actual.volume == expected["volume"]
            assert actual.price == expected["price"]
            assert actual.order_ticket == expected["order_ticket"]
            assert actual.commission == expected["commission"]
            assert actual.swap == expected["swap"]
            assert actual.profit == expected["profit"]
            assert actual.balance == expected["balance"]
            assert actual.comment == expected["comment"]

        reloaded_backtest = backtests.get(backtest.id)
        assert reloaded_backtest.run_hash == "hash-round-trip"
        assert reloaded_backtest.total_net_profit == 42.5
        assert reloaded_backtest.total_trades == 2


class TestMaxMagicNumber:
    """`StrategyRepository.max_magic_number()` (design D3, change
    `system-a-driver-cli`): the launcher's own bounded allocation loop
    reads this to derive a candidate `magic_number` as `(max_magic_number()
    or 0) + 1`."""

    def test_empty_table_returns_none(self, conn: sqlite3.Connection) -> None:
        assert StrategyRepository(conn).max_magic_number() is None

    def test_returns_the_highest_registered_magic_number(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyRepository(conn)
        repo.register(
            strategy_id="ea_alpha_v1",
            version=1,
            magic_number=100001,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        repo.register(
            strategy_id="ea_beta_v1",
            version=1,
            magic_number=100050,
            symbol="GBPUSD",
            timeframe="M15",
            created_at_utc="2026-01-02T00:00:00Z",
        )
        repo.register(
            strategy_id="ea_alpha_v1",
            version=2,
            magic_number=100010,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-03T00:00:00Z",
        )

        assert repo.max_magic_number() == 100050
