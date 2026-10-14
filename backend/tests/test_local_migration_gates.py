from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.native_report import parse_report_bytes
from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import (
    _MIGRATION_091_BACKTEST_SNAPSHOTS,
    _MIGRATION_092_SNAPSHOT_CANDIDATE_IDENTITY,
    _canonical_schema_sha256,
    _script_sha256,
    apply_migrations,
    current_version,
    latest_version,
)
from tests.test_api_final_results import _campaign, _candidate, _final_backtest
from tests.test_backtest_snapshot import deal, raw_report

_SUPPORTED_STARTING_VERSIONS = tuple(
    dict.fromkeys((0, 30, 32, latest_version() - 1))
)


@pytest.mark.parametrize("starting_version", _SUPPORTED_STARTING_VERSIONS)
def test_supported_schema_migrates_to_attested_latest(starting_version: int) -> None:
    conn = sqlite3.connect(":memory:")
    if starting_version:
        apply_migrations(conn, target_version=starting_version)

    apply_migrations(conn)

    assert current_version(conn) == latest_version()
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert verify_migration_attestation(conn).verdict == "verified"
    assert audit_non_positive_rowids(conn).verdict == "clean"


def _initialize_with_cli(path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join((str(root / "backend" / "src"), str(root / "backend")))
    }
    result = subprocess.run(
        [sys.executable, "-m", "rtb.api", "--db", str(path), "--init-db"],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _attested_schema_hash(path: Path) -> str:
    conn = db.connect(path)
    try:
        assert current_version(conn) == latest_version()
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert verify_migration_attestation(conn).verdict == "verified"
        assert audit_non_positive_rowids(conn).verdict == "clean"
        return _canonical_schema_sha256(conn)
    finally:
        conn.close()


def test_migration_081_upgrade_attests_mission_binding_reinsert_guards() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=80)
        apply_migrations(conn)
        assert current_version(conn) == latest_version()
        assert verify_migration_attestation(conn).verdict == "verified"
        assert {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' "
                "AND name IN ('unattended_mission_campaign_bindings_no_reinsert', "
                "'unattended_mission_drive_bindings_no_reinsert')"
            )
        } == {
            "unattended_mission_campaign_bindings_no_reinsert",
            "unattended_mission_drive_bindings_no_reinsert",
        }
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=81"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=82"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=84"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=85"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=86"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=87"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=88"
        ).fetchone() == ("executed",)
        assert conn.execute(
            f"SELECT source FROM schema_migrations WHERE version={latest_version()}"
        ).fetchone() == ("executed",)
    finally:
        conn.close()


def test_clean_database_matches_previous_version_upgrade(tmp_path: Path) -> None:
    """Every new migration must prove both bootstrap and upgrade replay."""
    fresh_path = tmp_path / "fresh.db"
    previous_path = tmp_path / "previous.db"

    previous = sqlite3.connect(previous_path)
    try:
        apply_migrations(previous, target_version=latest_version() - 1)
    finally:
        previous.close()

    _initialize_with_cli(fresh_path)
    _initialize_with_cli(previous_path)

    assert _attested_schema_hash(fresh_path) == _attested_schema_hash(previous_path)


# --------------------------------------------------------------------------- #
# Migration 092: the retained-extension identity gains the CANDIDATE
# --------------------------------------------------------------------------- #

_HEX64 = "0123456789abcdef" * 4
_SNAPSHOT_COLUMNS = (
    "id,backtest_id,candidate_id,run_identity,stage,attempt_identity,role,schema_version,"
    "calculation_version,rich_calculation_version,report_sha256,snapshot_content_sha256,"
    "rich_content_sha256,raw_report,evidence_locator,snapshot_json,rich_json,"
    "snapshot_created_at_utc,recorded_at_utc"
)
_PAYLOAD_ROW_MISMATCH = "retained_snapshot_payload_disagrees_with_its_persisted_row"
_MALFORMED = "persisted_snapshot_payload_is_malformed"
# THE ACTUAL HASHES OF THIS CANDIDATE, pinned as literals so a later edit to either
# migration constant or to the schema cannot pass unnoticed.
_SCRIPT_SHA256_091 = "ec0c80d54f714bf4709e449b0580e324b1c7add20c3f4b9f076abc98d235381d"
_SCRIPT_SHA256_092 = "c685636fe3bad767d972974e13d0dfa0f8f15863997dd1f1060be8a4aef120e8"
_CANONICAL_SCHEMA_SHA256_LATEST = (
    "c01bbc0cf74755ba9bcc526512c23ae1861de51294c075ea1d81ed1f12876450"
)


def _application_tables(conn: sqlite3.Connection) -> tuple[str, ...]:
    """Every APPLICATION table, DERIVED from the catalog rather than listed here.

    A table added by any migration is therefore covered automatically, and a table
    that vanished would change this set instead of being missed. The only excluded
    class is SQLite's own `sqlite_%` namespace: `sqlite_sequence` is the internal
    AUTOINCREMENT counter (present only when a table asks for AUTOINCREMENT) and
    `sqlite_stat*` are its own planner statistics -- catalog bookkeeping, not
    application data this migration may touch.
    """
    return tuple(sorted(
        str(row[0]) for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    ))


def _table_columns(conn: sqlite3.Connection, table: str) -> tuple[tuple, ...]:
    """`table`'s declared columns, exactly as the live schema reports them."""
    return tuple(conn.execute(f'PRAGMA table_info("{table}")'))


def _table_rows(conn: sqlite3.Connection, table: str) -> tuple[tuple, ...]:
    """`table`'s COMPLETE typed rows, in rowid order (stable for unmodified rows).

    `SELECT *` returns each column with its own Python type -- ints, floats, text and
    BLOBs -- so comparing these tuples compares every value, byte for byte, instead of
    a count that could hide a rewrite.
    """
    return tuple(conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid'))


def _database_snapshot(conn: sqlite3.Connection) -> dict[str, object]:
    """Every application table's column metadata and complete rows, plus the set."""
    tables = _application_tables(conn)
    return {
        "tables": tables,
        "columns": {table: _table_columns(conn, table) for table in tables},
        "rows": {table: _table_rows(conn, table) for table in tables},
    }


def _assert_application_data_unchanged(
    before: dict[str, object], after: dict[str, object], *, ledger_only: bool = False,
) -> None:
    """Assert the upgrade changed NO application data except the ledger's own append.

    Table set, column metadata and every complete row are compared. `schema_migrations`
    is the single expected difference (the new 092 row); with `ledger_only` the caller
    asserts that row itself.
    """
    assert after["tables"] == before["tables"], (before["tables"], after["tables"])
    assert after["columns"] == before["columns"]
    before_rows = before["rows"]
    after_rows = after["rows"]
    assert isinstance(before_rows, dict) and isinstance(after_rows, dict)
    for table in before["tables"]:
        if ledger_only and table == "schema_migrations":
            continue
        assert after_rows[table] == before_rows[table], table


def _write_proof_json(tmp_path: Path, **payload: object) -> Path:
    """Write this run's migration proof INSIDE the test's own temporary directory.

    That location is the only one such an artifact may have: a pytest `tmp_path` under
    the harness's own basetemp (never a repository path, never a hard-coded production
    location). The path is printed so an independent verifier can read the same bytes
    back, and the file name is unique to this label's run.
    """
    target = tmp_path / "migration-092-proof.json"
    target.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(f"migration 092 proof artifact: {target}")
    return target


def _seed_retained_extension(
    conn: sqlite3.Connection, *, backtest_id: int, candidate: str, sid: int, blob: bytes,
    stage: str = "in-sample", role: str = "initial_is",
) -> None:
    """One retained-extension row, inserted directly on a PRE-092 schema.

    The current writer's candidate-scoped identity does not exist on a v91 database,
    so the row is written with the table's own sanctioned INSERT shape (every column
    still satisfies the migration's constraints) and committed, because
    `apply_migrations()` refuses to hash its result while a transaction is open.
    """
    conn.execute(
        f"INSERT INTO backtest_snapshots ({_SNAPSHOT_COLUMNS}) VALUES "
        "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, backtest_id, candidate, _HEX64, stage, "", role, 1,
         "backtest-snapshot-v1", "backtest-rich-v1", _HEX64, _HEX64, _HEX64, blob,
         "fixture:retained-native-report", '{"snapshot": 1}', '{"rich": 1}',
         "2026-09-30T12:00:00Z", "2026-09-30T12:00:00Z"),
    )
    conn.commit()


def _v91_with_retained_evidence(path: Path) -> tuple[sqlite3.Connection, int, str]:
    """A NON-EMPTY v91 database with real rows in MANY application tables.

    The run, its stage association and its deals are created through the real
    repository/services, so `backtest_id` references a real `backtests` row, the
    `candidate_backtests` link exists and `PRAGMA foreign_key_check` is meaningful.
    The connection is opened in AUTOCOMMIT mode, matching the sanctioned
    `db.connect()` mode, because `apply_migrations()` refuses to hash its result while
    a transaction is open.
    """
    from rtb.storage.campaigns import CandidateBacktestRepository
    from rtb.storage.repositories import StrategyRepository

    conn = sqlite3.connect(path)
    conn.isolation_level = None
    apply_migrations(conn, target_version=91)
    assert current_version(conn) == 91
    strategy = StrategyRepository(conn).register(
        strategy_id="strategy-092", version=1, magic_number=920_001, symbol="EURUSD",
        timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
    )
    campaign = _campaign(conn, "migration092")
    candidate = _candidate(conn, campaign.id, "migration092",
                           lineage_strategy_id=strategy.strategy_id)
    backtest_id = _final_backtest(
        conn, strategy_id=strategy.strategy_id, strategy_version=1, symbol="EURUSD",
        timeframe="H1", total_net_profit=25.0, max_drawdown=5.0,
        max_drawdown_percent=2.5, profit_factor=1.5, total_trades=2,
    )
    CandidateBacktestRepository(conn).record(
        candidate_id=candidate.id, stage="in-sample", backtest_id=backtest_id,
        recorded_at_utc="2026-09-30T12:00:00Z",
    )
    # A real ingested run with DEAL rows, so the biggest legacy evidence table is not
    # empty when its complete rows are compared across the upgrade.
    ingesting = StrategyBinding(strategy.strategy_id, 1, 920_001, "EURUSD", "H1")
    ingest_report(
        conn, parse_report_bytes(raw_report((deal(2, "in"), deal(3, "out")))),
        ingesting, ingested_at_utc="2026-09-30T13:00:00Z",
    )
    _seed_retained_extension(
        conn, backtest_id=backtest_id, candidate=candidate.candidate_id, sid=1,
        blob=b"retained-native-report-bytes-1",
    )
    _seed_retained_extension(
        conn, backtest_id=backtest_id, candidate=candidate.candidate_id, sid=2,
        blob=b"retained-native-report-bytes-2", stage="winner-revalidation",
        role="selected_is",
    )
    return conn, backtest_id, candidate.candidate_id


def test_migration_092_upgrades_a_nonempty_91_database_without_touching_its_rows(
    tmp_path: Path,
) -> None:
    """The upgrade changes the IDENTITY and nothing else: every row, byte for byte.

    A table-level UNIQUE cannot be dropped (it lives in an implicit autoindex), so 092
    rebuilds the table. This proves the rebuild is a pure identity change by comparing
    EVERY application table's column metadata and COMPLETE typed rows -- ids, text,
    floats, raw BLOBs, JSON and timestamps -- plus the ENTIRE pre-existing ledger, and
    by asserting that the only new row in the whole database is 092's own ledger row.
    The catalog/DDL change is reported as DDL evidence, separately from row data.
    """
    path = tmp_path / "upgrade-092.db"
    conn, backtest_id, candidate_id = _v91_with_retained_evidence(path)
    try:
        before = _database_snapshot(conn)
        ledger_before = _table_rows(conn, "schema_migrations")
        schema_before = _canonical_schema_sha256(conn)
        ddl_before = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='backtest_snapshots'"
        ).fetchone()[0]
        # The seeded database is genuinely NON-EMPTY in more than the ledger: prove it,
        # so an "unchanged" comparison cannot be satisfied by empty tables.
        rows_before = before["rows"]
        assert isinstance(rows_before, dict)
        for table in ("backtests", "deals", "candidates", "campaigns", "strategies",
                      "candidate_backtests", "backtest_snapshots"):
            assert rows_before[table], table
        # BEFORE 092 the identity has no candidate column, so a SECOND candidate cannot
        # retain its own extension for this run/stage/attempt/role. Observed defect.
        with pytest.raises(sqlite3.Error):
            _seed_retained_extension(
                conn, backtest_id=backtest_id, candidate="another-candidate", sid=3,
                blob=b"second-candidate-bytes",
            )
        assert len(rows_before["backtest_snapshots"]) == 2

        apply_migrations(conn, target_version=92)
        after = _database_snapshot(conn)
        ledger_after = after["rows"]["schema_migrations"]

        assert current_version(conn) == 92
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert verify_migration_attestation(conn).verdict == "verified"
        assert audit_non_positive_rowids(conn).verdict == "clean"
        # (1) Table set, column metadata and every complete row of every application
        #     table are identical, the ledger's own append aside.
        _assert_application_data_unchanged(before, after, ledger_only=True)
        # (2) The ENTIRE pre-existing ledger is unchanged, row for row, and exactly ONE
        #     row was appended: 092's own, with its pinned script hash and the actual
        #     canonical schema hash of the upgraded database.
        assert ledger_after[:len(ledger_before)] == ledger_before
        appended = ledger_after[len(ledger_before):]
        assert [row[0] for row in appended] == [92]
        assert appended[0][1] == _SCRIPT_SHA256_092
        assert appended[0][2] == _canonical_schema_sha256(conn)
        assert appended[0][2] == _CANONICAL_SCHEMA_SHA256_LATEST
        assert appended[0][3].endswith("Z") and appended[0][4] == "executed"
        assert _script_sha256(_MIGRATION_091_BACKTEST_SNAPSHOTS) == _SCRIPT_SHA256_091
        assert _script_sha256(_MIGRATION_092_SNAPSHOT_CANDIDATE_IDENTITY) == _SCRIPT_SHA256_092
        assert schema_before != _canonical_schema_sha256(conn)  # DDL evidence, not rows
        ddl_after = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='backtest_snapshots'"
        ).fetchone()[0]
        assert ddl_after != ddl_before
        # (3) The identity now includes the candidate...
        unique = [row for row in conn.execute("PRAGMA index_list(backtest_snapshots)") if row[2]]
        assert len(unique) == 1
        assert [row[2] for row in conn.execute(
            f'PRAGMA index_info("{unique[0][1]}")'
        )] == [
            "candidate_id", "backtest_id", "stage", "attempt_identity", "role",
            "schema_version", "calculation_version", "rich_calculation_version",
        ]
        # ...and the SECOND candidate can now retain its own evidence on the run.
        _seed_retained_extension(
            conn, backtest_id=backtest_id, candidate="another-candidate", sid=3,
            blob=b"second-candidate-bytes",
        )
        assert [row[0] for row in conn.execute(
            "SELECT candidate_id FROM backtest_snapshots ORDER BY id"
        )] == [candidate_id, candidate_id, "another-candidate"]
        # (4) A FRESH database reaches the SAME canonical schema, and re-applying the
        #     migrations changes nothing at all (rows included).
        fresh = sqlite3.connect(":memory:")
        try:
            apply_migrations(fresh, target_version=92)
            assert _canonical_schema_sha256(fresh) == _CANONICAL_SCHEMA_SHA256_LATEST
            assert _canonical_schema_sha256(fresh) == _canonical_schema_sha256(conn)
        finally:
            fresh.close()
        stable = _database_snapshot(conn)
        apply_migrations(conn, target_version=92)
        _assert_application_data_unchanged(stable, _database_snapshot(conn))
        _write_proof_json(
            tmp_path,
            version=current_version(conn),
            migration_092_script_sha256=_SCRIPT_SHA256_092,
            migration_091_script_sha256=_SCRIPT_SHA256_091,
            canonical_schema_sha256_upgraded=_canonical_schema_sha256(conn),
            canonical_schema_sha256_fresh=_CANONICAL_SCHEMA_SHA256_LATEST,
            application_tables_compared=list(before["tables"]),
            internal_tables_excluded="sqlite_% (SQLite's own sequence/stat tables)",
            ledger_rows_before=len(ledger_before),
            ledger_rows_after=len(ledger_after),
            appended_ledger_versions=[row[0] for row in appended],
            rows_compared="complete typed rows of every application table, rowid order",
            reapply_identical=True,
        )
    finally:
        conn.close()


def test_migration_092_rolls_its_table_rebuild_back_when_the_ledger_row_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure INSIDE the migration transaction undoes the DDL and the version.

    The ledger INSERT is poisoned (a source value the ledger's own CHECK refuses), so
    the failure happens after the rebuild has already run inside the transaction. The
    upgrade must leave the v91 schema, EVERY application row, the whole ledger, the
    canonical schema hash and the version exactly as they were.
    """
    path = tmp_path / "rollback-092.db"
    conn, _backtest_id, _candidate_id = _v91_with_retained_evidence(path)
    try:
        before = _database_snapshot(conn)
        schema_before = _canonical_schema_sha256(conn)
        real_insert = schema._ledger_insert_sql
        monkeypatch.setattr(
            schema, "_ledger_insert_sql",
            lambda **kwargs: real_insert(**{**kwargs, "source": "injected"}),
        )
        with pytest.raises(sqlite3.IntegrityError):
            apply_migrations(conn, target_version=92)
        monkeypatch.undo()

        assert current_version(conn) == 91
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=92"
        ).fetchone() is None
        _assert_application_data_unchanged(before, _database_snapshot(conn))
        assert _canonical_schema_sha256(conn) == schema_before
        unique = [row for row in conn.execute("PRAGMA index_list(backtest_snapshots)") if row[2]]
        assert [row[2] for row in conn.execute(
            f'PRAGMA index_info("{unique[0][1]}")'
        )] == [
            "backtest_id", "stage", "attempt_identity", "role", "schema_version",
            "calculation_version", "rich_calculation_version",
        ]
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        # A retry with the real ledger builder still reaches schema 092, with
        # the pre-existing rows untouched (the ledger gains its own 092 row).
        apply_migrations(conn, target_version=92)
        assert current_version(conn) == 92
        assert verify_migration_attestation(conn).verdict == "verified"
        _assert_application_data_unchanged(before, _database_snapshot(conn), ledger_only=True)
        after_ledger = _table_rows(conn, "schema_migrations")
        before_ledger = before["rows"]["schema_migrations"]
        assert after_ledger[:len(before_ledger)] == before_ledger
        assert [row[0] for row in after_ledger[len(before_ledger):]] == [92]
    finally:
        conn.close()
