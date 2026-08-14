from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from rtb.campaign_schema import campaign_creation_schema
from rtb.operator_jobs.supervisor import (
    _validate,
    launch_job,
    reconcile_job,
    reconcile_running_jobs,
)
from rtb.process_inventory import (
    ProcessInfo,
    list_terminal_processes,
    process_fingerprint,
    same_executable,
)
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.storage.schema import apply_migrations


def test_campaign_schema_derives_required_limits_defaults_and_hides_seed() -> None:
    schema = campaign_creation_schema()
    by_path = {item["path"]: item for item in schema["fields"]}

    assert schema["schema_version"] == 1
    assert by_path["limits.max_candidates"]["required"] is True
    assert by_path["robustness_config.walk_forward.n_folds"]["default"] == 5
    assert "robustness_config.monte_carlo.seed" not in by_path
    assert by_path["robustness_config.optimization.axes"]["collection"] is True
    assert by_path["robustness_config.monte_carlo.methods"]["item_kind"] == "string"
    assert by_path["robustness_config.monte_carlo.methods"]["default"] == (
        "cost", "reorder", "bootstrap", "dropout"
    )
    assert by_path["robustness_config.monte_carlo.ruin_threshold_pct"]["default_literal"] == "50.0"
    assert "default" not in by_path["robustness_config.monte_carlo.risk_of_ruin_ceiling"]


def test_process_inventory_is_read_only_and_classifies_executable(monkeypatch) -> None:
    completed = Mock(
        returncode=0,
        stdout=json.dumps(
            {
                "ProcessId": 41,
                "ExecutablePath": "C:/MT5/Research-01/terminal64.exe",
                "CommandLine": "terminal64.exe /portable",
            }
        ),
    )
    run = Mock(return_value=completed)
    monkeypatch.setattr("rtb.process_inventory.subprocess.run", run)

    rows = list_terminal_processes()

    assert rows[0].pid == 41
    assert same_executable(rows[0].executable_path, "c:/mt5/research-01/terminal64.exe")
    assert run.call_args.kwargs["shell"] is False
    assert not hasattr(rows[0], "kill")


def test_operator_job_repository_enforces_one_active_drive_per_terminal(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "jobs.db")
    repository = OperatorJobRepository(conn)
    arguments = ("python", "-m", "rtb.orchestrator")
    repository.create(
        kind="drive",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="research_01",
        arguments=arguments,
    )

    with pytest.raises(sqlite3.IntegrityError):
        repository.create(
            kind="drive",
            candidate_public_id="cand-b",
            campaign_public_id="camp-a",
            terminal_id="research_01",
            arguments=arguments,
        )


def test_migration_31_is_additive_and_declares_durable_identity(tmp_path: Path) -> None:
    path = tmp_path / "migration.db"
    conn = sqlite3.connect(path)
    apply_migrations(conn, target_version=30)
    conn.execute(
        "INSERT INTO campaigns (campaign_id, spec_json, limits_json, "
        "train_start_utc, train_end_utc, validation_start_utc, "
        "validation_end_utc, oos_start_utc, oos_end_utc, created_at_utc) "
        "VALUES ('legacy', '{}', '{}', 'a', 'b', 'c', 'd', 'e', 'f', 'g')"
    )
    conn.commit()

    apply_migrations(conn)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(operator_jobs)")}
    assert {"process_started_at_utc", "command_fingerprint", "result_path"} <= columns
    assert conn.execute("SELECT campaign_id FROM campaigns").fetchone()[0] == "legacy"
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 31


def _drive_arguments(tmp_path: Path) -> tuple[str, ...]:
    return (
        sys.executable,
        "-m",
        "rtb.orchestrator",
        "--candidate-id",
        "cand-a",
        "--db",
        str((tmp_path / "db.sqlite").resolve()),
        "--registry",
        str((tmp_path / "terminals.yaml").resolve()),
        "--terminal-id",
        "research_01",
        "--config",
        str((tmp_path / "pipeline.json").resolve()),
        "--symbol",
        "EURUSD",
        "--period",
        "H1",
        "--tick-pin-terminal-dir",
        str(tmp_path.resolve()),
    )


def test_closed_dispatcher_accepts_only_the_exact_drive_grammar(tmp_path: Path) -> None:
    arguments = _drive_arguments(tmp_path)
    _validate(arguments)
    with pytest.raises(ValueError):
        _validate((*arguments, "--extra", "value"))
    with pytest.raises(ValueError):
        _validate(tuple("../cand" if value == "cand-a" else value for value in arguments))


def test_fingerprint_mismatch_is_reconciled_to_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = db.connect(tmp_path / "reconcile.db")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="research_01",
        arguments=_drive_arguments(tmp_path),
    )
    repository.mark_running(
        job.id,
        pid=42,
        process_started_at_utc="old",
        executable=sys.executable,
        fingerprint="old-fingerprint",
    )
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.process_info",
        lambda _pid: ProcessInfo(42, sys.executable, "different", "new"),
    )

    reconcile_job(repository, job.id)

    assert repository.get(job.id).state == "lost"


def test_startup_reconciles_abandoned_queued_job_without_inspecting_a_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "queued.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="research_01",
        arguments=_drive_arguments(tmp_path),
    )
    conn.close()
    process_lookup = Mock()
    monkeypatch.setattr("rtb.operator_jobs.supervisor.process_info", process_lookup)

    reconcile_running_jobs(path)

    conn = db.connect(path)
    try:
        repository = OperatorJobRepository(conn)
        assert repository.get(job.id).state == "lost"
        repository.create(
            kind="drive",
            candidate_public_id="cand-b",
            campaign_public_id="camp-a",
            terminal_id="research_01",
            arguments=_drive_arguments(tmp_path),
        )
    finally:
        conn.close()
    process_lookup.assert_not_called()


@pytest.mark.parametrize(("exit_code", "expected"), [(0, "succeeded"), (5, "refused")])
def test_supervisor_persists_output_and_terminal_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int, expected: str
) -> None:
    path = tmp_path / f"supervisor-{exit_code}.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    arguments = _drive_arguments(tmp_path)
    job = repository.create(
        kind="drive",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="research_01",
        arguments=arguments,
    )

    class Process:
        pid = 44
        returncode = exit_code

        def communicate(self):
            return ("complete output", "diagnostic")

    class ImmediateThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    identity = ProcessInfo(44, sys.executable, "command", "created")
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.subprocess.Popen", lambda *_a, **_k: Process()
    )
    monkeypatch.setattr("rtb.operator_jobs.supervisor.process_info", lambda _pid: identity)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", ImmediateThread)

    launch_job(path, job.id, arguments)

    outcome = repository.get(job.id)
    assert outcome.state == expected
    assert outcome.stdout == "complete output"
    assert outcome.stderr == "diagnostic"
    assert outcome.command_fingerprint == process_fingerprint(identity)


class _ImmediateThread:
    def __init__(self, *, target, **_kwargs):
        self.target = target

    def start(self):
        self.target()


class _ControlledProcess:
    pid = 55

    def __init__(self, returncode=None):
        self.returncode = returncode
        self.killed = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9

    def communicate(self):
        return ("captured output", "captured diagnostic")


def _queued_job(tmp_path: Path):
    path = tmp_path / "failure.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="cand-a", campaign_public_id="camp-a",
        terminal_id="research_01", arguments=_drive_arguments(tmp_path),
    )
    return path, conn, repository, job


def test_inventory_exception_terminates_and_reaps_only_spawned_child(tmp_path, monkeypatch):
    path, conn, repository, job = _queued_job(tmp_path)
    process = _ControlledProcess()
    monkeypatch.setattr("rtb.operator_jobs.supervisor.subprocess.Popen", lambda *_a, **_k: process)
    inventory = Mock(side_effect=OSError("inventory"))
    monkeypatch.setattr("rtb.operator_jobs.supervisor.process_info", inventory)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", _ImmediateThread)
    launch_job(path, job.id, _drive_arguments(tmp_path))
    outcome = repository.get(job.id)
    assert process.killed is True
    assert (outcome.state, outcome.exit_code, outcome.stdout) == ("failed", -9, "captured output")
    conn.close()


def test_fast_exit_records_real_output_and_exit_code_without_kill(tmp_path, monkeypatch):
    path, conn, repository, job = _queued_job(tmp_path)
    process = _ControlledProcess(7)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.subprocess.Popen", lambda *_a, **_k: process)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.process_info", lambda _pid: None)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", _ImmediateThread)
    launch_job(path, job.id, _drive_arguments(tmp_path))
    outcome = repository.get(job.id)
    assert process.killed is False
    assert (outcome.state, outcome.exit_code) == ("failed", 7)
    assert outcome.stderr == "captured diagnostic"
    conn.close()


def test_mark_running_cas_failure_terminates_spawned_child(tmp_path, monkeypatch):
    path, conn, repository, job = _queued_job(tmp_path)
    repository.mark_lost(job.id, error="cancelled")
    process = _ControlledProcess()
    identity = ProcessInfo(process.pid, sys.executable, "command", "created")
    monkeypatch.setattr("rtb.operator_jobs.supervisor.subprocess.Popen", lambda *_a, **_k: process)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.process_info", lambda _pid: identity)
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", _ImmediateThread)
    launch_job(path, job.id, _drive_arguments(tmp_path))
    assert process.killed is True
    assert repository.get(job.id).state == "lost"
    conn.close()


@pytest.mark.parametrize(
    "arguments",
    [
        ("python", "-m", "os"),
        ("python", "-m", "rtb.orchestrator", "bad\x00flag"),
        ("python",),
    ],
)
def test_dispatcher_rejects_unknown_roots_and_nul(arguments: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        _validate(arguments)
