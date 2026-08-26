"""Migration 026 -- `backtest_openings`, and the residual it closes.

`parse_report()` reads the tester's leading `type='balance'` deposit row
into `BacktestReport.opening_balance` and `opening_balance_at`, and its
own comment states exactly why it keeps BOTH: "the level is derivable
from the first deal but the TIME is not -- and the elapsed span is half
of what a stagnation figure means".

`ingest_report()` then persisted NEITHER. So every consumer reading a
balance series back out of `deals` had to derive the level arithmetically
and could not derive the time at all. On this repository's own captured
report the deposit lands at 2024-01-01 00:00 and the first deal at
2024-01-02 00:04, so the approved-for-demo page seeded 1444 minutes late
and reported 0.027 days of stagnation where the backtest page reported
1.030 -- a factor of 38, the same factor `rtb.tester.performance` records
for the same class of error on the same report.

WHY A NEW TABLE AND NOT TWO COLUMNS on `backtests`: that table is
write-once, so the separate table provides an explicit backfill path for
already-ingested rows. At migration 026 design time, `ALTER TABLE ... ADD
COLUMN` was additionally REFUSED by `_canonical_schema_sha256_after()`:
its then-current merge model duplicated the rewritten table row and would
have written a permanently wrong hash into a write-once ledger row.
Migration 028 superseded that limitation by hashing isolated execution on
a copy of the live database; the explicit backfill path remains the lasting
reason for the separate table.

The guards are the three-part write-once rule migrations 021/022
established, for the same reason: `*_no_update`/`*_no_delete` alone are
NOT enough, because `INSERT OR REPLACE` is DELETE + INSERT and with
`recursive_triggers` OFF -- SQLite's default -- the internal
conflict-resolution DELETE fires no BEFORE DELETE trigger.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation

_MIGRATION_026_GOLDEN_SHA256 = (
    "d161e581eff2d403719eccfd63617d9cb65073a0526b26a0f5e8af9068b45600"
)
"""The script's own hash, pinned.

From migration 019 onward the attestation ledger hashes each migration's
RAW TEXT, so editing `_MIGRATION_026_BACKTEST_OPENINGS` breaks
attestation on every database that already ran it. This makes that a loud
test failure rather than a silent divergence discovered on someone else's
machine. Corrections go in `schema.py`'s module docstring, never in the
migration text.
"""


@pytest.fixture()
def conn(tmp_path: Path):
    connection = db.connect(tmp_path / "rtb.db")
    connection.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('s', 1, 1, 'EURUSD', 'D1', 'x')"
    )
    for run_hash in ("h1", "h2"):
        connection.execute(
            "INSERT INTO backtests (run_hash, strategy_id, strategy_version, "
            "magic_number, symbol, timeframe, ingested_at_utc, total_net_profit, "
            "gross_profit, gross_loss, profit_factor, expected_payoff, "
            "total_trades, max_drawdown, max_drawdown_percent) VALUES "
            "(?, 's', 1, 1, 'EURUSD', 'D1', 'x', 0, 0, 0, 1.0, 0, 0, 0, 0)",
            (run_hash,),
        )
    connection.commit()
    yield connection
    connection.close()


def _record(
    connection: sqlite3.Connection, backtest_id: int = 1, *, level: float = 10000.0
) -> None:
    connection.execute(
        "INSERT INTO backtest_openings (backtest_id, opening_balance, "
        "opening_balance_at_utc) VALUES (?, ?, '2024-01-01T00:00:00')",
        (backtest_id, level),
    )
    connection.commit()


class TestMigration026GoldenHashPin:
    def test_the_script_is_byte_identical(self) -> None:
        text = dict(schema.MIGRATIONS)[26]
        assert hashlib.sha256(text.encode()).hexdigest() == _MIGRATION_026_GOLDEN_SHA256


class TestMigration026Additivity:
    def test_migrations_tuple_is_gapless_and_ordered_through_040(self) -> None:
        # A LITERAL, not `latest_version()`. Deriving it would make this
        # agree with whatever the tuple says, which is the one thing it
        # must not do: adding a migration has to be a decision someone
        # takes, not a number that follows along.
        assert [version for version, _ in schema.MIGRATIONS] == list(
            range(1, schema.latest_version() + 1)
        )
        # THE TAIL TRIPWIRE, handed over from
        # `test_storage_schema_migration_025.py`. The next migration takes
        # it from here.
        assert schema.MIGRATIONS[25][0] == 26

    def test_it_adds_exactly_one_table_and_drops_none(
        self, conn: sqlite3.Connection
    ) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert "backtest_openings" in tables
        # The tables 025 already guaranteed, none of them dropped.
        for earlier in ("candidate_backtests", "oos_results", "backtests", "deals"):
            assert earlier in tables

    def test_the_column_set_is_what_the_writer_needs(
        self, conn: sqlite3.Connection
    ) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(backtest_openings)")}
        assert columns == {
            "id",
            "backtest_id",
            "opening_balance",
            "opening_balance_at_utc",
        }

    def test_both_halves_are_not_null(self, conn: sqlite3.Connection) -> None:
        """THE PAIR IS STRUCTURAL, not a check somebody remembers to
        write. `summarize_backtest_report` REFUSES a report carrying one
        half rather than dropping it -- a level with no time cannot seed a
        balance series and a time with no level cannot either -- and here
        that becomes a row that exists or does not."""
        nullable = {
            row[1] for row in conn.execute("PRAGMA table_info(backtest_openings)")
            if not row[3]
        }
        assert "opening_balance" not in nullable
        assert "opening_balance_at_utc" not in nullable

    def test_it_is_a_strict_table(self, conn: sqlite3.Connection) -> None:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'backtest_openings'"
        ).fetchone()[0]
        assert "STRICT" in sql

    def test_the_ledger_records_026_as_executed(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT source FROM schema_migrations WHERE version = 26"
        ).fetchone()
        assert row is not None
        assert row[0] == "executed"

    def test_attestation_still_verifies(self, conn: sqlite3.Connection) -> None:
        report = verify_migration_attestation(conn)
        assert report.verdict == "verified"
        assert report.schema_version >= 26


class TestItIsWriteOnce:
    """Every mutation shape, refused. The REPLACE case is the one a pair
    of `*_no_update`/`*_no_delete` triggers would miss.

    Write-once for the same reason `backtests` is: this pair is the START
    of the balance series every drawdown and stagnation figure is measured
    over, so moving it retroactively moves numbers a gate already recorded
    a verdict against.
    """

    def test_an_opening_can_be_recorded_once(self, conn: sqlite3.Connection) -> None:
        _record(conn)
        row = conn.execute(
            "SELECT backtest_id, opening_balance, opening_balance_at_utc "
            "FROM backtest_openings"
        ).fetchone()
        assert row == (1, 10000.0, "2024-01-01T00:00:00")

    def test_update_is_refused(self, conn: sqlite3.Connection) -> None:
        _record(conn)
        with pytest.raises(sqlite3.IntegrityError, match="UPDATE forbidden"):
            conn.execute("UPDATE backtest_openings SET opening_balance = 1")

    def test_delete_is_refused(self, conn: sqlite3.Connection) -> None:
        _record(conn)
        with pytest.raises(sqlite3.IntegrityError, match="DELETE forbidden"):
            conn.execute("DELETE FROM backtest_openings")

    def test_the_same_backtest_twice_is_refused(self, conn: sqlite3.Connection) -> None:
        _record(conn)
        with pytest.raises(sqlite3.IntegrityError, match="already has an opening"):
            _record(conn, level=9999.0)

    def test_replace_cannot_bypass_the_guard(self, conn: sqlite3.Connection) -> None:
        """`INSERT OR REPLACE` is DELETE + INSERT, and with
        `recursive_triggers` OFF the internal DELETE fires no BEFORE
        DELETE trigger. A `BEFORE INSERT ... WHEN EXISTS` guard runs while
        the old row is still present and is therefore independent of that
        PRAGMA -- which is the whole reason migrations 021/022 exist."""
        _record(conn)
        with pytest.raises(sqlite3.IntegrityError, match="already has an opening"):
            conn.execute(
                "INSERT OR REPLACE INTO backtest_openings (backtest_id, "
                "opening_balance, opening_balance_at_utc) VALUES (1, 1.0, 'x')"
            )

    def test_a_rowid_collision_is_refused(self, conn: sqlite3.Connection) -> None:
        """The OTHER conflict target. `REPLACE` overwrites on ANY
        uniqueness conflict, so a guard keyed only on the domain key
        admits a rowid-collision REPLACE -- here `backtest_id` is UNIQUE
        AND `id` is the rowid alias, so both arms are needed."""
        _record(conn)
        with pytest.raises(sqlite3.IntegrityError, match="already exists"):
            conn.execute(
                "INSERT INTO backtest_openings (id, backtest_id, opening_balance, "
                "opening_balance_at_utc) VALUES (1, 2, 1.0, 'x')"
            )

    def test_a_different_backtest_is_accepted(self, conn: sqlite3.Connection) -> None:
        """The discrimination, so the guards above are not simply a table
        that refuses every second write."""
        _record(conn, 1)
        _record(conn, 2, level=5000.0)
        recorded = {
            row[0] for row in conn.execute("SELECT backtest_id FROM backtest_openings")
        }
        assert recorded == {1, 2}


class TestTheRowidPlaceholderCannotWedgeIt:
    """`NEW.id > 0` in the re-insert arm is load-bearing, not defensive.

    `rtb.storage.rowid_audit` records the measurement: SQLite hands a
    BEFORE INSERT trigger the placeholder rowid `-1` when the writer omits
    the column, and negative rowids are LEGAL. An arm written as
    `WHERE id = NEW.id` therefore evaluates `id = -1` on every sanctioned
    insert, and one planted row at `-1` makes it refuse every subsequent
    legitimate write to the table, permanently -- an outage that reads
    like corruption.
    """

    def test_a_planted_negative_rowid_does_not_wedge_the_table(
        self, conn: sqlite3.Connection
    ) -> None:
        conn.execute(
            "INSERT INTO backtest_openings (id, backtest_id, opening_balance, "
            "opening_balance_at_utc) VALUES (-1, 1, 1.0, 'x')"
        )
        conn.commit()
        # A sanctioned insert OMITS the rowid, so the trigger sees -1 --
        # which the planted row now matches. `NEW.id > 0` is what keeps
        # this from being refused.
        _record(conn, 2)
        assert (
            conn.execute("SELECT count(*) FROM backtest_openings").fetchone()[0] == 2
        )
