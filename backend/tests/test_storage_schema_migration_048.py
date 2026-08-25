from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.operator_jobs import OperatorJobRepository


def _legacy_job(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
        "terminal_id,arguments_json,created_at_utc,owner_kind,owner_name,action) "
        "VALUES ('legacy','export','succeeded','candidate',NULL,NULL,'[]','2026-01-01Z',"
        "'windows-job','Global\\legacy','export')"
    )
    conn.commit()


def test_migration_048_preserves_jobs_and_adds_truthful_kind_and_clock_columns() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=47)
    _legacy_job(conn)

    assert schema.apply_migrations(conn, target_version=48) == 48
    assert conn.execute(
        "SELECT id,kind,state,deadline_at_utc,heartbeat_at_utc FROM operator_jobs"
    ).fetchone() == ("legacy", "export", "succeeded", None, None)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(operator_jobs)")}
    assert {"deadline_at_utc", "heartbeat_at_utc"} <= columns
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='operator_jobs'"
    ).fetchone()[0]
    assert "'staged_execution'" in sql
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,arguments_json,"
            "created_at_utc) VALUES ('bad','unknown','failed','candidate','[]','now')"
        )


def test_staged_job_requires_deadline_and_heartbeat_advances_only_while_running() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)
    repository = OperatorJobRepository(conn)
    common = dict(
        kind="staged_execution", candidate_public_id="candidate",
        campaign_public_id="campaign", terminal_id="research_01",
        arguments=("python", "-m", "worker"),
    )
    with pytest.raises(ValueError, match="future durable deadline"):
        repository.create(**common)
    job = repository.create(**common, deadline_at_utc="2099-01-01T00:00:00Z")
    assert job.deadline_at_utc == "2099-01-01T00:00:00Z"
    repository.mark_running(
        job.id, pid=7, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    running = repository.get(job.id)
    assert running.state == "running" and running.heartbeat_at_utc is not None
    assert repository.heartbeat(job.id, at_utc="2098-01-01T00:00:00Z") is True
    assert repository.heartbeat(job.id, at_utc="2097-01-01T00:00:00Z") is False
    repository.finish(job.id, state="failed", exit_code=1, stdout="", stderr="")
    assert repository.heartbeat(job.id, at_utc="2098-02-01T00:00:00Z") is False
    with pytest.raises(sqlite3.IntegrityError, match="deadline is immutable"):
        conn.execute(
            "UPDATE operator_jobs SET deadline_at_utc='2099-02-01T00:00:00Z' WHERE id=?",
            (job.id,),
        )


def test_staged_execution_and_drive_share_terminal_campaign_candidate_exclusivity() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn)
    repository = OperatorJobRepository(conn)
    repository.create(
        kind="staged_execution", candidate_public_id="candidate",
        campaign_public_id="campaign", terminal_id="research_01", arguments=("worker",),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    with pytest.raises(sqlite3.IntegrityError, match="execution scope conflict"):
        repository.create(
            kind="drive", candidate_public_id="other", campaign_public_id="other-campaign",
            terminal_id="research_01", arguments=("drive",),
            deadline_at_utc="2099-01-01T00:00:00Z",
        )
