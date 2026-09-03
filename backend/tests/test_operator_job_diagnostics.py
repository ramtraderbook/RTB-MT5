from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from rtb.operator_jobs import diagnostics, supervisor
from rtb.storage import schema
from rtb.storage.operator_jobs import OperatorJobRepository


def test_exception_diagnostic_is_structural_and_secret_safe(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "jobs.db"
    secret = "arbitrary-secret-value"
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "professional-evidence-key")
    monkeypatch.setenv("UNRELATED_SECRET", secret)
    job_id = "a" * 32

    try:
        raise RuntimeError(f"message contains {secret}")
    except RuntimeError as error:
        diagnostics.record_exception(path, job_id, "owner_exception", error)

    data = (tmp_path / "jobs.db.operator-job-diagnostics" / f"{job_id}.json").read_bytes()
    document = json.loads(data)
    assert document["schema_version"] == diagnostics.SCHEMA_VERSION
    assert document["events"][0]["kind"] == "owner_exception"
    assert document["events"][0]["exception"] == {
        "module": "builtins", "type": "RuntimeError",
    }
    assert b"professional-evidence-key" not in data
    assert secret.encode() not in data
    assert b"message contains" not in data


def test_exception_traceback_frames_are_bounded_and_keep_newest_frame(tmp_path: Path) -> None:
    path = tmp_path / "jobs.db"
    job_id = "b" * 32

    def newest_frame() -> None:
        raise RuntimeError("not serialized")

    def nested_frame(remaining: int) -> None:
        if remaining:
            nested_frame(remaining - 1)
        else:
            newest_frame()

    try:
        nested_frame(diagnostics.MAX_FRAMES_PER_EVENT + 1)
    except RuntimeError as error:
        diagnostics.record_exception(path, job_id, "owner_exception", error)

    document = json.loads(
        (tmp_path / "jobs.db.operator-job-diagnostics" / f"{job_id}.json").read_text("utf-8")
    )
    frames = document["events"][0]["frames"]
    assert len(frames) == diagnostics.MAX_FRAMES_PER_EVENT
    assert frames[-1]["function"] == "newest_frame"


def test_replace_failures_remove_temporaries_and_are_swallowed(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "jobs.db"
    job_id = "c" * 32

    def fail_replace(_source: Path, _target: Path) -> None:
        raise OSError("replace failure")

    monkeypatch.setattr(diagnostics.os, "replace", fail_replace)
    for _ in range(3):
        diagnostics.record_event(path, job_id, "owner_absent_on_reconcile")

    directory = tmp_path / "jobs.db.operator-job-diagnostics"
    assert not list(directory.glob(".new-*"))


def test_failing_owner_leaves_a_readable_structural_trace(tmp_path: Path) -> None:
    path = tmp_path / "jobs.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    job = OperatorJobRepository(conn).create(
        kind="export", candidate_public_id="candidate", campaign_public_id=None,
        terminal_id=None, arguments=("not-the-current-python",),
    )
    conn.close()

    supervisor.run_owned_job(path, job.id, "a" * 64)

    document = json.loads(
        (tmp_path / "jobs.db.operator-job-diagnostics" / f"{job.id}.json").read_text("utf-8")
    )
    assert document["events"][-1]["kind"] == "owner_exception"
    assert document["events"][-1]["exception"]["type"] == "ValueError"


def test_reconcile_absence_emits_observational_event(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "jobs.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    job = OperatorJobRepository(conn).create(
        kind="export", candidate_public_id="candidate", campaign_public_id=None,
        terminal_id=None, arguments=("worker",),
    )
    conn.close()
    monkeypatch.setattr(
        supervisor, "OwnedProcessLauncher", lambda: type("Launcher", (), {
            "owner_exists": lambda _self, _owner: False,
        })(),
    )

    supervisor.reconcile_running_jobs(path)

    document = json.loads(
        (tmp_path / "jobs.db.operator-job-diagnostics" / f"{job.id}.json").read_text("utf-8")
    )
    assert document["events"][-1]["kind"] == "owner_absent_on_reconcile"


def test_diagnostics_are_bounded_and_keep_newest_event_and_job(tmp_path: Path) -> None:
    path = tmp_path / "jobs.db"
    for number in range(diagnostics.MAX_JOB_FILES + 1):
        diagnostics.record_event(path, f"{number:032x}", "owner_absent_on_reconcile")
    job_id = "f" * 32
    for _ in range(diagnostics.MAX_EVENTS_PER_JOB + 1):
        diagnostics.record_event(path, job_id, "owner_absent_on_reconcile")

    directory = tmp_path / "jobs.db.operator-job-diagnostics"
    document = json.loads((directory / f"{job_id}.json").read_text(encoding="utf-8"))
    assert len(document["events"]) == diagnostics.MAX_EVENTS_PER_JOB
    assert len(list(directory.glob("*.json"))) == diagnostics.MAX_JOB_FILES
    assert (directory / f"{job_id}.json").is_file()
