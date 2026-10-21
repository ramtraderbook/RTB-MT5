"""F1 additive storage contract; all attack DDL is confined to synthetic stores."""
from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.mission import MissionCoordinator, MissionExecutionBudgetLimits
from rtb.storage import db, schema
from rtb.storage.missions import MissionRepository
from tests.test_unattended_mission_budgets import (
    _NOW,
    _active_mission,
    _authorization,
    _f1_reserve,
    _f1_storage,
    _f1_subjects,
)


def _f1_schema_rows(conn):
    return conn.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
    ).fetchall()


def test_f1_fresh_093_matches_upgrade_and_preserves_old_opaque_subjects(tmp_path):
    path = tmp_path / "upgrade.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=92)
    limits = MissionExecutionBudgetLimits(model1_dispatches=4, wall_clock_seconds=60)
    authorization = _authorization(limits=limits)
    record = MissionRepository(conn).authorize(
        authorization.mission_digest, authorization.model_dump_json(exclude_none=True),
        authorization.expires_at_utc,
    )
    coordinator = MissionCoordinator(conn, now_fn=lambda: _NOW)
    mission = coordinator._create(record.mission_id)
    subjects = ["oat-ref-v1:opaque", "mission-oat-subject:v1:legacy", _f1_subjects()[1][0]]
    try:
        for ordinal, subject in enumerate(subjects):
            assert _f1_reserve(coordinator, mission.mission_id, subject, ordinal).reserved
        before = conn.execute(
            "SELECT rowid,* FROM unattended_mission_budget_reservations ORDER BY rowid"
        ).fetchall()
        assert schema.apply_migrations(conn) == schema.latest_version()
        assert 93 in dict(schema.MIGRATIONS), "F1 requires additive migration 093"
        after = conn.execute(
            "SELECT rowid,* FROM unattended_mission_budget_reservations ORDER BY rowid"
        ).fetchall()
        assert [row[:-1] for row in after] == before
        assert [row[-1] for row in after] == [0] * len(subjects)
        assert _f1_storage(conn) == ([], [])  # No backfill, including valid old OAT.
        fresh = sqlite3.connect(":memory:")
        try:
            schema.apply_migrations(fresh)
            assert _f1_schema_rows(fresh) == _f1_schema_rows(conn)
            assert fresh.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        finally:
            fresh.close()
    finally:
        conn.close()
    conn = db.connect(path)
    try:
        coordinator = MissionCoordinator(conn, now_fn=lambda: _NOW)
        for ordinal, subject in enumerate(subjects):
            assert _f1_reserve(coordinator, mission.mission_id, subject, ordinal).replayed
        assert _f1_reserve(coordinator, mission.mission_id, subjects[-1], 3).reserved
        assert len(_f1_storage(conn)[0]) == 1
    finally:
        conn.close()


def _f1_drop_table_triggers(conn, table):
    # Deliberate adversarial corruption of an owned fixture, never operational data.
    names = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,),
    ).fetchall()
    for (name,) in names:
        conn.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
    conn.commit()


@pytest.mark.parametrize("table", ["mission_oat_subject_envelopes",
                                   "mission_oat_subject_fragments"])
@pytest.mark.parametrize("attack", ["update", "delete", "replace_domain", "replace_rowid",
                                    "unauthorized_insert"])
def test_f1_every_subject_table_is_immutable_and_requires_write_authority(tmp_path, table, attack):
    conn, coordinator, mission = _active_mission(
        tmp_path / "immutable.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60),
    )
    try:
        assert _f1_reserve(coordinator, mission.mission_id, _f1_subjects()[1][0]).reserved
        before = conn.execute(f"SELECT rowid,* FROM {table}").fetchall()
        columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        values = list(before[0][1:])
        with pytest.raises(sqlite3.DatabaseError):
            if attack == "unauthorized_insert":
                # Fresh valid envelope, or a domain duplicate fragment: authority checked first.
                if table.endswith("envelopes"):
                    values[columns.index("envelope_json")] = "{}"
                    values[columns.index("envelope_sha256")] = hashlib.sha256(b"{}").hexdigest()
                conn.execute(f"INSERT INTO {table} VALUES({','.join('?' for _ in values)})", values)
            else:
                with schema.mission_write_authority(conn):
                    if attack == "update":
                        conn.execute(f"UPDATE {table} SET {columns[0]}={columns[0]}")
                    elif attack == "delete":
                        conn.execute(f"DELETE FROM {table}")
                    else:
                        if attack == "replace_rowid" and table.endswith("envelopes"):
                            values[columns.index("envelope_sha256")] = (
                                hashlib.sha256(b"{}").hexdigest())
                            values[columns.index("envelope_json")] = "{}"
                        names = (["rowid"] if attack == "replace_rowid" else []) + columns
                        inserted = ([before[0][0]] if attack == "replace_rowid" else []) + values
                        conn.execute(
                            f"INSERT OR REPLACE INTO {table}({','.join(names)}) "
                            f"VALUES({','.join('?' for _ in inserted)})", inserted,
                        )
        conn.rollback()
        assert conn.execute(f"SELECT rowid,* FROM {table}").fetchall() == before
    finally:
        conn.close()


@pytest.mark.parametrize("damage", ["missing_fragment", "missing_envelope", "prefix",
                                   "envelope_bytes", "foreign_mission", "foreign_reservation",
                                   "unknown_version"])
def test_f1_corrupt_or_foreign_reference_refuses_exact_public_replay(tmp_path, damage):
    conn, coordinator, mission = _active_mission(
        tmp_path / "corrupt.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60),
    )
    subject = _f1_subjects()[1][0]
    try:
        assert _f1_reserve(coordinator, mission.mission_id, subject).reserved
        envelopes, fragments = _f1_storage(conn)
        assert len(envelopes) == len(fragments) == 1
        table = "mission_oat_subject_envelopes" if damage in (
            "missing_envelope", "envelope_bytes"
        ) else "mission_oat_subject_fragments"
        _f1_drop_table_triggers(conn, table)
        # Permit fixture-only corruption that normal constraints must prohibit.
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("PRAGMA ignore_check_constraints=ON")
        if damage.startswith("missing"):
            conn.execute(f"DELETE FROM {table}")
        else:
            column, value = {
                "prefix": ("prefix", "changed"),
                "envelope_bytes": ("envelope_json", "{}"),
                "foreign_mission": ("mission_id", "foreign"),
                "foreign_reservation": ("reservation_id", "foreign"),
                "unknown_version": ("subject_layout_version", 99),
            }[damage]
            conn.execute(f"UPDATE {table} SET {column}=?", (value,))
        conn.commit()
        with pytest.raises((ValueError, sqlite3.DatabaseError)):
            _f1_reserve(coordinator, mission.mission_id, subject)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (1,)
    finally:
        conn.close()


def test_f1_fragment_rowid_collision_is_independent_of_domain_and_foreign_keys(tmp_path):
    conn, coordinator, mission = _active_mission(
        tmp_path / "fragment-rowid.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=2, wall_clock_seconds=60),
    )
    table = "mission_oat_subject_fragments"
    try:
        subjects = _f1_subjects()[1]
        for ordinal in range(2):
            assert _f1_reserve(coordinator, mission.mission_id, subjects[ordinal], ordinal).reserved
        rows = conn.execute(f"SELECT rowid,* FROM {table} ORDER BY rowid").fetchall()
        assert len(rows) == 2
        columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        definitions = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,),
        ).fetchall()
        _f1_drop_table_triggers(conn, table)
        conn.execute(f"DELETE FROM {table} WHERE rowid=?", (rows[1][0],))
        for (definition,) in definitions:
            conn.execute(definition)
        conn.commit()
        conn.execute("PRAGMA recursive_triggers=OFF")
        values = list(rows[1][1:])  # Valid owning reservation, fresh domain key.
        with schema.mission_write_authority(conn):
            conn.execute("SAVEPOINT f1_valid_fragment")
            conn.execute(
                f"INSERT INTO {table}({','.join(columns)}) "
                f"VALUES({','.join('?' for _ in values)})", values,
            )  # Prove these values satisfy all non-rowid constraints.
            conn.execute("ROLLBACK TO f1_valid_fragment")
            conn.execute("RELEASE f1_valid_fragment")
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute(
                    f"INSERT OR REPLACE INTO {table}(rowid,{','.join(columns)}) "
                    f"VALUES({','.join('?' for _ in range(len(values) + 1))})",
                    [rows[0][0], *values],
                )
        conn.rollback()
        assert conn.execute(f"SELECT rowid,* FROM {table}").fetchall() == [rows[0]]
    finally:
        conn.close()


def test_f1_envelope_hash_constraint_rejects_different_bytes(tmp_path):
    conn, coordinator, mission = _active_mission(
        tmp_path / "hash.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60),
    )
    try:
        assert _f1_reserve(coordinator, mission.mission_id, _f1_subjects()[1][0]).reserved
        before = _f1_storage(conn)
        with schema.mission_write_authority(conn), pytest.raises(sqlite3.DatabaseError):
            conn.execute(
                "INSERT INTO mission_oat_subject_envelopes(envelope_sha256,envelope_json) "
                "VALUES(?,?)", ("0" * 64, "{}"),
            )
        conn.rollback()
        assert _f1_storage(conn) == before
    finally:
        conn.close()


def test_f1_digest_collision_refuses_different_envelope_without_new_reservation(
        tmp_path, monkeypatch):
    import rtb.storage.missions as missions

    conn, coordinator, mission = _active_mission(
        tmp_path / "collision.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=2, wall_clock_seconds=60),
    )
    try:
        first, subjects = _f1_subjects()
        assert _f1_reserve(coordinator, mission.mission_id, subjects[0]).reserved
        before = _f1_storage(conn)
        # Proposed private seam is storage hashing only, never authority or SQL hash.
        hash_envelope = getattr(missions, "_oat_envelope_sha256", None)
        assert callable(hash_envelope), "F1 needs the private envelope-content hash seam"
        monkeypatch.setattr(missions, "_oat_envelope_sha256", lambda value: hashlib.sha256(
            first.encode("utf-8")
        ).hexdigest())
        second, subjects = _f1_subjects(anchor_provenance={"source": "alternate-synthetic"})
        assert first != second
        with pytest.raises(ValueError):
            _f1_reserve(coordinator, mission.mission_id, subjects[0], 1)
        assert _f1_storage(conn) == before
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (1,)
    finally:
        conn.close()


@pytest.mark.parametrize("table", ["mission_oat_subject_envelopes",
                                   "mission_oat_subject_fragments"])
def test_f1_insert_authority_is_explicit_for_each_new_table(tmp_path, table):
    conn = db.connect(tmp_path / "authority.db")
    try:
        triggers = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,),
        ).fetchall()
        assert any("rtb_mission_write_authorized" in sql for (sql,) in triggers)
        assert any("rowid" in sql.lower() and "before insert" in sql.lower()
                   for (sql,) in triggers), "rowid reinsert arm must be explicit"
    finally:
        conn.close()


def test_f1_layout_one_reservation_rejects_non_model1_kind(tmp_path):
    conn, coordinator, mission = _active_mission(
        tmp_path / "kind-domain.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60),
    )
    try:
        assert _f1_reserve(coordinator, mission.mission_id, _f1_subjects()[1][0]).reserved
        columns = [row[1] for row in conn.execute(
            "PRAGMA table_info(unattended_mission_budget_reservations)"
        )]
        values = list(conn.execute(
            "SELECT * FROM unattended_mission_budget_reservations"
        ).fetchone())
        assert values[columns.index("subject_layout_version")] == 1
        values[columns.index("reservation_id")] = "f1-wrong-kind"
        values[columns.index("kind")] = "DRIVE_ADMISSION"
        with schema.mission_write_authority(conn), pytest.raises(sqlite3.DatabaseError):
            conn.execute(
                "INSERT INTO unattended_mission_budget_reservations "
                f"VALUES({','.join('?' for _ in values)})", values,
            )
        conn.rollback()
    finally:
        conn.close()


def test_f1_latest_schema_missing_discriminator_is_not_legacy_fallback(tmp_path):
    conn, coordinator, mission = _active_mission(
        tmp_path / "missing-column.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=1, wall_clock_seconds=60),
    )
    try:
        columns = {row[1] for row in conn.execute(
            "PRAGMA table_info(unattended_mission_budget_reservations)"
        )}
        assert "subject_layout_version" in columns
        # Substitute the old test-double shape while retaining >=093 version metadata.
        conn.execute("ALTER TABLE unattended_mission_budget_reservations RENAME TO f1_original")
        conn.execute(
            "CREATE TABLE unattended_mission_budget_reservations("
            "mission_id TEXT,reservation_id TEXT,kind TEXT,logical_subject TEXT,"
            "intent_sha256 TEXT,reserved_at_utc TEXT)"
        )
        conn.commit()
        with pytest.raises((ValueError, sqlite3.DatabaseError)):
            _f1_reserve(coordinator, mission.mission_id, "plain")
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)
    finally:
        conn.close()
