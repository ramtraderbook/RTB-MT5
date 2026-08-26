"""Migration 028 repairs every vulnerable live rowid reinsert guard."""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from rtb.storage import schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.errors import MigrationLedgerMismatchError, UnsupportedMigrationShapeError
from rtb.storage.rowid_audit import audit_non_positive_rowids

_KNOWN_VULNERABLE = {
    "backtests",
    "campaign_robustness_configs",
    "campaign_tick_datasets",
    "campaigns",
    "deals",
    "strategies",
    "transition_log",
}
_GOLDEN_SHA256 = "167194f168b193a363d716b81990ea17e4541ae44dd09074cf654b48edbf9f00"
_SCHEMA_028_SHA256 = "0e733a2a409e3de5fe52d07bf7cf46d9ed09fe91f62497fb452d17bcc15e8312"
_MIGRATION_029_SHA256 = "683e3c56418b4db26997124e8f99c2f6d21a0f946c48489c3f51e891f2c62d24"


def _seed_deal_parent(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('s', 1, 1, 'EURUSD', 'H1', 'x')"
    )
    conn.execute(
        "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, "
        "symbol, timeframe, ingested_at_utc, total_net_profit, gross_profit, "
        "gross_loss, total_trades) VALUES "
        "('h', 's', 1, 1, 'EURUSD', 'H1', 'x', 1, 1, 0, 1)"
    )


def _insert_deal(conn: sqlite3.Connection, *, rowid: int | None, seq: int) -> None:
    columns = (
        "backtest_id, seq, time_utc, deal_ticket, symbol, type, volume, price, "
        "commission, swap, profit"
    )
    values: tuple[object, ...] = (1, seq, f"2024-01-{seq + 1:02d}", 100 + seq)
    if rowid is not None:
        columns = f"id, {columns}"
        values = (rowid, *values)
    conn.execute(
        f"INSERT INTO deals ({columns}) VALUES "
        f"({','.join('?' for _ in values)}, 'EURUSD', 'buy', 0.1, 1.1, 0, 0, 1)",
        values,
    )


def test_fresh_replay_repairs_every_derived_vulnerable_guard() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)

    report = audit_non_positive_rowids(conn)

    assert schema.current_version(conn) == schema.latest_version()
    assert report.checked == ("final_oos_owners", "oos_dispatch_owners")
    assert _KNOWN_VULNERABLE <= set(report.immune)
    assert verify_migration_attestation(conn).verdict == "verified"
    ledger = conn.execute(
        "SELECT script_sha256, schema_sha256, source FROM schema_migrations "
        "WHERE version = 28"
    ).fetchone()
    assert ledger == (
        _GOLDEN_SHA256,
        _SCHEMA_028_SHA256,
        "executed",
    )


def test_migration_028_recipe_hash_is_pinned() -> None:
    assert (
        schema._script_sha256(schema._MIGRATION_028_REPAIR_NON_POSITIVE_ROWID_GUARDS)
        == _GOLDEN_SHA256
    )


def test_migration_029_recipe_hash_is_pinned() -> None:
    assert (
        schema._script_sha256(schema._MIGRATION_029_COMPLETE_GUARDED_IDENTITIES)
        == _MIGRATION_029_SHA256
    )


def test_v26_upgrade_runs_context_migration_then_guard_repair() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=26)

    schema.apply_migrations(conn)

    assert schema.current_version(conn) == schema.latest_version()
    columns = {row[1] for row in conn.execute("PRAGMA table_info(candidate_backtests)")}
    assert {"inputs_json", "evaluation_from_utc", "evaluation_to_utc"} <= columns
    assert audit_non_positive_rowids(conn).checked == (
        "final_oos_owners", "oos_dispatch_owners"
    )
    assert verify_migration_attestation(conn).verdict == "verified"


@pytest.mark.parametrize("planted_rowid", [-1, 0])
def test_planted_non_positive_rowid_cannot_deny_a_legitimate_insert(
    planted_rowid: int,
) -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=27)
    _seed_deal_parent(conn)
    _insert_deal(conn, rowid=planted_rowid, seq=1)
    conn.commit()

    schema.apply_migrations(conn)
    _insert_deal(conn, rowid=None, seq=2)

    assert conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 2


def test_derived_repair_preserves_the_unique_identity_arm() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)
    conn.execute(
        "INSERT INTO strategies (id, strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES (-1, 'planted', 1, 1, 'X', 'H1', 'x')"
    )
    conn.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('legitimate', 1, 2, 'X', 'H1', 'x')"
    )

    with pytest.raises(sqlite3.IntegrityError, match="already exists"):
        conn.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
            "timeframe, created_at_utc) VALUES "
            "('legitimate', 1, 3, 'X', 'H1', 'x')"
        )


def test_missing_unique_identity_arm_is_derived_and_repaired_before_attestation() -> None:
    """A guard covering only the rowid must not attest as complete."""
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=18)
    conn.executescript(
        """
        CREATE TABLE incomplete_guard (
            id INTEGER PRIMARY KEY,
            code TEXT NOT NULL UNIQUE
        );
        CREATE TRIGGER incomplete_guard_no_reinsert_existing
        BEFORE INSERT ON incomplete_guard
        WHEN EXISTS (
            SELECT 1 FROM incomplete_guard WHERE id = NEW.id
        )
        BEGIN
            SELECT RAISE(ABORT, 'incomplete_guard identity already exists');
        END;
        """
    )
    conn.commit()
    schema.apply_migrations(conn, target_version=28, adopt_mismatched_schema=True)

    schema.apply_migrations(conn)

    assert schema.current_version(conn) == schema.latest_version()
    assert conn.execute(
        "SELECT COUNT(*) FROM schema_migrations WHERE version = 29"
    ).fetchone()[0] == 1
    trigger_sql = "\n".join(
        row[0]
        for row in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND tbl_name = 'incomplete_guard' ORDER BY name"
        )
    )
    assert '"code" = NEW."code"' in trigger_sql
    assert verify_migration_attestation(conn).verdict == "verified-blessed-genesis"

    conn.execute("INSERT INTO incomplete_guard (code) VALUES ('same')")
    with pytest.raises(sqlite3.IntegrityError, match="identity already exists"):
        conn.execute("INSERT OR REPLACE INTO incomplete_guard (code) VALUES ('same')")


def test_missing_primary_identity_arm_is_added_with_nonpositive_qualification() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=18)
    conn.executescript(
        """
        CREATE TABLE missing_primary (
            id INTEGER PRIMARY KEY,
            code TEXT NOT NULL UNIQUE
        );
        CREATE TRIGGER missing_primary_code_guard
        BEFORE INSERT ON missing_primary
        WHEN EXISTS (SELECT 1 FROM missing_primary WHERE code = NEW.code)
        BEGIN SELECT RAISE(ABORT, 'guarded identity already exists'); END;
        """
    )
    conn.commit()
    schema.apply_migrations(conn, target_version=19, adopt_mismatched_schema=True)

    schema.apply_migrations(conn)

    trigger_sql = "\n".join(
        row[0]
        for row in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND tbl_name = 'missing_primary' ORDER BY name"
        )
    )
    assert 'NEW."id" > 0' in trigger_sql
    conn.execute("INSERT INTO missing_primary (id, code) VALUES (-1, 'planted')")
    conn.execute("INSERT INTO missing_primary (code) VALUES ('legitimate')")


def test_missing_partial_unique_guard_preserves_its_predicate() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=18)
    conn.executescript(
        """
        CREATE TABLE partial_guard (
            id INTEGER PRIMARY KEY,
            code TEXT NOT NULL,
            active INTEGER NOT NULL
        );
        CREATE UNIQUE INDEX partial_guard_code_active
        ON partial_guard(code) WHERE active = 1;
        CREATE TRIGGER partial_guard_id_guard
        BEFORE INSERT ON partial_guard
        WHEN EXISTS (SELECT 1 FROM partial_guard WHERE id = NEW.id)
        BEGIN SELECT RAISE(ABORT, 'guarded identity already exists'); END;
        """
    )
    conn.commit()
    schema.apply_migrations(conn, target_version=19, adopt_mismatched_schema=True)

    schema.apply_migrations(conn)

    conn.execute("INSERT INTO partial_guard (code, active) VALUES ('same', 1)")
    conn.execute("INSERT INTO partial_guard (code, active) VALUES ('same', 0)")
    conn.execute("INSERT INTO partial_guard (code, active) VALUES ('same', 0)")
    with pytest.raises(sqlite3.IntegrityError, match="identity already exists"):
        conn.execute(
            "INSERT OR REPLACE INTO partial_guard (code, active) VALUES ('same', 1)"
        )


def test_unrepairable_unique_expression_refuses_before_schema_or_ledger_mutation() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=18)
    conn.executescript(
        """
        CREATE TABLE expression_guard (id INTEGER PRIMARY KEY, code TEXT NOT NULL);
        CREATE UNIQUE INDEX expression_guard_code_unique
        ON expression_guard(lower(code));
        CREATE TRIGGER expression_guard_no_reinsert_existing
        BEFORE INSERT ON expression_guard
        WHEN EXISTS (SELECT 1 FROM expression_guard WHERE id = NEW.id)
        BEGIN SELECT RAISE(ABORT, 'guarded identity already exists'); END;
        """
    )
    conn.commit()
    schema.apply_migrations(conn, target_version=28, adopt_mismatched_schema=True)
    before_hash = schema._canonical_schema_sha256(conn)

    with pytest.raises(
        UnsupportedMigrationShapeError,
        match="UNIQUE expression identity cannot be derived safely",
    ):
        schema.apply_migrations(conn)

    assert schema.current_version(conn) == 28
    assert schema._canonical_schema_sha256(conn) == before_hash
    assert conn.execute(
        "SELECT COUNT(*) FROM schema_migrations WHERE version = 29"
    ).fetchone()[0] == 0


def test_attestation_refuses_a_post_029_missing_unique_arm_explicitly() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)
    conn.executescript(
        """
        CREATE TABLE late_incomplete_guard (
            id INTEGER PRIMARY KEY,
            code TEXT NOT NULL UNIQUE
        );
        CREATE TRIGGER late_incomplete_guard_no_reinsert_existing
        BEFORE INSERT ON late_incomplete_guard
        WHEN EXISTS (SELECT 1 FROM late_incomplete_guard WHERE id = NEW.id)
        BEGIN SELECT RAISE(ABORT, 'identity already exists'); END;
        """
    )

    with pytest.raises(
        MigrationLedgerMismatchError,
        match="does not cover every guarded INTEGER PRIMARY KEY and UNIQUE identity",
    ):
        verify_migration_attestation(conn)


def test_blessed_live_deviation_is_derived_repaired_and_attested() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=18)
    conn.executescript(
        """
        CREATE TABLE blessed_guard (id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE);
        CREATE TRIGGER blessed_guard_no_reinsert_existing
        BEFORE INSERT ON blessed_guard
        WHEN EXISTS (
            SELECT 1 FROM blessed_guard
            WHERE id = NEW.id OR code = NEW.code
        )
        BEGIN SELECT RAISE(ABORT, 'blessed_guard identity already exists'); END;
        """
    )
    schema.apply_migrations(conn, target_version=19, adopt_mismatched_schema=True)

    schema.apply_migrations(conn)

    report = audit_non_positive_rowids(conn)
    assert "blessed_guard" in report.immune
    assert "blessed_guard" not in report.checked
    assert verify_migration_attestation(conn).verdict == "verified-blessed-genesis"


def test_migration_028_failure_restores_schema_ledger_and_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=27)
    before_hash = schema._canonical_schema_sha256(conn)
    original = schema._ledger_insert_sql

    def broken_ledger_insert_sql(**kwargs: Any) -> str:
        if kwargs["version"] == 28:
            return "SELECT * FROM migration_028_forced_failure;"
        return original(**kwargs)

    monkeypatch.setattr(schema, "_ledger_insert_sql", broken_ledger_insert_sql)

    with pytest.raises(sqlite3.OperationalError, match="migration_028_forced_failure"):
        schema.apply_migrations(conn)

    assert schema.current_version(conn) == 27
    assert schema._canonical_schema_sha256(conn) == before_hash
    assert conn.execute(
        "SELECT COUNT(*) FROM schema_migrations WHERE version = 28"
    ).fetchone()[0] == 0


def test_post_028_trigger_tamper_is_detected() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)
    conn.execute("DROP TRIGGER deals_no_reinsert_existing")

    with pytest.raises(MigrationLedgerMismatchError, match="live schema canonical hash"):
        verify_migration_attestation(conn)
