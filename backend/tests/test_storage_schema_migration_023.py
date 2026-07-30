"""Migration 023 -- `deals` is append-only.

Change `storage-deals-append-only`. Every System-B audit RECOMPUTES its
baseline analytics from these rows -- `compare_run_to_active_baseline()`
runs `compute_deal_analytics()` over `DealRepository.list_for_backtest()`
on each run rather than trusting a persisted snapshot -- while `UPDATE
deals` and `DELETE FROM deals` were both accepted, including through a
connection this codebase opened. One altered deal silently moves the
reference every future verdict is measured against. Migration 023 adds
the three append-only triggers.

`audit_results.deals_sha256` is NOT that mechanism: it hashes the live
MT5 audit window and never reads this table. An earlier draft of the
migration said otherwise; the distinction matters because believing the
hash covers `deals` would make tampering here look detectable when it
is not.

The differential is what makes these tests worth having: every forgery
below runs TWICE, once against a database stopped at version 22 (where
it must SUCCEED) and once at 23 (where it must be refused). A test that
only asserted the refusal could not tell a working trigger apart from a
forgery SQLite would have rejected anyway -- and `deals` carries a
UNIQUE `(backtest_id, seq)` that rejects some of these on its own.

`_raw_connect` is used deliberately instead of `db.connect()`: it leaves
`recursive_triggers` at SQLite's DEFAULT (OFF), which is the
configuration of every connection this codebase did not open.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.schema import SchemaDowngradeError

# Carried forward VERBATIM. These are copies, not an import from
# `test_storage_schema_migration_022.py`: an edit that rewrote that file
# must not be able to silently retire the pins it holds.
_PRIOR_GOLDENS: dict[int, str] = {
    1: "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c",
    2: "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa",
    3: "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932",
    4: "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89",
    5: "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0",
    6: "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2",
    7: "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f",
    8: "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8",
    9: "2c2b0788774dfc001a77efb0f1826dc8eced141534a5cea91f40a7f394ec5c0c",
    10: "ab15fad7df28653d1af5c633eb83e1aac29d82e75b957c59d07a1cdd123200ea",
    11: "a3037b50cc86dd02984c18b826ffabaeb8115e3e5a7cc7ee71f2e9e275c57746",
    12: "427d7b6d0ffad82ffbaab92d4249c7dcd8b4a79f0305daa9a2725f806384846f",
    13: "126dda6c32d67e2d56069cf39d2460e5585a9e8074731f6be03ffa1fee7d07b9",
    14: "920188dec2b0652d803ab9ff499f9c91f450f6407b8ec9ad84b6799bf063ca8e",
    15: "cf24cb3f26f6cca7a95ee6e551563c55282e7044cb32f9dd73930fa388ef7547",
    16: "e8e5205264b82d10a499f046cec922708464ff99080de6795be6439031f521c3",
    17: "6086b3ce6eee48dd8411f2dd6247614a62bc20fa7692e97ed94271821595bda2",
    18: "b29eaef312a8254e4b6c8111424d9f920398e3a3631208dd65a2bc71813b42ef",
    19: "741096a83fc76000a011b8f1ed2904b5c9cf8282ee5c4c796a8fc8ee3e132698",
    20: "586688968c620bed6116b410013534857b3855269d42d55320ec3e624c4258d3",
    21: "f598e18e122b0288e703d4e742a3af1ae0647f34ea1f9ddd7943eff8501f4350",
    22: "69d7034dedf6d7d94d8ffd9c80516f7440201396fea9bd2257ce6f9533ecf505",
}

_MIGRATION_023_GOLDEN_SHA256 = (
    "f9bd97a0ef4090d7d645e902a6fa17636e24f40f5aa881d2c23af85be3a29866"
)

_TRIGGERS = (
    "deals_no_update",
    "deals_no_delete",
    "deals_no_reinsert_existing",
)


# Written against the live column list, not guessed: `backtests` has no
# `date_from`/`status`, and every column named here is NOT NULL with no
# default. `magic_number` varies per row so two backtests never collide
# on a UNIQUE the guards are not the subject of.
_INSERT_STRATEGY = (
    "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
    "timeframe, created_at_utc) VALUES "
    "('strat-a', 1, 4242, 'EURUSD', 'H1', '2024-05-01T00:00:00Z')"
)

_INSERT_BACKTEST = (
    "INSERT INTO backtests (run_hash, strategy_id, strategy_version, "
    "magic_number, symbol, timeframe, ingested_at_utc, total_net_profit, "
    "gross_profit, gross_loss, total_trades) VALUES "
    "(?, 'strat-a', 1, ?, 'EURUSD', 'H1', '2024-05-01T00:00:00Z', "
    "10.0, 20.0, -10.0, 2)"
)

# `id` is OMITTED, exactly as `DealRepository` omits it.
_INSERT_DEAL = (
    "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, "
    "type, volume, price, commission, swap, profit) VALUES "
    "(?, ?, ?, ?, 'EURUSD', 'buy', 0.1, 1.1, 0.0, 0.0, ?)"
)


def _raw_connect(path: Path, *, target_version: int) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=target_version)
    assert conn.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    """Minimal parent chain, then one deal.

    Mirrors the production writer: `id` is OMITTED, so `NEW.id` is NULL
    in a BEFORE INSERT trigger and the rowid arm of the reinsert guard
    cannot fire on a sanctioned write.
    """
    conn.execute(_INSERT_STRATEGY)
    conn.execute(_INSERT_BACKTEST, ("run-a", 1))
    conn.execute(_INSERT_DEAL, (1, 0, "2024-01-02T00:00:00Z", 555, 5.0))
    conn.commit()


# Each forgery runs at 22 (must succeed) and at 23 (must be refused).
_FORGERIES = (
    ("update_profit", "UPDATE deals SET profit = 0 WHERE id = 1"),
    ("delete_row", "DELETE FROM deals WHERE id = 1"),
    # Conflicts on the ROWID, with a DIFFERENT `(backtest_id, seq)` so
    # the UNIQUE index is not the thing rejecting it at 23.
    (
        "replace_same_rowid",
        "INSERT OR REPLACE INTO deals (id, backtest_id, seq, time_utc, "
        "deal_ticket, symbol, type, volume, price, commission, swap, profit) "
        "VALUES (1, 1, 99, '1999-01-01T00:00:00Z', 1, 'X', 'sell', 9.9, 9.9, "
        "0.0, 0.0, -99.0)",
    ),
    # Conflicts on the UNIQUE `(backtest_id, seq)`, with `id` omitted so
    # the rowid is not the conflict target.
    (
        "replace_same_unique_key",
        "INSERT OR REPLACE INTO deals (backtest_id, seq, time_utc, "
        "deal_ticket, symbol, type, volume, price, commission, swap, profit) "
        "VALUES (1, 0, '1999-01-01T00:00:00Z', 1, 'X', 'sell', 9.9, 9.9, "
        "0.0, 0.0, -99.0)",
    ),
)


class TestMigration023GoldenHashPin:
    @pytest.mark.parametrize("version", sorted(_PRIOR_GOLDENS))
    def test_prior_migration_scripts_are_byte_identical(self, version: int) -> None:
        text = dict(schema.MIGRATIONS)[version]
        assert hashlib.sha256(text.encode()).hexdigest() == _PRIOR_GOLDENS[version]

    def test_migration_023_script_is_pinned(self) -> None:
        text = dict(schema.MIGRATIONS)[23]
        assert hashlib.sha256(text.encode()).hexdigest() == _MIGRATION_023_GOLDEN_SHA256


class TestMigration023Additivity:
    @pytest.fixture()
    def conn(self, tmp_path: Path):
        connection = db.connect(tmp_path / "rtb.db")
        yield connection
        connection.close()

    def test_migrations_tuple_is_gapless_and_ordered_through_023(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:23] == list(range(1, 24))
        # The tail tripwire this test carried (`MIGRATIONS[-1][0] == 23`)
        # did its job: migration 024 (change
        # `storage-baselines-column-scoped-guard`) could not be appended
        # without an explicit test edit. Per the same hand-off 022
        # performed when 023 landed, the tripwire now lives in
        # `test_storage_schema_migration_024.py`. The prefix assertion
        # above still fails if any version at or below 23 is renumbered,
        # reordered or removed.

    @pytest.mark.parametrize("trigger", _TRIGGERS)
    def test_trigger_exists_on_deals(
        self, conn: sqlite3.Connection, trigger: str
    ) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name = ?",
            (trigger,),
        ).fetchone()
        assert row is not None, f"{trigger} missing"
        assert "ON deals" in row[0]

    def test_ledger_records_023_as_executed(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT script_sha256, source FROM schema_migrations WHERE version = 23"
        ).fetchone()
        assert row == (_MIGRATION_023_GOLDEN_SHA256, "executed")

    def test_attestation_still_verifies(self, conn: sqlite3.Connection) -> None:
        report = verify_migration_attestation(conn)
        assert report.verdict == "verified"
        # Not pinned to 23: `db.connect()` migrates to `latest_version()`,
        # so this asserts the ledger still verifies at whatever the tail
        # is. Pinning the tail is 024's job (see the hand-off above).
        assert report.schema_version >= 23

    def test_downgrade_below_23_is_rejected(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=22)


class TestDealsForgeryDifferential:
    """Each forgery must SUCCEED at 22 and be REFUSED at 23.

    The pair is the point: the v22 half proves the forgery is reachable
    at all, so the v23 refusal is attributable to the new triggers and
    not to a constraint that was already there.
    """

    @pytest.mark.parametrize(("label", "sql"), _FORGERIES)
    def test_forgery_succeeds_before_the_guards(
        self, tmp_path: Path, label: str, sql: str
    ) -> None:
        conn = _raw_connect(tmp_path / f"v22_{label}.db", target_version=22)
        try:
            _seed(conn)
            conn.execute(sql)
            conn.commit()
        finally:
            conn.close()

    @pytest.mark.parametrize(("label", "sql"), _FORGERIES)
    def test_forgery_is_refused_after_the_guards(
        self, tmp_path: Path, label: str, sql: str
    ) -> None:
        conn = _raw_connect(tmp_path / f"v23_{label}.db", target_version=23)
        try:
            _seed(conn)
            before = conn.execute(
                "SELECT profit, seq, time_utc FROM deals WHERE id = 1"
            ).fetchone()
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                conn.execute(sql)
            conn.rollback()
            after = conn.execute(
                "SELECT profit, seq, time_utc FROM deals WHERE id = 1"
            ).fetchone()
            assert after == before
        finally:
            conn.close()


class TestGuardsDoNotRefuseHealthyWrites:
    """The refusal half is worthless without this half.

    A trigger that refused every write whatsoever would pass every test
    in the class above.
    """

    def test_production_shaped_appends_still_work(self, tmp_path: Path) -> None:
        conn = _raw_connect(tmp_path / "healthy.db", target_version=23)
        try:
            _seed(conn)
            # Same backtest, later seq -- the ordinary append.
            conn.execute(_INSERT_DEAL, (1, 1, "2024-01-03T00:00:00Z", 556, -2.0))
            # A DIFFERENT backtest reusing seq 0 -- the UNIQUE key is the
            # PAIR, and a guard keyed on `seq` alone would refuse this.
            conn.execute(_INSERT_BACKTEST, ("run-b", 2))
            conn.execute(_INSERT_DEAL, (2, 0, "2024-03-02T00:00:00Z", 557, 7.0))
            conn.commit()
            assert conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 3
        finally:
            conn.close()

    def test_repository_create_many_still_writes(self, tmp_path: Path) -> None:
        """The real production writer, not a hand-rolled INSERT."""
        from rtb.storage.repositories import BacktestRepository, DealRepository

        conn = db.connect(tmp_path / "repo.db")
        try:
            conn.execute(_INSERT_STRATEGY)
            conn.commit()
            backtest = BacktestRepository(conn).create(
                run_hash="run-repo",
                strategy_id="strat-a",
                strategy_version=1,
                magic_number=1,
                symbol="EURUSD",
                timeframe="H1",
                ingested_at_utc="2024-05-01T00:00:00Z",
                total_net_profit=10.0,
                gross_profit=20.0,
                gross_loss=-10.0,
                total_trades=3,
            )
            repo = DealRepository(conn)
            repo.create_many(
                backtest.id,
                [
                    {
                        "seq": index,
                        "time_utc": f"2024-01-0{index + 1}T00:00:00Z",
                        "deal_ticket": 1000 + index,
                        "symbol": "EURUSD",
                        "type": "buy",
                        "volume": 0.1,
                        "price": 1.1,
                        "commission": 0.0,
                        "swap": 0.0,
                        "profit": 1.0,
                    }
                    for index in range(3)
                ],
            )
            assert len(repo.list_for_backtest(backtest.id)) == 3
        finally:
            conn.close()


class TestCascadeIsUnreachable:
    """The DELETE guard does not fight the FK cascade, because the
    cascade cannot fire.

    `deals.backtest_id` REFERENCES `backtests (id) ON DELETE CASCADE`.
    `backtests_no_delete` (migration 014) refuses the parent DELETE
    first, so no cascade ever reaches `deals`. Pinned here so a future
    relaxation of that trigger surfaces as a failure in this file rather
    than as a silent loss of the rows every audit recomputes its
    baseline from.

    The message match is what makes the pin real, and it is not
    decoration. Both triggers raise `sqlite3.IntegrityError`, and both
    leave the rows intact, so a bare `pytest.raises` plus a row count
    would pin nothing while claiming to pin the ordering. Matching on
    the `backtests` message is the only thing that distinguishes "the
    parent DELETE never started" from "the cascade was caught
    downstream".

    That counterfactual is EXECUTED below rather than asserted --
    `test_dropping_the_parent_guard_is_caught_downstream` actually drops
    `backtests_no_delete` and shows which guard speaks. It was written
    because a reviewer argued the opposite behaviour from documented
    PRAGMA semantics, and prose cannot settle that.
    """

    def test_parent_delete_is_refused_before_any_cascade(self, tmp_path: Path) -> None:
        conn = _raw_connect(tmp_path / "cascade.db", target_version=23)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            _seed(conn)
            with pytest.raises(sqlite3.IntegrityError, match="backtests is write-once"):
                conn.execute("DELETE FROM backtests WHERE id = 1")
            conn.rollback()
            assert conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 1
        finally:
            conn.close()

    def test_dropping_the_parent_guard_is_caught_downstream(
        self, tmp_path: Path
    ) -> None:
        """Executes the counterfactual the class docstring rests on.

        Drops `backtests_no_delete` on a throwaway database and shows
        that the cascade then reaches `deals_no_delete`, raising the
        SAME `sqlite3.IntegrityError` -- which is exactly why the test
        above must match on the message.

        It also pins a SQLite behaviour this codebase depends on and
        does NOT get for free. An FK `ON DELETE CASCADE` action DOES
        fire the child's BEFORE DELETE trigger with
        `recursive_triggers` OFF. That is the opposite of `INSERT OR
        REPLACE`, whose implicit conflict-resolution DELETE does NOT
        fire BEFORE DELETE triggers under the same PRAGMA -- the very
        bypass migrations 021 and 022 exist to close. Two
        implicit deletes, two different answers, one PRAGMA: reasoning
        by analogy from one to the other gives the wrong result, so this
        asserts the FK case instead of inferring it.
        """
        conn = _raw_connect(tmp_path / "counterfactual.db", target_version=23)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            assert conn.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
            _seed(conn)
            conn.execute("DROP TRIGGER backtests_no_delete")

            with pytest.raises(sqlite3.IntegrityError, match="deals are append-only"):
                conn.execute("DELETE FROM backtests WHERE id = 1")
            conn.rollback()

            # The rows survive either way -- which is precisely why a
            # row-count assertion cannot tell the two guards apart.
            assert conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 1
        finally:
            conn.close()
