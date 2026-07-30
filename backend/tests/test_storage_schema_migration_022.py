"""Tests for migration 022 (`rtb.storage.schema`, SDD change
`storage-rowid-reinsert-guards`) -- the eight additive
`*_no_reinsert_rowid` BEFORE INSERT triggers that close the ROWID arm on
guards earlier migrations installed with a domain-key arm only.

Migration 021 gave a BEFORE INSERT guard to the four self-declared
write-once tables that had NONE. It could not fix the guards that were
already there. Those test only their domain key --
`oos_results_one_per_campaign` checks `campaign_id = NEW.campaign_id`,
and its siblings likewise -- so an `INSERT OR REPLACE` supplying an
EXISTING rowid under a FRESH domain key passes them, conflicts on the
PRIMARY KEY instead, and REPLACE's conflict-resolution DELETE removes
the occupying row without firing a BEFORE DELETE trigger (with
`recursive_triggers` at SQLite's default OFF).

The structural test at the bottom is the one that matters most for the
future: it derives every table's REAL `INTEGER PRIMARY KEY` column from
the schema and asserts the rowid arm is present, so the eight-table list
cannot silently drift as tables are added. It also catches the mistake
made while writing this change -- a first pass grepped for
`id = NEW.id` and wrongly flagged `schema_migrations`, whose rowid alias
is `version` and which migration 021 already covers under that name.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.errors import SchemaDowngradeError

# Carried forward VERBATIM from `test_storage_schema_migration_021.py`
# -- never hand-typed -- proving migration 022 mutates no prior script.
# This matters more than in an ordinary migration test: from 019 onward
# the attestation ledger hashes each migration's own text, so editing
# even a comment inside an earlier constant would make every existing
# database fail `verify_migration_attestation()`.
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
}

_MIGRATION_022_GOLDEN_SHA256 = (
    "69d7034dedf6d7d94d8ffd9c80516f7440201396fea9bd2257ce6f9533ecf505"
)

_GUARDED = {
    "oos_results": "oos_results_no_reinsert_rowid",
    "approved_packages": "approved_packages_no_reinsert_rowid",
    "campaign_robustness_configs": "campaign_robustness_configs_no_reinsert_rowid",
    "campaign_tick_datasets": "campaign_tick_datasets_no_reinsert_rowid",
    "monte_carlo_results": "monte_carlo_results_no_reinsert_rowid",
    "optimization_results": "optimization_results_no_reinsert_rowid",
    "sensitivity_results": "sensitivity_results_no_reinsert_rowid",
    "walk_forward_results": "walk_forward_results_no_reinsert_rowid",
}


def _raw(path: Path, *, target_version: int) -> sqlite3.Connection:
    """A RAW connection at `target_version` with `recursive_triggers` at
    SQLite's DEFAULT (OFF) -- the configuration of every connection this
    codebase did not open, and the one these triggers exist to resist.
    `db.connect()` cannot be used: it migrates to `latest_version()`
    unconditionally and turns the PRAGMA ON."""
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=target_version)
    assert conn.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
    return conn


class TestMigration022GoldenHashPin:
    @pytest.mark.parametrize("version", sorted(_PRIOR_GOLDENS))
    def test_prior_migration_scripts_are_byte_identical(self, version: int) -> None:
        text = dict(schema.MIGRATIONS)[version]
        assert hashlib.sha256(text.encode()).hexdigest() == _PRIOR_GOLDENS[version]

    def test_migration_022_script_is_pinned(self) -> None:
        text = dict(schema.MIGRATIONS)[22]
        assert hashlib.sha256(text.encode()).hexdigest() == _MIGRATION_022_GOLDEN_SHA256


class TestMigration022Additivity:
    @pytest.fixture()
    def conn(self, tmp_path: Path):
        connection = db.connect(tmp_path / "rtb.db")
        yield connection
        connection.close()

    def test_migrations_tuple_is_gapless_and_ordered_through_022(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:22] == list(range(1, 23))
        # The tail tripwire this test carried (`MIGRATIONS[-1][0] == 22`)
        # did its job: migration 023 (change `storage-deals-append-only`)
        # could not be appended without an explicit test edit. Per the
        # same hand-off 021 performed when 022 landed, the tripwire now
        # lives in `test_storage_schema_migration_023.py`. What stays
        # here is the prefix assertion above, which still fails if any
        # version at or below 22 is renumbered, reordered or removed.

    @pytest.mark.parametrize(("table", "trigger"), sorted(_GUARDED.items()))
    def test_each_guard_exists_and_is_before_insert(
        self, conn: sqlite3.Connection, table: str, trigger: str
    ) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name = ?", (trigger,)
        ).fetchone()
        assert row is not None, f"{trigger} missing"
        assert "BEFORE INSERT" in row[0]
        assert f"ON {table}" in row[0]

    def test_ledger_records_022_as_executed(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT script_sha256, source FROM schema_migrations WHERE version = 22"
        ).fetchone()
        assert row == (_MIGRATION_022_GOLDEN_SHA256, "executed")

    def test_attestation_still_verifies(self, conn: sqlite3.Connection) -> None:
        report = verify_migration_attestation(conn)
        assert report.verdict == "verified"
        # Not pinned to 22: `db.connect()` migrates to `latest_version()`,
        # so this asserts the ledger still verifies at whatever the tail
        # is. Pinning the tail is 023's job (see the hand-off above).
        assert report.schema_version >= 22

    def test_downgrade_below_22_is_rejected(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=21)

    def test_raise_messages_are_single_string_literals(self) -> None:
        text = dict(schema.MIGRATIONS)[22]
        for match in re.finditer(r"RAISE\(ABORT,(.*?)\);", text, re.S):
            argument = match.group(1)
            assert "||" not in argument
            assert argument.count("'") == 2


class TestEveryWriteOnceGuardCoversItsRowid:
    """The structural guarantee, and the test that matters most here.

    Deriving each table's REAL `INTEGER PRIMARY KEY` column from the
    schema — rather than assuming it is called `id` — is not pedantry: a
    first pass at this change grepped for `id = NEW.id`, wrongly flagged
    `schema_migrations` as unguarded, and would have added a duplicate
    trigger for a column that is not its rowid. `schema_migrations`'
    rowid alias is `version`, and migration 021 already covers it under
    that name.
    """

    @pytest.fixture()
    def conn(self, tmp_path: Path):
        connection = db.connect(tmp_path / "rtb.db")
        yield connection
        connection.close()

    def test_no_before_insert_guard_omits_its_rowid_arm(
        self, conn: sqlite3.Connection
    ) -> None:
        uncovered: list[str] = []
        for (table,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            triggers = [
                row[0] or ""
                for row in conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='trigger' "
                    "AND tbl_name = ? AND sql LIKE '%BEFORE INSERT%'",
                    (table,),
                )
            ]
            if not triggers:
                continue
            ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name = ?", (table,)
            ).fetchone()[0]
            match = re.search(r"(\w+)\s+INTEGER\s+PRIMARY\s+KEY", ddl, re.IGNORECASE)
            # A silent `continue` here would exempt the table without any
            # signal -- reintroducing exactly the vacuous pass this test
            # exists to prevent. Every table in this schema declares its
            # rowid alias INLINE, so a miss means the schema grew a shape
            # this check does not understand (a table-level
            # `PRIMARY KEY (x)` clause, or a WITHOUT ROWID table) and the
            # check must be extended rather than quietly skipped.
            assert match is not None, (
                f"{table!r} has a BEFORE INSERT guard but no inline "
                "`<col> INTEGER PRIMARY KEY` declaration this check can read -- "
                "extend the derivation instead of letting the table go unchecked"
            )
            rowid_column = match.group(1)
            pattern = rf"\b{rowid_column}\s*=\s*NEW\.{rowid_column}\b"
            if not any(re.search(pattern, sql) for sql in triggers):
                uncovered.append(f"{table} (rowid column {rowid_column!r})")

        assert uncovered == [], (
            "every table with a BEFORE INSERT guard must also test its own rowid, "
            "or an INSERT OR REPLACE supplying an existing rowid under a fresh "
            f"domain key silently destroys the occupying row: {uncovered}"
        )


class TestMigration022ClosesTheRowidBypass:
    """The differential: the SAME statement at v21 and at v22.

    `campaign_tick_datasets` is used because it exposes the mechanism in
    its clearest form. Its pre-existing guard,
    `campaign_tick_datasets_one_per_campaign_symbol`, tests
    `(campaign_id, symbol)`. A REPLACE supplying the EXISTING rowid with
    a FRESH symbol therefore passes that guard -- no row exists for that
    pair -- collides on the PRIMARY KEY instead, and quietly destroys
    the row that occupied it. The domain-key guard is not weak; it is
    answering a different question.
    """

    def _seed(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO campaigns "
            "(campaign_id, spec_json, limits_json, train_start_utc, train_end_utc, "
            " validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
            " state, created_at_utc) "
            "VALUES ('camp-a', '{}', '{}', "
            "        '2020-01-01T00:00:00Z', '2020-03-31T00:00:00Z', "
            "        '2020-04-01T00:00:00Z', '2020-05-31T00:00:00Z', "
            "        '2020-06-01T00:00:00Z', '2020-12-31T00:00:00Z', "
            "        'ACTIVE', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO campaign_tick_datasets "
            "(campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
            "VALUES (1, 'EURUSD', '{}', 'a', '2026-01-01T00:00:00Z')"
        )
        conn.commit()

    # Existing rowid, FRESH symbol: sails past the domain-key guard and
    # conflicts on the primary key.
    _FORGE = (
        "INSERT OR REPLACE INTO campaign_tick_datasets "
        "(id, campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
        "VALUES (1, 1, 'GBPUSD', '{}', 'FORGED', '2026-01-02T00:00:00Z')"
    )

    def test_the_forgery_succeeded_at_version_21(self, tmp_path: Path) -> None:
        """Without this, the v22 refusal below would pass just as happily
        had the bypass never existed."""
        conn = _raw(tmp_path / "v21.db", target_version=21)
        self._seed(conn)
        before = conn.execute(
            "SELECT symbol, snapshot_sha256 FROM campaign_tick_datasets"
        ).fetchone()
        rows_before = conn.execute(
            "SELECT count(*) FROM campaign_tick_datasets"
        ).fetchone()[0]

        conn.execute(self._FORGE)
        conn.commit()

        after = conn.execute(
            "SELECT symbol, snapshot_sha256 FROM campaign_tick_datasets"
        ).fetchone()
        assert before == ("EURUSD", "a")
        assert after == ("GBPUSD", "FORGED")
        # Replaced IN PLACE, not appended -- which is what made the
        # destruction of the EURUSD pin silent.
        assert (
            conn.execute("SELECT count(*) FROM campaign_tick_datasets").fetchone()[0]
            == rows_before
        )
        conn.close()

    def test_the_same_forgery_is_refused_at_version_22(self, tmp_path: Path) -> None:
        conn = _raw(tmp_path / "v22.db", target_version=22)
        self._seed(conn)
        before = conn.execute(
            "SELECT symbol, snapshot_sha256 FROM campaign_tick_datasets"
        ).fetchone()

        # Matched against the new rowid guard's OWN full message, not the
        # bare substring: `campaign_tick_datasets` carries a second
        # BEFORE INSERT trigger whose refusal reads "dataset already
        # recorded", and pinning the specific wording keeps this
        # differential unambiguous if a future trigger reuses the phrase.
        with pytest.raises(
            sqlite3.IntegrityError, match="a row with this id already exists"
        ):
            conn.execute(self._FORGE)

        conn.rollback()
        assert (
            conn.execute(
                "SELECT symbol, snapshot_sha256 FROM campaign_tick_datasets"
            ).fetchone()
            == before
        )
        conn.close()

    def test_the_domain_key_guard_is_still_the_one_that_fires_for_a_duplicate_pair(
        self, tmp_path: Path
    ) -> None:
        """The new trigger adds an arm; it must not take over the existing
        rule. A genuine duplicate `(campaign_id, symbol)` must still be
        refused by the guard that owns that invariant, with its own
        message."""
        conn = _raw(tmp_path / "v22.db", target_version=22)
        self._seed(conn)
        with pytest.raises(sqlite3.IntegrityError, match="dataset already recorded"):
            conn.execute(
                "INSERT INTO campaign_tick_datasets "
                "(campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
                "VALUES (1, 'EURUSD', '{}', 'b', '2026-01-02T00:00:00Z')"
            )
        conn.rollback()
        conn.close()

    def test_a_legitimate_append_still_works(self, tmp_path: Path) -> None:
        """Production inserts OMIT the rowid, so `NEW.id` is NULL and the
        new guard can never fire on them."""
        conn = _raw(tmp_path / "v22.db", target_version=22)
        self._seed(conn)
        conn.execute(
            "INSERT INTO campaign_tick_datasets "
            "(campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
            "VALUES (1, 'GBPUSD', '{}', 'b', '2026-01-02T00:00:00Z')"
        )
        conn.commit()
        assert conn.execute("SELECT count(*) FROM campaign_tick_datasets").fetchone()[0] == 2
        conn.close()
