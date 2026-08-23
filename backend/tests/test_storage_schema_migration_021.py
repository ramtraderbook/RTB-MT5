"""Tests for migration 021 (`rtb.storage.schema`, SDD change
`storage-write-once-replace-guard`) -- the four additive BEFORE INSERT
`*_no_reinsert_existing` triggers that finally make `schema_migrations`,
`backtests`, `strategies` and `transition_log` write-once against
`INSERT OR REPLACE`.

Mirrors `test_storage_schema_migration_020.py`'s structure: golden
hash-pinned migrations 001-020 (carried forward VERBATIM from that
file's own pinned literals, never hand-typed), migration 021's own
golden, gapless/ordered tuple through 21 plus the tail tripwire, the
exact expected table-name set (UNCHANGED -- 021 adds no table), no
dropped tables, downgrade below 21 rejected, upgrade from a version-20
database, and the RAISE-lint class.

The centrepiece is `TestMigration021ClosesTheReplaceBypass`. Every
refusal there is asserted as a DIFFERENTIAL against a version-20
database built in the same test: the identical `INSERT OR REPLACE`
statement is shown to SUCCEED at 20 and to be REFUSED at 21. A test
that merely showed the refusal at 21 would pass just as happily if the
bypass had never existed, and would therefore pin nothing about what
this migration changed.

Every bypass probe runs on a RAW `sqlite3.connect()` with
`recursive_triggers` left at SQLite's default (OFF). That is not an
artificial worst case -- it is the configuration of every connection
this codebase did not open (the sqlite3 CLI, a DB browser, any external
tool), and it is exactly the party these DB-level triggers exist to
resist. `db.connect()` sets the PRAGMA ON, which is why the pre-021
gap was invisible from inside this codebase.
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

# Golden hashes of migrations 001-020's SQL text -- copied VERBATIM from
# `test_storage_schema_migration_020.py`'s own pinned literals -- NEVER
# hand-typed -- proving migration 021 is purely additive and never
# mutates any prior migration script. This matters more here than in any
# previous migration test: from 019 onward the attestation ledger hashes
# each migration's own text, so mutating even a COMMENT inside an
# earlier `_MIGRATION_0NN` constant would make every existing database
# fail `verify_migration_attestation()`. Migration 014's and 019's
# inline comments overstate what their trigger pairs achieve (see
# migration 021's own comment); they are deliberately left byte-identical
# for exactly this reason, and the correction lives in module prose and
# in 021's text instead.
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
}

_MIGRATION_021_GOLDEN_SHA256 = (
    "f598e18e122b0288e703d4e742a3af1ae0647f34ea1f9ddd7943eff8501f4350"
)

# The four tables migration 021 hardens, and the name of the trigger it
# adds to each.
_GUARDED_TABLES: dict[str, str] = {
    "schema_migrations": "schema_migrations_no_reinsert_existing",
    "backtests": "backtests_no_reinsert_existing",
    "strategies": "strategies_no_reinsert_existing",
    "transition_log": "transition_log_no_reinsert_existing",
}


def _raw(path: Path, *, target_version: int) -> sqlite3.Connection:
    """A RAW connection migrated to `target_version`, with
    `recursive_triggers` deliberately left at SQLite's default (OFF).

    `db.connect()` is NOT used: it both migrates to `latest_version()`
    unconditionally (so it cannot produce a version-20 database) and
    turns `recursive_triggers` ON, which is precisely the setting that
    masked this bug. Every probe below needs the external-tool
    configuration, not this codebase's own.
    """
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=target_version)
    assert conn.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    """One row in each guarded table, inserted the way production does:
    a plain `INSERT INTO` that OMITS the `id`/rowid column."""
    conn.execute(
        "INSERT INTO strategies "
        "(strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
        "VALUES ('strat-a', 1, 777, 'EURUSD', 'H1', '2026-01-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO backtests "
        "(run_hash, strategy_id, strategy_version, magic_number, symbol, timeframe, "
        " ingested_at_utc, total_net_profit, gross_profit, gross_loss, total_trades) "
        "VALUES ('hash-a', 'strat-a', 1, 777, 'EURUSD', 'H1', "
        "        '2026-01-01T00:00:00Z', 17.2, 100.0, -82.8, 5)"
    )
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
        "INSERT INTO transition_log "
        "(campaign_id, from_state, to_state, reason, occurred_at_utc) "
        "VALUES (1, 'IDEA', 'GENERATED', 'generation:minted', '2026-01-01T00:00:00Z')"
    )
    conn.commit()


# The `INSERT OR REPLACE` statement that forges each table's write-once
# row, and the SELECT that reads back the field it forges. Each one
# re-inserts the EXISTING row's own identity with one field rewritten --
# which is what makes it a forgery rather than an ordinary insert.
_FORGERIES: dict[str, tuple[str, str, object]] = {
    "schema_migrations": (
        "INSERT OR REPLACE INTO schema_migrations "
        "(version, script_sha256, schema_sha256, applied_at_utc, source) "
        "SELECT version, 'FORGED', schema_sha256, applied_at_utc, source "
        "FROM schema_migrations WHERE version = 1",
        "SELECT script_sha256 FROM schema_migrations WHERE version = 1",
        "FORGED",
    ),
    "backtests": (
        "INSERT OR REPLACE INTO backtests "
        "(id, run_hash, strategy_id, strategy_version, magic_number, symbol, timeframe, "
        " ingested_at_utc, total_net_profit, gross_profit, gross_loss, total_trades) "
        "VALUES (1, 'hash-a', 'strat-a', 1, 777, 'EURUSD', 'H1', "
        "        '2026-01-01T00:00:00Z', 99999.0, 100.0, -82.8, 5)",
        "SELECT total_net_profit FROM backtests WHERE id = 1",
        99999.0,
    ),
    "strategies": (
        "INSERT OR REPLACE INTO strategies "
        "(id, strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
        "VALUES (1, 'strat-a', 1, 424242, 'EURUSD', 'H1', '2026-01-01T00:00:00Z')",
        "SELECT magic_number FROM strategies WHERE id = 1",
        424242,
    ),
    "transition_log": (
        "INSERT OR REPLACE INTO transition_log "
        "(id, campaign_id, from_state, to_state, reason, occurred_at_utc) "
        "VALUES (1, 1, 'IDEA', 'FORGED', 'generation:minted', '2026-01-01T00:00:00Z')",
        "SELECT to_state FROM transition_log WHERE id = 1",
        "FORGED",
    ),
}


class TestMigration021GoldenHashPin:
    @pytest.mark.parametrize("version", sorted(_PRIOR_GOLDENS))
    def test_prior_migration_scripts_are_byte_identical(self, version: int) -> None:
        text = dict(schema.MIGRATIONS)[version]
        assert hashlib.sha256(text.encode()).hexdigest() == _PRIOR_GOLDENS[version]

    def test_migration_021_script_is_pinned(self) -> None:
        text = dict(schema.MIGRATIONS)[21]
        assert hashlib.sha256(text.encode()).hexdigest() == _MIGRATION_021_GOLDEN_SHA256


class TestMigration021Additivity:
    @pytest.fixture()
    def conn(self, tmp_path: Path):
        connection = db.connect(tmp_path / "rtb.db")
        yield connection
        connection.close()

    def test_migrations_tuple_is_gapless_and_ordered_through_021(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:21] == list(range(1, 22))
        # The tail tripwire this test carried (`MIGRATIONS[-1][0] == 21`)
        # did its job: migration 022 (change
        # `storage-rowid-reinsert-guards`) could not be appended without
        # an explicit test edit. Per the same hand-off performed when 021
        # was appended, the exact-tail pin now moves to
        # `test_storage_schema_migration_022.py` and this assertion
        # becomes forward-compatible. Membership is still pinned exactly,
        # so 021 cannot silently vanish from the tuple.
        assert (21, schema._MIGRATION_021_WRITE_ONCE_REINSERT_GUARDS) in schema.MIGRATIONS
        assert schema.latest_version() >= 21

    def test_migration_021_adds_no_table_and_drops_none(
        self, conn: sqlite3.Connection
    ) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        # Identical to migration 020's own expected set -- 021 is
        # triggers-only.
        assert tables == {
            "strategies",
            "backtests",
            "deals",
            "baselines",
            "campaigns",
            "candidates",
            "candidate_causal_authorities",
            "oos_results",
            "oos_dispatch_owners",
            "transition_log",
            "monte_carlo_results",
            "walk_forward_results",
            "sensitivity_results",
            "approved_packages",
            "operator_jobs",
            "audit_results",
            "optimization_results",
            "campaign_robustness_configs",
            "strategy_designs",
            "schema_migrations",
            "campaign_tick_datasets",
            "campaign_true_walk_forward_configs",
            # Migration 025 added `candidate_backtests`: the in-sample
            # backtest of a candidate was UNATTRIBUTABLE, so this set
            # grows by one. An exact-set assertion is the right shape
            # here -- it is what makes a new table a decision rather
            # than a side effect.
            "candidate_backtests",
            # Migration 026 added `backtest_openings`: the account's opening
            # level and TIME were parsed and then dropped at ingest, so a
            # balance series read back from `deals` started one deal late.
            # Same exact-set reasoning as the note above.
            "backtest_openings",
            "monte_carlo_visualization_artifacts",
            "tester_execution_profiles",
            "execution_profile_fields",
            "execution_profile_supersessions",
            "terminal_profile_operations",
            "campaign_execution_profiles",
            "tester_execution_receipts",
            "optimization_trials",
            "professional_approval_evidence",
            "professional_stage_attempts",
            "causal_validation_results",
            "true_walk_forward_results",
            "research_requests",
            "research_request_checkpoints",
            "research_request_actions",
            "true_walk_forward_checkpoints",
            "generation_attempts",
            "generation_seeds",
            "generation_code_authorities",
            "successful_generations",
            "final_oos_owners",
            "final_oos_recoveries",
            "final_oos_bindings",
    "staged_optimization_plans",
    "staged_attempt_dispatches",
    "staged_attempt_claims",
    "staged_attempt_outcomes",
    "staged_attempt_recoveries",
    "staged_promotions",
    "staged_decisive_results",
        }

    @pytest.mark.parametrize(("table", "trigger"), sorted(_GUARDED_TABLES.items()))
    def test_each_guard_trigger_exists_and_is_before_insert(
        self, conn: sqlite3.Connection, table: str, trigger: str
    ) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name = ?",
            (trigger,),
        ).fetchone()
        assert row is not None, f"{trigger} missing"
        assert "BEFORE INSERT" in row[0]
        assert f"ON {table}" in row[0]

    def test_ledger_records_migration_021_as_executed(
        self, conn: sqlite3.Connection
    ) -> None:
        row = conn.execute(
            "SELECT script_sha256, source FROM schema_migrations WHERE version = 21"
        ).fetchone()
        assert row is not None
        assert row[0] == _MIGRATION_021_GOLDEN_SHA256
        assert row[1] == "executed"

    def test_attestation_still_verifies_after_021(self, conn: sqlite3.Connection) -> None:
        report = verify_migration_attestation(conn)
        assert report.verdict == "verified"
        # `>=`, not `==`: a fresh connection always migrates to
        # `latest_version()`, which keeps advancing as later migrations
        # are appended (022 added the rowid arm to the pre-existing
        # guards).
        assert report.schema_version >= 21

    def test_downgrade_below_21_is_rejected(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=20)

    def test_upgrade_from_a_version_20_database(self, tmp_path: Path) -> None:
        path = tmp_path / "v20.db"
        conn = _raw(path, target_version=20)
        assert schema.current_version(conn) == 20
        for trigger in _GUARDED_TABLES.values():
            assert (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name = ?",
                    (trigger,),
                ).fetchone()
                is None
            )
        schema.apply_migrations(conn, target_version=21)
        assert schema.current_version(conn) == 21
        for trigger in _GUARDED_TABLES.values():
            assert (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name = ?",
                    (trigger,),
                ).fetchone()
                is not None
            )
        conn.close()

    def test_raise_messages_are_single_string_literals(self) -> None:
        # Mirrors every prior migration's RAISE-lint: a `||`-concatenated
        # RAISE() argument is not portable to this project's SQLite floor
        # (>= 3.45). See migration 018's own comment.
        text = dict(schema.MIGRATIONS)[21]
        for match in re.finditer(r"RAISE\(ABORT,(.*?)\);", text, re.S):
            argument = match.group(1)
            assert "||" not in argument
            assert argument.count("'") == 2


class TestMigration021ClosesTheReplaceBypass:
    """The differential. Each test runs the SAME forging statement
    against a version-20 and a version-21 database, on raw connections
    with `recursive_triggers` OFF, and asserts it succeeded at 20 and is
    refused at 21."""

    @pytest.mark.parametrize("table", sorted(_FORGERIES))
    def test_forgery_succeeded_at_version_20(self, tmp_path: Path, table: str) -> None:
        conn = _raw(tmp_path / "v20.db", target_version=20)
        _seed(conn)
        forge, read_back, forged_value = _FORGERIES[table]
        before = conn.execute(read_back).fetchone()[0]
        row_count_before = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

        conn.execute(forge)
        conn.commit()

        assert conn.execute(read_back).fetchone()[0] == forged_value
        assert conn.execute(read_back).fetchone()[0] != before
        # The row was REPLACED in place, not appended -- which is what
        # made this a silent forgery rather than a visible extra row.
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == row_count_before
        conn.close()

    @pytest.mark.parametrize("table", sorted(_FORGERIES))
    def test_the_same_forgery_is_refused_at_version_21(
        self, tmp_path: Path, table: str
    ) -> None:
        conn = _raw(tmp_path / "v21.db", target_version=21)
        _seed(conn)
        forge, read_back, _forged_value = _FORGERIES[table]
        before = conn.execute(read_back).fetchone()[0]

        with pytest.raises(sqlite3.IntegrityError) as excinfo:
            conn.execute(forge)

        assert "already exists" in str(excinfo.value)
        conn.rollback()
        assert conn.execute(read_back).fetchone()[0] == before
        conn.close()

    @pytest.mark.parametrize(
        ("arm", "forge"),
        [
            # Conflicts ONLY on the rowid: a fresh strategy_id/version AND
            # a fresh magic_number, so every non-rowid arm of the guard is
            # false and only `id = NEW.id` can refuse it.
            (
                "rowid only",
                "INSERT OR REPLACE INTO strategies "
                "(id, strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
                "VALUES (1, 'strat-zzz', 9, 555555, 'EURUSD', 'H1', '2026-01-01T00:00:00Z')",
            ),
            # Conflicts ONLY on UNIQUE(strategy_id, version).
            (
                "strategy_id+version only",
                "INSERT OR REPLACE INTO strategies "
                "(id, strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
                "VALUES (9999, 'strat-a', 1, 555555, 'EURUSD', 'H1', '2026-01-01T00:00:00Z')",
            ),
            # Conflicts ONLY on UNIQUE(magic_number).
            (
                "magic_number only",
                "INSERT OR REPLACE INTO strategies "
                "(id, strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
                "VALUES (9999, 'strat-zzz', 9, 777, 'EURUSD', 'H1', '2026-01-01T00:00:00Z')",
            ),
        ],
    )
    def test_every_conflict_target_is_covered_independently(
        self, tmp_path: Path, arm: str, forge: str
    ) -> None:
        """A guard is only as complete as its conflict targets. `REPLACE`
        overwrites on ANY uniqueness conflict, so testing a forgery that
        trips several constraints at once would pass even if the guard
        covered only one of them. Each case here trips EXACTLY ONE arm,
        with every other arm deliberately fresh.

        This is not hypothetical bookkeeping: several BEFORE INSERT
        guards added by migrations 002-020 test only their domain key and
        omit the rowid arm, which leaves precisely the narrower bypass
        the first case below would catch. That residual is pre-existing
        and out of this change's scope (see the proposal's follow-up);
        these assertions pin that 021's OWN four triggers do not repeat
        it."""
        conn = _raw(tmp_path / "v21.db", target_version=21)
        _seed(conn)
        identity = "SELECT strategy_id, version, magic_number FROM strategies"
        before = conn.execute(identity).fetchall()

        with pytest.raises(sqlite3.IntegrityError) as excinfo:
            conn.execute(forge)

        assert "already exists" in str(excinfo.value), arm
        conn.rollback()
        assert conn.execute(identity).fetchall() == before
        conn.close()

    @pytest.mark.parametrize(
        ("arm", "identity"),
        [
            # UNIQUE(run_hash) alone: a rowid that exists in no row.
            ("run_hash only", "9999, 'hash-a'"),
            # Rowid alone: a run_hash that exists in no row. Without this
            # case, deleting the `id = NEW.id` arm from
            # `backtests_no_reinsert_existing` would pass every
            # behavioural assertion in this file -- the `_FORGERIES`
            # probe trips BOTH arms at once, so it cannot tell them
            # apart, and `run_hash only` above pins the other one.
            ("rowid only", "1, 'hash-fresh'"),
        ],
    )
    def test_backtests_arms_are_covered_independently(
        self, tmp_path: Path, arm: str, identity: str
    ) -> None:
        conn = _raw(tmp_path / "v21.db", target_version=21)
        _seed(conn)
        with pytest.raises(sqlite3.IntegrityError) as excinfo:
            conn.execute(
                "INSERT OR REPLACE INTO backtests "
                "(id, run_hash, strategy_id, strategy_version, magic_number, symbol, timeframe, "
                " ingested_at_utc, total_net_profit, gross_profit, gross_loss, total_trades) "
                f"VALUES ({identity}, 'strat-a', 1, 777, 'EURUSD', 'H1', "
                "        '2026-01-01T00:00:00Z', 99999.0, 100.0, -82.8, 5)"
            )
        assert "already exists" in str(excinfo.value), arm
        conn.rollback()
        profit = conn.execute("SELECT total_net_profit FROM backtests WHERE id = 1").fetchone()
        assert profit[0] == 17.2
        conn.close()

    def test_the_update_and_delete_halves_are_unchanged(self, tmp_path: Path) -> None:
        """021 adds a third guard; it must not weaken the two that were
        already there."""
        conn = _raw(tmp_path / "v21.db", target_version=21)
        _seed(conn)
        for table in ("schema_migrations", "backtests", "strategies", "transition_log"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"UPDATE {table} SET rowid = rowid")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"DELETE FROM {table}")
            conn.rollback()
        conn.close()


class TestMigration021BreaksNoLegitimateWrite:
    """The other half of a guard's contract: it must refuse only what it
    means to. Every insert below is the shape production actually uses --
    a plain `INSERT INTO` that omits the rowid -- so `NEW.id` is NULL and
    the `id = NEW.id` arm can never match."""

    def test_production_shaped_inserts_all_succeed(self, tmp_path: Path) -> None:
        conn = _raw(tmp_path / "v21.db", target_version=21)
        _seed(conn)  # raises if any guarded insert is wrongly refused

        # And a SECOND, distinct row in each table still inserts freely:
        # append-only must stay append-ABLE.
        conn.execute(
            "INSERT INTO strategies "
            "(strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
            "VALUES ('strat-b', 1, 888, 'EURUSD', 'H1', '2026-01-02T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO backtests "
            "(run_hash, strategy_id, strategy_version, magic_number, symbol, timeframe, "
            " ingested_at_utc, total_net_profit, gross_profit, gross_loss, total_trades) "
            "VALUES ('hash-b', 'strat-b', 1, 888, 'EURUSD', 'H1', "
            "        '2026-01-02T00:00:00Z', 3.5, 10.0, -6.5, 2)"
        )
        conn.execute(
            "INSERT INTO transition_log "
            "(campaign_id, from_state, to_state, reason, occurred_at_utc) "
            "VALUES (1, 'GENERATED', 'COMPILED', 'compile:ok', '2026-01-02T00:00:00Z')"
        )
        conn.commit()

        assert conn.execute("SELECT count(*) FROM strategies").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM backtests").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM transition_log").fetchone()[0] == 2
        conn.close()

    @pytest.mark.parametrize(
        ("table", "duplicate"),
        [
            (
                "backtests",
                "INSERT INTO backtests "
                "(run_hash, strategy_id, strategy_version, magic_number, symbol, timeframe, "
                " ingested_at_utc, total_net_profit, gross_profit, gross_loss, total_trades) "
                "VALUES ('hash-a', 'strat-a', 1, 777, 'EURUSD', 'H1', "
                "        '2026-01-01T00:00:00Z', 1.0, 1.0, 0.0, 1)",
            ),
            (
                "strategies",
                "INSERT INTO strategies "
                "(strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
                "VALUES ('strat-a', 1, 999, 'EURUSD', 'H1', '2026-01-01T00:00:00Z')",
            ),
        ],
    )
    def test_a_duplicate_plain_insert_still_raises_integrity_error(
        self, tmp_path: Path, table: str, duplicate: str
    ) -> None:
        """These duplicates were ALREADY refused before 021, by the
        tables' own UNIQUE constraints. The guard changes WHICH error
        text a duplicate produces, never WHETHER one is raised -- so
        `StrategyRepository.register`'s race-recovery branch, which
        re-reads to classify instead of matching on the message text,
        is unaffected. (Cited by symbol: there is no `RegisterStrategy`
        anywhere in this codebase, and a line number here would rot as
        the file grows.)"""
        conn = _raw(tmp_path / "v21.db", target_version=21)
        _seed(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(duplicate)
        conn.rollback()
        conn.close()

    def test_the_strategies_repository_still_types_its_race_recovery(
        self, tmp_path: Path
    ) -> None:
        """End-to-end proof of the paragraph above, through the real
        repository rather than raw SQL."""
        from rtb.storage.errors import DuplicateMagicNumberError, DuplicateStrategyVersionError
        from rtb.storage.repositories import StrategyRepository

        conn = db.connect(tmp_path / "rtb.db")
        repo = StrategyRepository(conn)
        common = {"symbol": "EURUSD", "timeframe": "H1", "created_at_utc": "2026-01-01T00:00:00Z"}
        repo.register(strategy_id="strat-a", version=1, magic_number=777, **common)

        with pytest.raises(DuplicateStrategyVersionError):
            repo.register(strategy_id="strat-a", version=1, magic_number=778, **common)
        with pytest.raises(DuplicateMagicNumberError):
            repo.register(strategy_id="strat-b", version=1, magic_number=777, **common)
        conn.close()


class TestMigration021ScopeIsDocumentedNotAccidental:
    """`deals` and `baselines` carried no triggers at all and had never
    declared themselves write-once. 021 deliberately left them alone:
    constraining them is a new mutability policy, not the repair of a
    guarantee the schema already makes. This test states that as an
    intentional boundary so the gap reads as a decision rather than an
    oversight -- and so that deciding otherwise later has to edit a test
    that says so.

    It worked as designed. `deals` was decided in the affirmative and is
    append-only from migration 023 (change `storage-deals-append-only`),
    on evidence 021 did not have in front of it: every System-B audit
    RECOMPUTES its baseline analytics from those rows
    (`compare_run_to_active_baseline()` over
    `DealRepository.list_for_backtest()`), so one altered deal moves the
    reference every future verdict is measured against. That table's pin
    moves to `test_storage_schema_migration_023.py`, which asserts the
    triggers positively.

    `baselines` was decided next, and constrained by migration 024
    (change `storage-baselines-column-scoped-guard`). Its exclusion was
    never "it is safe" -- it carries the same exposure one hop up, since
    the active row decides WHICH backtest gets recomputed and
    `compute_audit_hash()` reads `Baseline.backtest_id` from it. What
    excluded it was the SHAPE: `BaselineRepository.approve()`
    legitimately runs `UPDATE baselines SET approved = 0`, so an
    append-only rule would have refused a sanctioned write. Measuring
    the legitimate surface settled it -- across production AND tests
    there is exactly ONE `UPDATE baselines` and ZERO deletes, so the
    whole surface is a single transition and a rule permitting exactly
    that is expressible. Its pin lives in
    `test_storage_schema_migration_024.py`.

    BOTH decisions are now made, so this class no longer pins an open
    question. What remains is the record: it asserts the two tables are
    constrained, so reverting either surfaces HERE, where the reasoning
    that led to each is written down -- rather than only in the
    migration test, which would say what was done but not why the
    earlier scope excluded it.
    """

    @pytest.mark.parametrize("table", ["deals", "baselines"])
    def test_the_deferred_tables_were_both_decided_and_constrained(
        self, tmp_path: Path, table: str
    ) -> None:
        conn = db.connect(tmp_path / "rtb.db")
        try:
            triggers = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='trigger' AND tbl_name = ?",
                    (table,),
                )
            ]
            assert triggers, (
                f"{table!r} carries no triggers. 021 deliberately deferred it "
                "and 023/024 decided it; an empty set here means that decision "
                "was reverted -- re-read this class's docstring before "
                "'fixing' this assertion."
            )
        finally:
            conn.close()
