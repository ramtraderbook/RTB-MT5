"""Regression coverage for migration 069 termination-record identity guards."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.storage.operator_watchdog import OperatorWatchdogRepository
from rtb.storage.schema import (
    _canonical_schema_sha256,
    apply_migrations,
    current_version,
)


def _running_job(conn: sqlite3.Connection, *, suffix: str):
    job = OperatorJobRepository(conn).create(
        kind="drive",
        candidate_public_id=f"candidate-{suffix}",
        campaign_public_id=f"campaign-{suffix}",
        terminal_id=f"terminal-{suffix}",
        arguments=("python",),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    OperatorJobRepository(conn).mark_running(
        job.id,
        pid=1,
        process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe",
        fingerprint="f" * 64,
    )
    return job


def _insert_owner_failure(
    conn: sqlite3.Connection,
    job,
    *,
    rowid: int | None = None,
    rowid_alias: str = "rowid",
    statement: str = "INSERT",
) -> None:
    columns = (
        "job_id,cause,owner_name,root_pid,termination_evidence,total_processes,"
        "active_processes,initiated_at_utc,completed_at_utc,uncertainty"
    )
    values = (
        "?, 'owner_failure', ?, 1, 'indeterminate', 1, 1, "
        "'2026-08-26T12:00:00Z', '2026-08-26T12:00:00Z', "
        "'incomplete_or_indeterminate_ownership_evidence'"
    )
    if rowid is not None:
        columns = rowid_alias + "," + columns
        values = "?," + values
        params = (rowid, job.id, job.owner_name)
    else:
        params = (job.id, job.owner_name)
    conn.execute(
        f"{statement} INTO operator_job_termination_records ({columns}) VALUES ({values})",
        params,
    )


def test_explicit_positive_rowid_replace_bypasses_068_termination_immutability(
    tmp_path: Path,
) -> None:
    """The captured RED: v68 permits REPLACE to delete a distinct record."""
    conn = sqlite3.connect(tmp_path / "v68.db")
    try:
        apply_migrations(conn, target_version=68)
        first = _running_job(conn, suffix="first")
        second = _running_job(conn, suffix="second")
        _insert_owner_failure(conn, first)
        rowid = conn.execute(
            "SELECT rowid FROM operator_job_termination_records WHERE job_id=?", (first.id,)
        ).fetchone()[0]

        _insert_owner_failure(conn, second, rowid=rowid, statement="INSERT OR REPLACE")
        conn.commit()

        assert current_version(conn) == 68
        assert conn.execute(
            "SELECT job_id FROM operator_job_termination_records"
        ).fetchone() == (second.id,)
    finally:
        conn.close()


@pytest.mark.parametrize("rowid_alias", ("rowid", "_rowid_", "oid"))
@pytest.mark.parametrize("statement", ("INSERT OR REPLACE", "REPLACE"))
def test_069_refuses_positive_rowid_conflicts_through_every_sqlite_alias(
    tmp_path: Path, rowid_alias: str, statement: str
) -> None:
    conn = sqlite3.connect(tmp_path / f"v69-{rowid_alias}-{statement.replace(' ', '-')}.db")
    try:
        apply_migrations(conn, target_version=69)
        first = _running_job(conn, suffix="first")
        second = _running_job(conn, suffix="second")
        _insert_owner_failure(conn, first)
        conn.commit()
        rowid = conn.execute(
            "SELECT rowid FROM operator_job_termination_records WHERE job_id=?", (first.id,)
        ).fetchone()[0]

        with pytest.raises(
            sqlite3.IntegrityError, match="termination record identity is immutable"
        ):
            _insert_owner_failure(
                conn, second, rowid=rowid, rowid_alias=rowid_alias, statement=statement
            )
        conn.rollback()
        assert conn.execute(
            "SELECT job_id FROM operator_job_termination_records"
        ).fetchone() == (first.id,)
    finally:
        conn.close()


def test_069_refuses_domain_identity_conflict_independently_of_rowid(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "v69-domain.db")
    try:
        apply_migrations(conn, target_version=69)
        job = _running_job(conn, suffix="only")
        _insert_owner_failure(conn, job)
        conn.commit()

        with pytest.raises(
            sqlite3.IntegrityError, match="termination record identity is immutable"
        ):
            _insert_owner_failure(conn, job, rowid=999, statement="INSERT OR REPLACE")
        conn.rollback()
        assert conn.execute(
            "SELECT rowid FROM operator_job_termination_records WHERE job_id=?", (job.id,)
        ).fetchone() != (999,)
    finally:
        conn.close()


def test_069_keeps_termination_records_immutable_and_policy_replay_idempotent(
    tmp_path: Path,
) -> None:
    conn = sqlite3.connect(tmp_path / "v69-replay.db")
    try:
        apply_migrations(conn, target_version=69)
        assert current_version(conn) == 69
        job = _running_job(conn, suffix="only")
        _insert_owner_failure(conn, job)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("UPDATE operator_job_termination_records SET cause='watchdog'")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("DELETE FROM operator_job_termination_records")
        conn.rollback()

        replay = _running_job(conn, suffix="replay")
        repository = OperatorWatchdogRepository(conn)
        first = repository.ensure_policy(
            replay.id, mt5_stall_seconds=60, tick_stall_seconds=30, sample_seconds=1
        )
        assert repository.ensure_policy(
            replay.id, mt5_stall_seconds=60, tick_stall_seconds=30, sample_seconds=1
        ) == first
    finally:
        conn.close()


def test_069_fresh_and_exact_68_upgrade_install_the_same_guard(tmp_path: Path) -> None:
    fresh = sqlite3.connect(tmp_path / "fresh.db")
    upgraded = sqlite3.connect(tmp_path / "upgraded.db")
    try:
        apply_migrations(fresh, target_version=69)
        apply_migrations(upgraded, target_version=68)
        apply_migrations(upgraded, target_version=69)
        assert current_version(fresh) == current_version(upgraded) == 69
        assert verify_migration_attestation(fresh).verdict == "verified"
        assert verify_migration_attestation(upgraded).verdict == "verified"
        assert _canonical_schema_sha256(fresh) == _canonical_schema_sha256(upgraded)
        guard = "operator_job_termination_records_no_reinsert"
        assert fresh.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (guard,)
        ).fetchone() == upgraded.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (guard,)
        ).fetchone()
    finally:
        fresh.close()
        upgraded.close()
