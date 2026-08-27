"""Focused coverage for operator-job listing and durable terminal notices."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.operator_jobs.notifications import (
    NOTIFIABLE_TERMINAL_JOB_STATES,
    read_terminal_notification,
)
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobProgressRepository, OperatorJobRepository


def _client(path: Path) -> TestClient:
    return TestClient(create_app(ApiSettings(
        db_path=path, registry_path=path.with_suffix(".yaml")
    )), base_url="http://127.0.0.1")


def _job(repository: OperatorJobRepository, candidate: str):
    return repository.create(
        kind="export", candidate_public_id=candidate, campaign_public_id="camp-test",
        terminal_id=None, arguments=("python",), owner_kind="windows-job",
    )


def test_list_is_byte_for_byte_read_only_and_includes_latest_nullable_progress(
    tmp_path: Path,
) -> None:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn, terminal_notification_emitter=lambda _job: None)
    without_progress = _job(repository, "cand-none")
    with_progress = _job(repository, "cand-progress")
    repository.mark_running(
        with_progress.id, pid=123, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="C:/python.exe", fingerprint="fingerprint",
    )
    progress = OperatorJobProgressRepository(conn)
    progress.append(
        with_progress.id, activity_id="phase-1", phase="MT5_EXECUTION",
        completed_units=0, total_units=10, unit="passes", at_utc="2026-01-01T00:00:01Z",
    )
    progress.append(
        with_progress.id, activity_id="phase-1", phase="MT5_EXECUTION",
        completed_units=7, total_units=10, unit="passes", at_utc="2026-01-01T00:00:02Z",
    )
    conn.close()
    before = path.read_bytes()

    response = _client(path).get("/operator-jobs?candidate=cand-progress&state=running")

    assert response.status_code == 200
    assert path.read_bytes() == before
    body = response.json()
    assert [item["job_id"] for item in body["items"]] == [with_progress.id]
    assert {
        field: body["items"][0][field]
        for field in ("phase", "completed_units", "total_units", "unit", "recorded_at_utc")
    } == {"phase": "MT5_EXECUTION", "completed_units": 7, "total_units": 10,
          "unit": "passes", "recorded_at_utc": "2026-01-01T00:00:02Z"}
    all_items = _client(path).get("/operator-jobs").json()["items"]
    without = next(item for item in all_items if item["job_id"] == without_progress.id)
    assert all(without[field] is None for field in (
        "phase", "completed_units", "total_units", "unit", "recorded_at_utc",
    ))


def test_list_keyset_pagination_is_stable_under_newer_insertions(tmp_path: Path) -> None:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn, terminal_notification_emitter=lambda _job: None)
    older = _job(repository, "cand-old")
    newer = _job(repository, "cand-new")
    conn.execute(
        "UPDATE operator_jobs SET created_at_utc=? WHERE id=?",
        ("2026-01-01T00:00:00Z", older.id),
    )
    conn.execute(
        "UPDATE operator_jobs SET created_at_utc=? WHERE id=?",
        ("2026-01-02T00:00:00Z", newer.id),
    )
    conn.commit()
    conn.close()
    client = _client(path)
    first = client.get("/operator-jobs?limit=1").json()
    assert [item["job_id"] for item in first["items"]] == [newer.id]

    conn = sqlite3.connect(path)
    inserted = _job(
        OperatorJobRepository(conn, terminal_notification_emitter=lambda _job: None),
        "cand-inserted",
    )
    conn.execute(
        "UPDATE operator_jobs SET created_at_utc=? WHERE id=?",
        ("2026-01-03T00:00:00Z", inserted.id),
    )
    conn.commit()
    conn.close()

    second = client.get(f"/operator-jobs?limit=1&cursor={first['next_cursor']}").json()
    assert [item["job_id"] for item in second["items"]] == [older.id]
    assert inserted.id not in {newer.id, older.id}


TERMINAL_SCENARIOS = {state: state for state in NOTIFIABLE_TERMINAL_JOB_STATES}


@pytest.mark.parametrize("expected_state", sorted(TERMINAL_SCENARIOS))
def test_every_derived_notifiable_terminal_state_emits(
    tmp_path: Path, expected_state: str,
) -> None:
    assert set(TERMINAL_SCENARIOS) == set(NOTIFIABLE_TERMINAL_JOB_STATES)
    path = tmp_path / f"{expected_state}.db"
    conn = db.connect(path)
    observed = []
    repository = OperatorJobRepository(
        conn, terminal_notification_emitter=lambda job: observed.append(job)
    )
    job = _job(repository, "cand-terminal")

    repository.finish(
        job.id, state=TERMINAL_SCENARIOS[expected_state], exit_code=0, stdout="", stderr=""
    )

    assert repository.get(job.id).state == expected_state
    assert [item.state for item in observed] == [expected_state]
    conn.close()


def test_non_notifiable_transitions_are_silent(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "silent.db")
    observed = []
    repository = OperatorJobRepository(
        conn, terminal_notification_emitter=lambda job: observed.append(job)
    )
    running = _job(repository, "cand-running")
    repository.mark_running(
        running.id, pid=123, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="C:/python.exe", fingerprint="fingerprint",
    )
    refused = _job(repository, "cand-refused")
    repository.finish(refused.id, state="refused", exit_code=3, stdout="", stderr="")
    assert observed == []
    conn.close()


def test_emitter_exception_cannot_roll_back_terminal_state(tmp_path: Path) -> None:
    path = tmp_path / "failure.db"
    conn = db.connect(path)

    def fail(_job) -> None:
        raise OSError("notification volume unavailable")

    repository = OperatorJobRepository(conn, terminal_notification_emitter=fail)
    job = _job(repository, "cand-failure")
    repository.finish(job.id, state="failed", exit_code=1, stdout="", stderr="")
    conn.close()
    reopened = sqlite3.connect(path)
    assert reopened.execute("SELECT state FROM operator_jobs WHERE id=?", (job.id,)).fetchone() == (
        "failed",
    )
    reopened.close()


def test_notice_survives_producer_connection_restart(tmp_path: Path) -> None:
    path = tmp_path / "restart.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    job = _job(repository, "cand-restart")
    repository.finish(job.id, state="succeeded", exit_code=0, stdout="", stderr="")
    conn.close()

    assert read_terminal_notification(path, job.id)["state"] == "succeeded"
