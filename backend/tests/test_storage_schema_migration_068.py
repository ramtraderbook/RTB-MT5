from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from rtb.storage.operator_jobs import OperatorJobProgressRepository, OperatorJobRepository
from rtb.storage.operator_watchdog import OperatorWatchdogRepository
from rtb.storage.schema import apply_migrations, current_version


def _running_job(conn: sqlite3.Connection):
    job = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="terminal", arguments=("python",), deadline_at_utc="2099-01-01T00:00:00Z",
    )
    OperatorJobRepository(conn).mark_running(
        job.id, pid=1, process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    return job


def test_068_rebuilds_policy_without_backfilling_termination_evidence() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=67)
    job = _running_job(conn)
    conn.execute(
        "INSERT INTO operator_job_watchdog_policies VALUES (?,?,?,?,?,?)",
        (job.id, 60.0, 30.0, 1.0, "environment", "2026-08-26T10:00:00Z"),
    )
    conn.commit()

    apply_migrations(conn, target_version=68)

    assert current_version(conn) == 68
    assert conn.execute("SELECT COUNT(*) FROM operator_job_termination_records").fetchone() == (0,)
    policy = OperatorWatchdogRepository(conn).policy(job.id)
    assert policy is not None
    assert (policy.source, policy.capability, policy.deadline_at_utc) == (
        "legacy_environment", "segmented_independent_ticks", None,
    )


def test_admission_policy_is_coarse_and_immutable() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    repository = OperatorWatchdogRepository(conn)

    policy = repository.ensure_admission_policy(
        job.id, deadline_at_utc="2026-08-26T18:00:00Z",
        now=datetime(2026, 8, 26, 12, tzinfo=UTC),
    )

    assert (policy.source, policy.capability, policy.mt5_stall_seconds) == (
        "admission", "coarse_only", 21_600,
    )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE operator_job_watchdog_policies SET sample_seconds=1")


def test_policy_replay_refuses_any_changed_immutable_field() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    repository = OperatorWatchdogRepository(conn)
    repository.ensure_policy(
        job.id, mt5_stall_seconds=60, tick_stall_seconds=30, sample_seconds=1,
        source="admission", capability="coarse_only", deadline_at_utc="2099-01-01T00:00:00Z",
    )

    with pytest.raises(ValueError, match="different watchdog policy"):
        repository.ensure_policy(
            job.id, mt5_stall_seconds=61, tick_stall_seconds=30, sample_seconds=1,
            source="admission", capability="coarse_only", deadline_at_utc="2099-01-01T00:00:00Z",
        )


def test_termination_record_preserves_deadline_cause_and_incomplete_evidence() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2026-08-26T11:00:00Z' WHERE id=?", (job.id,)
    )
    repository = OperatorWatchdogRepository(conn)
    record = repository.append_termination(
        job_id=job.id, cause="absolute_deadline", owner_name=str(job.owner_name), root_pid=1,
        termination_evidence="indeterminate", total_processes=2, active_processes=1,
        observation_diagnostic="observation/accounting mismatch",
        initiated_at_utc="2026-08-26T12:00:00Z",
    )

    assert (record.cause, record.termination_evidence, record.uncertainty) == (
        "absolute_deadline", "indeterminate", "incomplete_or_indeterminate_ownership_evidence",
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        conn.execute("UPDATE operator_job_termination_records SET cause='watchdog'")


def test_termination_append_authenticates_job_identity_and_deadline() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    repository = OperatorWatchdogRepository(conn)

    with pytest.raises(ValueError, match="identity"):
        repository.append_termination(
            job_id=job.id, cause="owner_failure", owner_name="forged-owner", root_pid=1,
            termination_evidence="indeterminate", total_processes=1, active_processes=1,
            observation_diagnostic=None, initiated_at_utc="2026-08-26T12:00:00Z",
        )

    with pytest.raises(ValueError, match="deadline"):
        repository.append_termination(
            job_id=job.id, cause="absolute_deadline", owner_name=str(job.owner_name), root_pid=1,
            termination_evidence="indeterminate", total_processes=1, active_processes=1,
            observation_diagnostic=None, initiated_at_utc="2026-08-26T12:00:00Z",
        )


def test_trigger_refuses_variable_precision_deadline_after_initiation() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2026-08-26T12:00:00.1Z' WHERE id=?", (job.id,)
    )
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="deadline"):
        conn.execute(
            "INSERT INTO operator_job_termination_records "
            "(job_id,cause,watchdog_event_sequence,watchdog_event_sha256,owner_name,root_pid,"
            "progress_sequence,activity_id,phase,termination_evidence,total_processes,"
            "active_processes,observation_diagnostic,initiated_at_utc,completed_at_utc,"
            "uncertainty) "
            "VALUES (?, 'absolute_deadline', NULL, NULL, ?, 1, NULL, NULL, NULL, "
            "'indeterminate', 1, 1, NULL, '2026-08-26T12:00:00Z', "
            "'2026-08-26T12:00:00Z', 'incomplete_or_indeterminate_ownership_evidence')",
            (job.id, job.owner_name),
        )


def test_absolute_deadline_termination_refuses_completion_before_initiation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2026-08-26T11:00:00Z' WHERE id=?", (job.id,)
    )
    conn.commit()
    monkeypatch.setattr("rtb.storage.operator_watchdog._now", lambda: "2026-08-26T11:59:59Z")

    with pytest.raises(ValueError, match="completion"):
        OperatorWatchdogRepository(conn).append_termination(
            job_id=job.id, cause="absolute_deadline", owner_name=str(job.owner_name), root_pid=1,
            termination_evidence="indeterminate", total_processes=1, active_processes=1,
            observation_diagnostic=None, initiated_at_utc="2026-08-26T12:00:00Z",
        )


def test_trigger_refuses_variable_precision_watchdog_event_after_initiation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    progress = OperatorJobProgressRepository(conn).append(
        job.id, activity_id="attempt:mt5", phase="MT5_EXECUTION", completed_units=0,
        total_units=1, unit="backtest",
    )
    monkeypatch.setattr("rtb.storage.operator_watchdog._now", lambda: "2026-08-26T12:00:00.1Z")
    event = OperatorWatchdogRepository(conn).append_event(
        job.id, decision="TERMINATE_REQUESTED", progress_sequence=progress.sequence,
        evidence={"reason": "stall"},
    )

    with pytest.raises(sqlite3.IntegrityError, match="exact event"):
        conn.execute(
            "INSERT INTO operator_job_termination_records "
            "(job_id,cause,watchdog_event_sequence,watchdog_event_sha256,owner_name,root_pid,"
            "progress_sequence,activity_id,phase,termination_evidence,total_processes,"
            "active_processes,observation_diagnostic,initiated_at_utc,completed_at_utc,"
            "uncertainty) VALUES (?, 'watchdog', ?, ?, ?, 1, ?, NULL, NULL, "
            "'indeterminate', 1, 1, NULL, '2026-08-26T12:00:00Z', "
            "'2026-08-26T12:00:00Z', 'incomplete_or_indeterminate_ownership_evidence')",
            (job.id, event.sequence, event.evidence_sha256, job.owner_name, progress.sequence),
        )


def test_watchdog_termination_requires_exact_event_and_causal_timestamp_order() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=68)
    job = _running_job(conn)
    repository = OperatorWatchdogRepository(conn)
    progress = OperatorJobProgressRepository(conn).append(
        job.id, activity_id="attempt:mt5", phase="MT5_EXECUTION", completed_units=0,
        total_units=1, unit="backtest",
    )
    event = repository.append_event(
        job.id, decision="TERMINATE_REQUESTED", progress_sequence=progress.sequence,
        evidence={"reason": "stall"},
    )

    with pytest.raises(ValueError, match="watchdog event"):
        repository.append_termination(
            job_id=job.id, cause="watchdog", owner_name=str(job.owner_name), root_pid=1,
            termination_evidence="indeterminate", total_processes=1, active_processes=1,
            observation_diagnostic=None, initiated_at_utc="2020-08-26T00:00:00Z",
            progress_sequence=event.progress_sequence, watchdog_event=event,
        )
