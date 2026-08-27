from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from rtb.storage import schema
from rtb.storage.operator_jobs import OperatorJobProgressRepository, OperatorJobRepository
from rtb.storage.operator_watchdog import OperatorWatchdogRepository
from rtb.storage.schema import apply_migrations


def _running_job(conn: sqlite3.Connection, *, identity: str = "candidate") -> str:
    deadline = (datetime.now(UTC) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    jobs = OperatorJobRepository(conn)
    job = jobs.create(
        kind="drive", candidate_public_id=identity, campaign_public_id=f"campaign-{identity}",
        terminal_id=f"terminal-{identity}", arguments=("python",), deadline_at_utc=deadline,
    )
    jobs.mark_running(
        job.id, pid=1, process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    OperatorJobProgressRepository(conn).append(
        job.id, activity_id="attempt:read", phase="INDEPENDENT_TICK_EVIDENCE",
        completed_units=0, total_units=None, unit="canonical_ticks",
    )
    return job.id


def test_v56_persists_policy_and_pre_termination_evidence_readback() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    assert (56, schema._MIGRATION_056_OPERATOR_JOB_WATCHDOG) in schema.MIGRATIONS
    job_id = _running_job(conn)
    watchdog = OperatorWatchdogRepository(conn)

    policy = watchdog.ensure_policy(
        job_id, mt5_stall_seconds=3600, tick_stall_seconds=900, sample_seconds=10
    )
    event = watchdog.append_event(
        job_id, decision="TERMINATE_REQUESTED", progress_sequence=1,
        evidence={"phase": "INDEPENDENT_TICK_EVIDENCE", "cpu_samples": [1, 1]},
    )

    assert policy.mt5_stall_seconds == 3600
    assert policy.tick_stall_seconds == 900
    assert watchdog.latest_event(job_id) == event
    assert len(event.evidence_sha256) == 64


def test_v56_policy_and_evidence_are_immutable() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job_id = _running_job(conn)
    watchdog = OperatorWatchdogRepository(conn)
    watchdog.ensure_policy(
        job_id, mt5_stall_seconds=3600, tick_stall_seconds=900, sample_seconds=10
    )
    watchdog.append_event(
        job_id, decision="DISARMED_PROGRESS_RESUMED", progress_sequence=1,
        evidence={"phase": "INDEPENDENT_TICK_EVIDENCE"},
    )

    for statement in (
        "UPDATE operator_job_watchdog_policies SET tick_stall_seconds=1",
        "DELETE FROM operator_job_watchdog_events",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="write-once|append-only"):
            conn.execute(statement)


def test_v57_replace_cannot_reuse_policy_or_evidence_rowid() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    assert schema.MIGRATIONS[-1] == (
        57, schema._MIGRATION_057_OPERATOR_WATCHDOG_IDENTITY_GUARDS
    )
    first_job_id = _running_job(conn)
    second_job_id = _running_job(conn, identity="second-candidate")
    watchdog = OperatorWatchdogRepository(conn)
    watchdog.ensure_policy(
        first_job_id, mt5_stall_seconds=3600, tick_stall_seconds=900, sample_seconds=10
    )
    watchdog.append_event(
        first_job_id, decision="DISARMED_PROGRESS_RESUMED", progress_sequence=1,
        evidence={"phase": "INDEPENDENT_TICK_EVIDENCE"},
    )
    policy_rowid = conn.execute(
        "SELECT rowid FROM operator_job_watchdog_policies WHERE job_id=?", (first_job_id,)
    ).fetchone()[0]
    event_rowid = conn.execute(
        "SELECT rowid FROM operator_job_watchdog_events WHERE job_id=?", (first_job_id,)
    ).fetchone()[0]

    with pytest.raises(sqlite3.IntegrityError, match="policy identity is write-once"):
        conn.execute(
            "INSERT OR REPLACE INTO operator_job_watchdog_policies "
            "(rowid,job_id,mt5_stall_seconds,tick_stall_seconds,sample_seconds,"
            "source,configured_at_utc) "
            "VALUES (?,?,?,?,?,'environment','2026-08-26T10:00:00Z')",
            (policy_rowid, second_job_id, 3600, 900, 10),
        )
    with pytest.raises(sqlite3.IntegrityError, match="evidence identity is write-once"):
        conn.execute(
            "INSERT OR REPLACE INTO operator_job_watchdog_events "
            "(rowid,job_id,sequence,decision,progress_sequence,evidence_json,"
            "evidence_sha256,recorded_at_utc) "
            "VALUES (?,?,1,'DISARMED_PROGRESS_RESUMED',1,'{}',?,'2026-08-26T10:00:00Z')",
            (event_rowid, second_job_id, "0" * 64),
        )
