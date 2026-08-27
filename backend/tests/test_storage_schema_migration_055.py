from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from rtb.storage import schema
from rtb.storage.operator_jobs import (
    OperatorJobProgressRepository,
    OperatorJobRepository,
)
from rtb.storage.schema import apply_migrations, latest_version


def _running_job(conn: sqlite3.Connection) -> str:
    deadline = (datetime.now(UTC) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive",
        candidate_public_id="candidate-general",
        campaign_public_id="campaign-general",
        terminal_id="terminal-general",
        arguments=("python", "-m", "rtb.orchestrator"),
        deadline_at_utc=deadline,
    )
    repository.mark_running(
        job.id,
        pid=123,
        process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe",
        fingerprint="f" * 64,
    )
    return job.id


def test_progress_is_contiguous_monotonic_and_counts_partial_final_block() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    # NO absolute `latest_version()` pin here, deliberately. This test is about
    # migration 055, and an equality against the tail of the whole tuple is a
    # hand-written enumeration of a DIFFERENT migration's number: it shipped as
    # `== 56`, then 057 landed and it failed while nothing about 055 had moved.
    # The identity pin below is derived from the tuple itself and is what this
    # test actually needs -- that 055 is the migration it claims to be, at the
    # index it claims to be at.
    assert schema.MIGRATIONS[54] == (55, schema._MIGRATION_055_OPERATOR_JOB_PROGRESS)
    assert latest_version() >= 55
    job_id = _running_job(conn)
    progress = OperatorJobProgressRepository(conn)

    progress.append(
        job_id,
        activity_id="attempt-a",
        phase="INDEPENDENT_TICK_EVIDENCE",
        completed_units=0,
        total_units=None,
        unit="canonical_ticks",
    )
    final = progress.append(
        job_id,
        activity_id="attempt-a",
        phase="INDEPENDENT_TICK_EVIDENCE",
        completed_units=355_477_990,
        total_units=355_477_990,
        unit="canonical_ticks",
    )

    assert final.sequence == 2
    assert final.completed_units == 710 * 500_000 + 477_990


@pytest.mark.parametrize(
    ("column", "value"),
    (("phase", "UNKNOWN"), ("completed_units", -1), ("total_units", -1)),
)
def test_raw_progress_rejects_invalid_evidence(column: str, value: object) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job_id = _running_job(conn)
    values: dict[str, object] = {
        "job_id": job_id,
        "sequence": 1,
        "activity_id": "attempt-a",
        "phase": "MT5_EXECUTION",
        "completed_units": 0,
        "total_units": 1,
        "unit": "runs",
        "recorded_at_utc": "2026-08-26T10:00:01Z",
    }
    values[column] = value

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO operator_job_progress VALUES (?,?,?,?,?,?,?,?)",
            tuple(values.values()),
        )


def test_progress_is_append_only_and_cannot_change_an_activity_phase() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job_id = _running_job(conn)
    progress = OperatorJobProgressRepository(conn)
    progress.append(
        job_id, activity_id="attempt-a", phase="MT5_EXECUTION",
        completed_units=0, total_units=1, unit="runs"
    )

    with pytest.raises(sqlite3.IntegrityError, match="not monotonic"):
        progress.append(
            job_id,
            activity_id="attempt-a",
            phase="COMPLETE",
            completed_units=1,
            total_units=1,
            unit="runs",
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE operator_job_progress SET completed_units=1")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM operator_job_progress")


def test_a_new_activity_starts_only_after_the_previous_one_completes() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job_id = _running_job(conn)
    progress = OperatorJobProgressRepository(conn)
    for completed in (0, 1):
        progress.append(
            job_id, activity_id="attempt-a", phase="MT5_EXECUTION",
            completed_units=completed, total_units=1, unit="runs",
        )

    next_activity = progress.append(
        job_id, activity_id="attempt-b", phase="INDEPENDENT_TICK_EVIDENCE",
        completed_units=0, total_units=None, unit="canonical_ticks",
    )
    assert next_activity.activity_id == "attempt-b"
