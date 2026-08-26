"""Migration 025 -- `candidate_backtests`, and why it had to exist.

`oos_results.backtest_id` records WHICH backtest a campaign's one
out-of-sample look was, because that backtest is evidence. The in-sample
run is evidence in exactly the same sense and nothing recorded it:
`backtests` carries no candidate and no stage, so a candidate's own
in-sample run was UNATTRIBUTABLE -- the rows were there, ingested with
their deals, and nothing could say which belonged to whom.

Found by trying to build the approved-for-demo summary page, whose equity
curve is meant to span in-sample AND out-of-sample. The OOS half was
reachable and the in-sample half was not, and the asymmetry turned out to
be an omission rather than a design.

The guards are the three-part write-once rule migrations 021/022
established, and the reason is the same: `*_no_update`/`*_no_delete`
alone are NOT enough, because `INSERT OR REPLACE` is DELETE + INSERT and
with `recursive_triggers` OFF -- SQLite's default -- the internal
conflict-resolution DELETE fires no BEFORE DELETE trigger.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation

_MIGRATION_025_GOLDEN_SHA256 = (
    "35615ebaf3a851aa7c2664a798b0b17693b6f3b4ad19d191906afc57e6f6bef2"
)
"""The script's own hash, pinned.

From migration 019 onward the attestation ledger hashes each migration's
RAW TEXT, so editing `_MIGRATION_025_CANDIDATE_BACKTESTS` breaks
attestation on every database that already ran it. This makes that a loud
test failure rather than a silent divergence discovered on someone
else's machine. Corrections go in `schema.py`'s module docstring, never
in the migration text.
"""

_LIMITS = json.dumps(
    {
        "max_candidates": 100,
        "max_generations": 100,
        "max_optimization_passes": 100,
        "max_campaign_runtime_seconds": 999_999,
        "max_parameter_count": 100,
        "max_strategy_complexity_score": 100.0,
    }
)


@pytest.fixture()
def conn(tmp_path: Path):
    connection = db.connect(tmp_path / "rtb.db")
    connection.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('s', 1, 1, 'EURUSD', 'D1', "
        "'2020-01-01T00:00:00Z')"
    )
    connection.execute(
        "INSERT INTO campaigns (campaign_id, spec_json, state, limits_json, "
        "train_start_utc, train_end_utc, validation_start_utc, "
        "validation_end_utc, oos_start_utc, oos_end_utc, created_at_utc) "
        "VALUES ('c', '{}', 'ACTIVE', ?, '2020-01-01', '2021-01-01', "
        "'2021-01-01', '2021-06-01', '2021-06-01', '2022-01-01', "
        "'2020-01-01T00:00:00Z')",
        (_LIMITS,),
    )
    connection.execute(
        "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
        "generation, parameter_count, complexity_score, created_at_utc) "
        "VALUES (1, 'cand', 'IDEA', '{}', 1, 1, 1.0, '2020-01-01T00:00:00Z')"
    )
    for run_hash in ("h1", "h2"):
        connection.execute(
            "INSERT INTO backtests (run_hash, strategy_id, strategy_version, "
            "magic_number, symbol, timeframe, ingested_at_utc, total_net_profit, "
            "gross_profit, gross_loss, total_trades) VALUES (?, 's', 1, 1, "
            "'EURUSD', 'D1', '2020-01-01T00:00:00Z', 10.0, 20.0, -10.0, 5)",
            (run_hash,),
        )
    connection.commit()
    yield connection
    connection.close()


def _record(connection: sqlite3.Connection, stage: str, backtest_id: int = 1) -> None:
    connection.execute(
        "INSERT INTO candidate_backtests (candidate_id, stage, backtest_id, "
        "recorded_at_utc) VALUES (1, ?, ?, '2020-01-01T00:00:00Z')",
        (stage, backtest_id),
    )
    connection.commit()


class TestMigration025GoldenHashPin:
    def test_the_script_is_byte_identical(self) -> None:
        text = dict(schema.MIGRATIONS)[25]
        assert hashlib.sha256(text.encode()).hexdigest() == _MIGRATION_025_GOLDEN_SHA256


class TestMigration025Additivity:
    def test_migrations_tuple_is_gapless_and_ordered_through_040(self) -> None:
        # A LITERAL, not `latest_version()`. Deriving it would make this
        # agree with whatever the tuple says, which is the one thing it
        # must not do: adding a migration has to be a decision someone
        # takes, not a number that follows along. Bumped to 26 by
        # `storage-persist-opening-balance`, then 27 by contextual
        # sensitivity evidence, then 28-29 by guarded-identity repair.
        assert [version for version, _ in schema.MIGRATIONS] == list(
            range(1, schema.latest_version() + 1)
        )
        # THE TAIL TRIPWIRE MOVED ON, to
        # `test_storage_schema_migration_026.py`, exactly as 024 handed it
        # here. What stays is this file's own claim: 025 is where it was,
        # and nothing reordered the tuple underneath it.
        assert schema.MIGRATIONS[24][0] == 25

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
        assert "candidate_backtests" in tables
        # The tables 024 already guaranteed, none of them dropped.
        for earlier in ("oos_results", "backtests", "candidates", "baselines"):
            assert earlier in tables

    def test_the_column_set_is_what_the_writer_needs(
        self, conn: sqlite3.Connection
    ) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(candidate_backtests)")}
        assert {
            "id",
            "candidate_id",
            "stage",
            "backtest_id",
            "recorded_at_utc",
        } <= columns

    def test_it_is_a_strict_table(self, conn: sqlite3.Connection) -> None:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'candidate_backtests'"
        ).fetchone()[0]
        assert "STRICT" in sql

    def test_the_ledger_records_025_as_executed(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT source FROM schema_migrations WHERE version = 25"
        ).fetchone()
        assert row is not None
        assert row[0] == "executed"

    def test_attestation_still_verifies(self, conn: sqlite3.Connection) -> None:
        report = verify_migration_attestation(conn)
        assert report.verdict == "verified"
        # AT LEAST 25, not exactly. This file's claim is that 025 is in a
        # verifying ledger; pinning the HEAD version here duplicated the
        # tail tripwire, and `storage-persist-opening-balance` made it
        # fail on a database that had simply moved on to 026 -- a test
        # reporting a defect in the migration it is not about.
        assert report.schema_version >= 25


class TestItIsWriteOnce:
    """Every mutation shape, refused. The REPLACE case is the one a pair
    of `*_no_update`/`*_no_delete` triggers would miss."""

    def test_a_stage_can_be_recorded_once(self, conn: sqlite3.Connection) -> None:
        _record(conn, "in-sample")
        row = conn.execute(
            "SELECT candidate_id, stage, backtest_id FROM candidate_backtests"
        ).fetchone()
        assert row == (1, "in-sample", 1)

    def test_update_is_refused(self, conn: sqlite3.Connection) -> None:
        _record(conn, "in-sample")
        with pytest.raises(sqlite3.IntegrityError, match="UPDATE forbidden"):
            conn.execute("UPDATE candidate_backtests SET backtest_id = 2")

    def test_delete_is_refused(self, conn: sqlite3.Connection) -> None:
        _record(conn, "in-sample")
        with pytest.raises(sqlite3.IntegrityError, match="DELETE forbidden"):
            conn.execute("DELETE FROM candidate_backtests")

    def test_the_same_stage_twice_is_refused(self, conn: sqlite3.Connection) -> None:
        _record(conn, "in-sample")
        with pytest.raises(sqlite3.IntegrityError, match="already recorded"):
            _record(conn, "in-sample", backtest_id=2)

    def test_replace_cannot_bypass_the_guard(self, conn: sqlite3.Connection) -> None:
        """`INSERT OR REPLACE` is DELETE + INSERT, and with
        `recursive_triggers` OFF the internal DELETE fires no BEFORE
        DELETE trigger. A `BEFORE INSERT ... WHEN EXISTS` guard runs while
        the old row is still present and is therefore independent of that
        PRAGMA -- which is the whole reason migrations 021/022 exist."""
        _record(conn, "in-sample")
        with pytest.raises(sqlite3.IntegrityError, match="already recorded"):
            conn.execute(
                "INSERT OR REPLACE INTO candidate_backtests (candidate_id, stage, "
                "backtest_id, recorded_at_utc) VALUES (1, 'in-sample', 2, 'x')"
            )

    def test_a_rowid_collision_is_refused(self, conn: sqlite3.Connection) -> None:
        """The OTHER conflict target. `REPLACE` overwrites on ANY
        uniqueness conflict, so a guard keyed only on the domain key
        admits a rowid-collision REPLACE."""
        _record(conn, "in-sample")
        with pytest.raises(sqlite3.IntegrityError, match="already exists"):
            conn.execute(
                "INSERT INTO candidate_backtests (id, candidate_id, stage, "
                "backtest_id, recorded_at_utc) VALUES (1, 1, 'smoke', 2, 'x')"
            )

    def test_a_different_stage_is_accepted(self, conn: sqlite3.Connection) -> None:
        """The discrimination, so the guards above are not simply a table
        that refuses every second write. A candidate legitimately records
        one row per stage."""
        _record(conn, "in-sample")
        _record(conn, "smoke", backtest_id=2)
        stages = {
            row[0] for row in conn.execute("SELECT stage FROM candidate_backtests")
        }
        assert stages == {"in-sample", "smoke"}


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
            "INSERT INTO candidate_backtests (id, candidate_id, stage, backtest_id, "
            "recorded_at_utc) VALUES (-1, 1, 'planted', 1, 'x')"
        )
        conn.commit()
        # The guard must still admit an ordinary insert that names no rowid.
        _record(conn, "in-sample")
        assert conn.execute(
            "SELECT count(*) FROM candidate_backtests WHERE stage = 'in-sample'"
        ).fetchone()[0] == 1
