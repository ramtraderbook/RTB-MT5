from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from rtb.operator_jobs.progress import (
    JOB_ID_ENV,
    JOB_OWNER_ENV,
    OperatorJobProgressRecorder,
)
from rtb.storage.operator_jobs import OperatorJobProgressRepository, OperatorJobRepository
from rtb.storage.schema import apply_migrations


def _running_job(conn: sqlite3.Connection):
    deadline = (datetime.now(UTC) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="terminal", arguments=("python",), deadline_at_utc=deadline,
    )
    repository.mark_running(
        job.id, pid=1, process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    return job


def test_environment_binding_records_completed_activities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))

    recorder = OperatorJobProgressRecorder.from_environment(conn)
    assert recorder is not None
    recorder.begin(
        activity_id="attempt:pre", phase="INDEPENDENT_TICK_EVIDENCE",
        unit="canonical_ticks", total_units=None,
    )
    recorder.advance(477_990)
    recorder.advance(477_990, total_units=477_990)
    recorder.begin(
        activity_id="attempt:mt5", phase="MT5_EXECUTION",
        unit="tester_runs", total_units=1,
    )
    recorder.advance(1, total_units=1)

    history = OperatorJobProgressRepository(conn).history(job.id)
    assert [(item.activity_id, item.completed_units, item.total_units) for item in history] == [
        ("attempt:pre", 0, None),
        ("attempt:pre", 477_990, None),
        ("attempt:pre", 477_990, 477_990),
        ("attempt:mt5", 0, 1),
        ("attempt:mt5", 1, 1),
    ]


def test_authenticated_pause_records_incident_and_conservative_exposure_wording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))

    recorder = OperatorJobProgressRecorder.from_environment(conn)
    assert recorder is not None
    record = recorder.record_operator_decision_required(17)

    assert (record.activity_id, record.phase, record.total_units, record.unit) == (
        "divergence-incident:17",
        "COMPLETE",
        1,
        "potentially-exposed closed-bar upper-bound",
    )


def test_authenticated_screening_pause_has_no_divergence_incident(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))

    recorder = OperatorJobProgressRecorder.from_environment(conn)
    assert recorder is not None
    record = recorder.record_screening_decision_required()

    assert (record.activity_id, record.phase, record.total_units, record.unit) == (
        "screening-decision",
        "COMPLETE",
        1,
        "M1 screening decision required before Model4 continuation",
    )


def test_environment_binding_rejects_a_foreign_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, "Global\\foreign")

    with pytest.raises(RuntimeError, match="not authenticated"):
        OperatorJobProgressRecorder.from_environment(conn)
