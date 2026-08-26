from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from rtb.storage import schema
from rtb.storage.operator_jobs import OperatorJobProgressRepository, OperatorJobRepository
from rtb.storage.operator_watchdog import OperatorWatchdogRepository
from rtb.storage.schema import apply_migrations


def _running_job(conn: sqlite3.Connection) -> str:
    deadline = (datetime.now(UTC) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    jobs = OperatorJobRepository(conn)
    job = jobs.create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="terminal", arguments=("python",), deadline_at_utc=deadline,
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
    assert schema.MIGRATIONS[-1] == (56, schema._MIGRATION_056_OPERATOR_JOB_WATCHDOG)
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
