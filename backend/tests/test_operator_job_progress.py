from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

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


def test_launcher_records_oos_pause_without_mislabeling_screening(monkeypatch):
    from rtb.orchestrator.__main__ import _record_operator_decision_pause
    from rtb.orchestrator.bootstrap import outcome_to_document
    from rtb.orchestrator.models import OutcomeKind, PipelineOutcome

    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))
    outcome = PipelineOutcome(
        kind=OutcomeKind.OPERATOR_DECISION_REQUIRED, final_state="OPTIMIZED",
        stopped_at="OPTIMIZED", retry_hint="confirm-oos-spend",
    )
    _record_operator_decision_pause(conn, outcome)
    record = OperatorJobProgressRepository(conn).history(job.id)[-1]
    assert record.activity_id == "oos-spend-confirmation"
    assert record.unit == "Explicit authorization required before OOS expenditure"
    document, exit_code = outcome_to_document(
        outcome, candidate_id="candidate", campaign_id="campaign", strategy=None, max_attempts=2,
    )
    assert exit_code == 0
    assert document["kind"] == "OPERATOR_DECISION_REQUIRED"
    assert document["retry_hint"] == "confirm-oos-spend"


def test_remaining_deadline_seconds_returns_live_canonical_z_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))
    recorder = OperatorJobProgressRecorder.from_environment(conn)
    assert recorder is not None

    remaining = recorder.remaining_deadline_seconds()

    assert 0 < remaining <= timedelta(hours=1).total_seconds()


@pytest.mark.parametrize(
    ("deadline", "state", "environment"),
    [
        ("2030-01-01T00:00:00+00:00", "running", "current"),
        ("2030-01-01T00:00:00", "running", "current"),
        ("not-a-deadline", "running", "current"),
        (None, "running", "current"),
        ("2000-01-01T00:00:00Z", "running", "current"),
        ("2030-01-01T00:00:00Z", "succeeded", "current"),
        ("2030-01-01T00:00:00Z", "running", "owner-changed"),
        ("2030-01-01T00:00:00Z", "running", "job-changed"),
        ("2030-01-01T00:00:00Z", "running", "absent"),
    ],
)
def test_remaining_deadline_seconds_fails_closed_when_authority_changes(
    monkeypatch: pytest.MonkeyPatch,
    deadline: str | None,
    state: str,
    environment: str,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))
    recorder = OperatorJobProgressRecorder.from_environment(conn)
    assert recorder is not None
    recorder._jobs = SimpleNamespace(get=lambda _job_id: replace(
        job, deadline_at_utc=deadline, state=state,
    ))
    if environment == "owner-changed":
        monkeypatch.setenv(JOB_OWNER_ENV, "Global\\foreign")
    elif environment == "job-changed":
        monkeypatch.setenv(JOB_ID_ENV, "unknown-job")
    elif environment == "absent":
        monkeypatch.delenv(JOB_ID_ENV)
        monkeypatch.delenv(JOB_OWNER_ENV)

    with pytest.raises(RuntimeError):
        recorder.remaining_deadline_seconds()


def test_remaining_deadline_seconds_fails_closed_for_an_unknown_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    monkeypatch.setenv(JOB_ID_ENV, "unknown-job")
    monkeypatch.setenv(JOB_OWNER_ENV, "Global\\owner")
    recorder = OperatorJobProgressRecorder(conn, "unknown-job", "Global\\owner")

    with pytest.raises(RuntimeError):
        recorder.remaining_deadline_seconds()
