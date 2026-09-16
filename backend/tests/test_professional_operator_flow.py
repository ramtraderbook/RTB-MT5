from __future__ import annotations

import io
import json
import sqlite3
import sys
from pathlib import Path
from threading import Event, Thread
from unittest.mock import Mock

import pytest

from rtb.campaign_schema import campaign_creation_schema
from rtb.operator_jobs import supervisor
from rtb.operator_jobs.supervisor import (
    _validate,
    launch_job,
    reconcile_running_jobs,
    shutdown_owned_jobs,
    start_accepting_jobs,
)
from rtb.owned_process import (
    JobAccounting,
    JobMessage,
    OwnedProcessLauncher,
    OwnedProcessMetadata,
)
from rtb.process_inventory import list_terminal_processes, same_executable
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.storage.schema import apply_migrations, latest_version


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)

    class InlineDetachedOwner:
        def handoff(self, db_path: Path, job_id: str, handoff_token: str) -> None:
            supervisor.run_owned_job(db_path, job_id, handoff_token)

    monkeypatch.setattr(supervisor, "DetachedOwnerLauncher", InlineDetachedOwner)


def test_campaign_schema_derives_required_limits_defaults_and_hides_seed() -> None:
    schema = campaign_creation_schema()
    by_path = {item["path"]: item for item in schema["fields"]}

    assert schema["schema_version"] == 1
    assert by_path["limits.max_candidates"]["required"] is True
    assert by_path["robustness_config.walk_forward.n_folds"]["default"] == 5
    assert "robustness_config.monte_carlo.seed" not in by_path
    assert by_path["robustness_config.optimization.axes"]["collection"] is True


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


def _drive_arguments(tmp_path: Path) -> tuple[str, ...]:
    return (
        str(Path(sys.executable).resolve()),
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
        "--profile-sha256",
        "a" * 64,
        "--symbol",
        "EURUSD",
        "--period",
        "H1",
        "--tick-pin-terminal-dir",
        str(tmp_path.resolve()),
        "--oos-spend-confirmed",
        "true",
    )


def _export_arguments(tmp_path: Path) -> tuple[str, ...]:
    return (
        str(Path(sys.executable).resolve()),
        "-m",
        "rtb.approved",
        "--candidate-id",
        "cand-a",
        "--db",
        str((tmp_path / "db.sqlite").resolve()),
        "--dest",
        str((tmp_path / "approved").resolve()),
        "--generation-root",
        str((tmp_path / "generation").resolve()),
    )


def _future_deadline() -> str:
    return "2099-01-01T00:00:00Z"


class FakeAdapter:
    def __init__(self, *, exit_code: int = 0, assign_error: Exception | None = None) -> None:
        self.events: list[str] = []
        self.exit_code = exit_code
        self.assign_error = assign_error
        self.exists = False
        self.messages = [JobMessage("new", 42), JobMessage("exit", 42), JobMessage("empty", None)]

    def create_job(self, _name):
        self.events.append("create-job")
        return "job"

    def create_completion_port(self):
        self.events.append("create-port")
        return "port"

    def associate_completion_port(self, _job, _port, _key):
        self.events.append("associate-port")

    def create_suspended(self, _argv, *, environment=None):
        self.environment = environment
        self.events.append("create-suspended")
        return "process", "thread", 42, io.BytesIO(b"stdout"), io.BytesIO(b"stderr")

    def assign(self, _job, _process):
        self.events.append("assign")
        if self.assign_error:
            raise self.assign_error

    def resume(self, _thread):
        self.events.append("resume")

    def next_job_message(self, _port, _key, _timeout):
        self.events.append("job-message")
        return self.messages.pop(0) if self.messages else None

    def open_observation_process(self, _pid, _job):
        raise AssertionError("root must use its creation handle")

    def process_exit_code(self, _process):
        self.events.append("process-exit")
        return self.exit_code

    def job_accounting(self, _job):
        return JobAccounting(1, 0)

    def terminate_job(self, _job, _exit_code):
        self.events.append("terminate-job")

    def terminate_process(self, _process, _exit_code):
        self.events.append("terminate-process")

    def close_handle(self, handle):
        self.events.append(f"close-{handle}")

    def owner_exists(self, _name):
        return self.exists


def test_owner_contains_before_resume_and_observes_fast_exit(tmp_path: Path) -> None:
    adapter = FakeAdapter(exit_code=7)
    owned = OwnedProcessLauncher(adapter).start("Local\\owner", _drive_arguments(tmp_path))

    assert adapter.events == [
        "create-job",
        "create-port",
        "associate-port",
        "create-suspended",
        "assign",
    ]
    owned.resume()
    exit_code, stdout, stderr = owned.communicate_tree()

    assert (exit_code, stdout, stderr) == (7, "stdout", "stderr")
    assert adapter.events.index("assign") < adapter.events.index("resume")


def test_owner_setup_failure_never_resumes_and_closes_handles(tmp_path: Path) -> None:
    adapter = FakeAdapter(assign_error=RuntimeError("assign refused"))
    with pytest.raises(RuntimeError, match="assign refused"):
        OwnedProcessLauncher(adapter).start("Local\\owner", _drive_arguments(tmp_path))

    assert "resume" not in adapter.events
    assert "terminate-process" in adapter.events
    assert {"close-thread", "close-process", "close-port", "close-job"} <= set(adapter.events)


def test_owner_name_collision_never_creates_payload(tmp_path: Path) -> None:
    adapter = FakeAdapter()

    def collide(_name):
        adapter.events.append("collision")
        raise RuntimeError("owner name collision")

    adapter.create_job = collide
    with pytest.raises(RuntimeError, match="collision"):
        OwnedProcessLauncher(adapter).start("Local\\owner", _drive_arguments(tmp_path))
    assert adapter.events == ["collision"]


def test_operator_supervision_has_no_discovery_or_image_kill_surface() -> None:
    root = Path(__file__).parents[1] / "src" / "rtb"
    source = "\n".join(
        (root / relative).read_text(encoding="utf-8")
        for relative in ("owned_process.py", "operator_jobs/supervisor.py")
    )
    assert "taskkill" not in source.casefold()
    assert "process_info(" not in source
    assert "process_tree_info(" not in source
    assert ".Popen(" not in source


def test_closed_dispatcher_accepts_only_sanctioned_exact_grammars(tmp_path: Path) -> None:
    for arguments in (_drive_arguments(tmp_path), _export_arguments(tmp_path)):
        _validate(arguments)
        with pytest.raises(ValueError):
            _validate((*arguments, "--extra", "value"))
    with pytest.raises(ValueError):
        _validate((sys.executable, "-m", "rtb.unknown"))
    nul = list(_drive_arguments(tmp_path))
    nul[nul.index("EURUSD")] = "EUR\x00USD"
    with pytest.raises(ValueError, match="NUL"):
        _validate(tuple(nul))
    for flag, invalid in (
        ("--candidate-id", "."),
        ("--candidate-id", "../cand"),
        ("--symbol", "--config"),
        ("--db", "relative.db"),
    ):
        changed = list(_drive_arguments(tmp_path))
        changed[changed.index(flag) + 1] = invalid
        with pytest.raises(ValueError):
            _validate(tuple(changed))
    noncanonical_executable = list(_drive_arguments(tmp_path))
    noncanonical_executable[0] = str(Path(sys.executable).parent / "." / Path(sys.executable).name)
    if noncanonical_executable[0] != sys.executable:
        with pytest.raises(ValueError, match="current Python"):
            _validate(tuple(noncanonical_executable))


def test_v32_preserves_conflicted_v31_jobs_and_blocks_new_overlap(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "conflicted.db")
    apply_migrations(conn, target_version=31)
    conn.executemany(
        "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
        "terminal_id,arguments_json,created_at_utc) VALUES (?,'drive','running',?,?,?,'[]','now')",
        (("job-a", "cand-a", "camp-a", "term-a"), ("job-b", "cand-b", "camp-a", "term-b")),
    )
    conn.commit()
    apply_migrations(conn)

    assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version()
    assert conn.execute(
        "SELECT id,state,owner_kind,owner_name FROM operator_jobs ORDER BY id"
    ).fetchall() == [
        ("job-a", "running", "legacy-unowned", None),
        ("job-b", "running", "legacy-unowned", None),
    ]
    with pytest.raises(sqlite3.IntegrityError, match="active execution scope conflict"):
        OperatorJobRepository(conn).create(
            kind="drive",
            candidate_public_id="cand-c",
            campaign_public_id="camp-a",
            terminal_id="term-c",
            arguments=_drive_arguments(tmp_path),
            deadline_at_utc=_future_deadline(),
        )
    conn.close()


def test_v32_allows_inherited_lifecycle_transitions(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "legacy.db")
    apply_migrations(conn, target_version=31)
    conn.execute(
        "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
        "terminal_id,arguments_json,created_at_utc) VALUES "
        "('legacy','drive','queued','cand','camp','term','[]','now')"
    )
    conn.commit()
    apply_migrations(conn)
    repository = OperatorJobRepository(conn)
    repository.mark_running(
        "legacy",
        pid=9,
        process_started_at_utc="then",
        executable=sys.executable,
        fingerprint="fingerprint",
    )
    repository.finish(
        "legacy", state="lost", exit_code=None, stdout="evidence", stderr="diagnostic"
    )
    assert repository.get("legacy").state == "lost"
    conn.close()


def test_v32_trigger_refuses_concurrent_insert_and_scope_reactivation(tmp_path: Path) -> None:
    path = tmp_path / "concurrent.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    repository.create(
        kind="drive",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="term-a",
        arguments=_drive_arguments(tmp_path),
        deadline_at_utc=_future_deadline(),
    )
    competing = db.connect(path)
    with pytest.raises(sqlite3.IntegrityError, match="scope conflict"):
        OperatorJobRepository(competing).create(
            kind="drive",
            candidate_public_id="cand-b",
            campaign_public_id="camp-a",
            terminal_id="term-b",
            arguments=_drive_arguments(tmp_path),
            deadline_at_utc=_future_deadline(),
        )
    competing.rollback()
    competing.execute(
        "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
        "terminal_id,arguments_json,created_at_utc,owner_kind,owner_name,deadline_at_utc) "
        "VALUES ('terminal','drive','failed','cand-c','camp-a','term-c','[]','now',"
        "'windows-job','Local\\terminal','2099-01-01T00:00:00Z')"
    )
    competing.commit()
    with pytest.raises(sqlite3.IntegrityError, match="scope conflict"):
        competing.execute("UPDATE operator_jobs SET state='queued' WHERE id='terminal'")
    conn.close()
    competing.close()


def test_v32_refuses_clearing_ownership_while_job_is_active(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "owner-update.db")
    job = OperatorJobRepository(conn).create(
        kind="export",
        candidate_public_id="cand",
        campaign_public_id=None,
        terminal_id=None,
        arguments=_export_arguments(tmp_path),
    )
    with pytest.raises(sqlite3.IntegrityError, match="requires persisted ownership"):
        conn.execute("UPDATE operator_jobs SET owner_name=NULL WHERE id=?", (job.id,))
    conn.rollback()
    conn.close()


class ImmediateThread:
    def __init__(self, *, target, **_kwargs):
        self.target = target

    def start(self):
        self.target()


class ImmediateWithoutDeadlineWatch:
    def __init__(self, *, target, name, **_kwargs) -> None:
        self.target = target
        self.name = name
        self.ident = None

    def start(self) -> None:
        if not self.name.startswith("operator-job-deadline-"):
            self.target()


class FakeOwned:
    def __init__(
        self,
        exit_code: int,
        *,
        termination_forces_lost: bool = False,
        termination_diagnostic: str | None = None,
    ) -> None:
        self.metadata = OwnedProcessMetadata(44, "created", sys.executable, "command")
        self.exit_code = exit_code
        self.resumed = False
        self.closed = False
        self.termination_requested = False
        self.termination_applied = False
        self.termination_forces_lost = termination_forces_lost
        self.termination_diagnostic = termination_diagnostic

    def resume(self):
        self.resumed = True

    def communicate_tree(self):
        assert self.resumed
        return self.exit_code, "complete output", "diagnostic"

    def terminate_tree(self):
        self.termination_applied = True
        self.termination_forces_lost = True
        self.exit_code = 1

    def request_termination(self):
        self.termination_requested = True
        self.termination_forces_lost = True
        self.exit_code = 1

    def close(self):
        self.closed = True


@pytest.mark.parametrize(
    ("arguments_factory", "exit_code", "expected"),
    [
        (_drive_arguments, 0, "succeeded"),
        (_drive_arguments, 5, "refused"),
        (_export_arguments, 3, "refused"),
    ],
)
def test_supervisor_persists_handle_outcome(
    tmp_path: Path, monkeypatch, arguments_factory, exit_code: int, expected: str
) -> None:
    path = tmp_path / "jobs.db"
    conn = db.connect(path)
    arguments = arguments_factory(tmp_path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive" if arguments[2] == "rtb.orchestrator" else "export",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="term-a",
        arguments=arguments,
        deadline_at_utc=_future_deadline() if arguments[2] == "rtb.orchestrator" else None,
    )
    owned = FakeOwned(exit_code)
    captured_environment: dict[str, str] = {}

    class Launcher:
        def start(self, _name, _argv, *, environment=None):
            captured_environment.update(environment or {})
            return owned

    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.OwnedProcessLauncher",
        Launcher,
    )
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.threading.Thread",
        ImmediateWithoutDeadlineWatch if arguments[2] == "rtb.orchestrator" else ImmediateThread,
    )

    launch_job(path, job.id, arguments)

    outcome = repository.get(job.id)
    assert (outcome.state, outcome.exit_code, outcome.stdout) == (
        expected,
        exit_code,
        "complete output",
    )
    assert owned.closed
    if arguments[2] == "rtb.orchestrator":
        assert captured_environment["RTB_PROFESSIONAL_EVIDENCE_KEY"] == "ab" * 32
    else:
        assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in captured_environment
    conn.close()


def test_legacy_drive_without_authority_launches_with_sanitized_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "legacy-jobs.db"
    conn = db.connect(path)
    arguments = _drive_arguments(tmp_path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive",
        candidate_public_id="legacy-candidate",
        campaign_public_id="legacy-campaign",
        terminal_id="term-a",
        arguments=arguments,
        deadline_at_utc=_future_deadline(),
    )
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("RTB_OPERATOR_ENV_SENTINEL", "preserved")
    owned = FakeOwned(0)
    captured_environment: dict[str, str] = {}

    class Launcher:
        def start(self, _name, _argv, *, environment=None):
            captured_environment.update(environment or {})
            return owned

    monkeypatch.setattr("rtb.operator_jobs.supervisor.OwnedProcessLauncher", Launcher)
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.threading.Thread", ImmediateWithoutDeadlineWatch
    )

    launch_job(path, job.id, arguments)

    assert repository.get(job.id).state == "succeeded"
    assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in captured_environment
    assert captured_environment["RTB_OPERATOR_ENV_SENTINEL"] == "preserved"
    conn.close()


def test_supervisor_preserves_natural_outcome_when_shutdown_was_only_requested(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "natural-race.db"
    conn = db.connect(path)
    arguments = _export_arguments(tmp_path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="export",
        candidate_public_id="cand-a",
        campaign_public_id="camp-a",
        terminal_id="term-a",
        arguments=arguments,
    )
    owned = FakeOwned(0)
    owned.termination_requested = True
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.OwnedProcessLauncher",
        lambda: type(
            "Launcher", (), {"start": lambda _self, _name, _argv, **_kwargs: owned}
        )(),
    )
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", ImmediateThread)

    launch_job(path, job.id, arguments)

    outcome = repository.get(job.id)
    assert (outcome.state, outcome.exit_code, outcome.error) == ("succeeded", 0, None)
    conn.close()


@pytest.mark.parametrize(
    ("diagnostic", "expected_error"),
    [
        (None, "owned process termination affected the tree"),
        (
            "owned tree termination was indeterminate: observation/accounting mismatch",
            "owned tree termination was indeterminate: observation/accounting mismatch",
        ),
    ],
)
def test_supervisor_marks_applied_or_indeterminate_tree_termination_lost(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    diagnostic: str | None,
    expected_error: str,
) -> None:
    path = tmp_path / "tree-evidence.db"
    conn = db.connect(path)
    arguments = _export_arguments(tmp_path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="export",
        candidate_public_id="cand-a",
        campaign_public_id=None,
        terminal_id=None,
        arguments=arguments,
    )
    owned = FakeOwned(
        0,
        termination_forces_lost=True,
        termination_diagnostic=diagnostic,
    )
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.OwnedProcessLauncher",
        lambda: type(
            "Launcher", (), {"start": lambda _self, _name, _argv, **_kwargs: owned}
        )(),
    )
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", ImmediateThread)

    launch_job(path, job.id, arguments)

    outcome = repository.get(job.id)
    assert (outcome.state, outcome.exit_code, outcome.error) == (
        "lost",
        0,
        expected_error,
    )
    conn.close()


@pytest.mark.parametrize("failure_point", ["resume", "communicate"])
@pytest.mark.parametrize(
    ("cleanup_evidence", "expected_state", "expected_diagnostic"),
    [
        ("affected", "lost", "owned tree termination affected a process"),
        ("indeterminate", "lost", "indeterminate: accounting mismatch"),
        ("natural", "failed", None),
    ],
)
def test_supervisor_maps_exception_cleanup_from_tree_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
    cleanup_evidence: str,
    expected_state: str,
    expected_diagnostic: str | None,
) -> None:
    path = tmp_path / f"cleanup-{failure_point}-{cleanup_evidence}.db"
    conn = db.connect(path)
    arguments = _export_arguments(tmp_path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="export",
        candidate_public_id="cand-a",
        campaign_public_id=None,
        terminal_id=None,
        arguments=arguments,
    )

    class CleanupOwned(FakeOwned):
        def __init__(self) -> None:
            super().__init__(0)
            self.communicate_calls = 0

        def resume(self) -> None:
            if failure_point == "resume":
                raise RuntimeError("resume failed")
            self.resumed = True

        def communicate_tree(self) -> tuple[int, str, str]:
            self.communicate_calls += 1
            if failure_point == "communicate" and self.communicate_calls == 1:
                raise RuntimeError("first communicate failed")
            return 17, "cleanup output", "cleanup diagnostic"

        def terminate_tree(self) -> None:
            diagnostics = {
                "affected": "owned tree termination affected a process",
                "indeterminate": "owned tree termination was indeterminate: accounting mismatch",
            }
            self.termination_forces_lost = cleanup_evidence != "natural"
            self.termination_diagnostic = diagnostics.get(cleanup_evidence)

    owned = CleanupOwned()
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.OwnedProcessLauncher",
        lambda: type(
            "Launcher", (), {"start": lambda _self, _name, _argv, **_kwargs: owned}
        )(),
    )
    monkeypatch.setattr("rtb.operator_jobs.supervisor.threading.Thread", ImmediateThread)

    launch_job(path, job.id, arguments)

    outcome = repository.get(job.id)
    original_error = (
        "resume failed" if failure_point == "resume" else "first communicate failed"
    )
    assert outcome.state == expected_state
    assert outcome.exit_code == 17
    assert original_error in (outcome.error or "")
    if expected_diagnostic is not None:
        assert expected_diagnostic in (outcome.error or "")
    else:
        assert outcome.error == original_error
    conn.close()


def test_restart_owner_absence_marks_lost_without_pid_discovery(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "restart.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive",
        candidate_public_id="cand",
        campaign_public_id="camp",
        terminal_id="term",
        arguments=_drive_arguments(tmp_path),
        deadline_at_utc=_future_deadline(),
    )
    conn.close()
    launcher = type("Launcher", (), {"owner_exists": lambda _self, _name: False})
    monkeypatch.setattr("rtb.operator_jobs.supervisor.OwnedProcessLauncher", launcher)

    reconcile_running_jobs(path)

    conn = db.connect(path)
    assert OperatorJobRepository(conn).get(job.id).state == "lost"
    conn.close()


def test_requester_shutdown_does_not_signal_detached_owner_tree(
    tmp_path: Path,
) -> None:
    path = tmp_path / "shutdown.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive",
        candidate_public_id="cand",
        campaign_public_id="camp",
        terminal_id="term",
        arguments=_drive_arguments(tmp_path),
        deadline_at_utc=_future_deadline(),
    )
    owned = FakeOwned(0)
    owned.resumed = True
    key = supervisor._key(path, job.id)
    supervisor._OWNED[key] = owned

    shutdown_owned_jobs(path)

    assert owned.exit_code == 0
    assert repository.get(job.id).state == "queued"
    assert key in supervisor._OWNED
    supervisor._OWNED.pop(key)
    conn.close()


def test_new_jobs_use_machine_wide_owner_names(tmp_path: Path) -> None:
    path = tmp_path / "global-owner.db"
    conn = db.connect(path)
    job = OperatorJobRepository(conn).create(
        kind="export",
        candidate_public_id="cand",
        campaign_public_id=None,
        terminal_id=None,
        arguments=_export_arguments(tmp_path),
    )
    assert job.owner_name is not None
    assert job.owner_name.startswith("Global\\RTB-MT5-")
    conn.close()


def test_shutdown_blocks_admission_and_waits_for_pending_owner_registration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "shutdown-race.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    arguments = _export_arguments(tmp_path)
    job = repository.create(
        kind="export",
        candidate_public_id="cand",
        campaign_public_id=None,
        terminal_id=None,
        arguments=arguments,
    )
    conn.close()
    create_entered = Event()
    allow_create = Event()
    launch_closed = Event()

    class PausedOwned:
        metadata = OwnedProcessMetadata(71, "now", sys.executable, "command")
        resumed = False
        terminated = False
        termination_requested = False
        termination_diagnostic = None
        termination_forces_lost = False

        def resume(self) -> None:
            self.resumed = True

        def terminate_tree(self) -> None:
            self.terminated = True
            self.termination_forces_lost = True

        def request_termination(self) -> None:
            self.termination_requested = True
            self.terminated = True
            self.termination_forces_lost = True

        def communicate_tree(self) -> tuple[int, str, str]:
            return 1, "", ""

        def close(self) -> None:
            launch_closed.set()

    owned = PausedOwned()

    class PausedLauncher:
        def start(self, _name, _arguments, **_kwargs):
            create_entered.set()
            assert allow_create.wait(5)
            return owned

    monkeypatch.setattr(supervisor, "OwnedProcessLauncher", PausedLauncher)
    start_accepting_jobs(path)
    allow_create.set()
    launch_job(path, job.id, arguments)
    assert create_entered.wait(5)

    shutdown = Thread(target=shutdown_owned_jobs, args=(path,))
    shutdown.start()
    shutdown.join(0.1)
    assert not shutdown.is_alive()
    allow_create.set()
    shutdown.join(5)

    assert not shutdown.is_alive()
    assert launch_closed.wait(5)
    assert owned.terminated is False
    assert owned.resumed is True
    checked = db.connect(path)
    assert OperatorJobRepository(checked).get(job.id).state == "failed"
    checked.close()

    with pytest.raises(RuntimeError, match="closing this database"):
        launch_job(path, "later", arguments)


def test_late_detached_owner_refuses_requester_timed_out_queued_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "late-owner.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn)
    arguments = _export_arguments(tmp_path)
    job = repository.create(
        kind="export", candidate_public_id="cand", campaign_public_id=None,
        terminal_id=None, arguments=arguments,
    )
    repository.finish(
        job.id, state="failed", exit_code=None, stdout="", stderr="",
        error="detached owner handoff timed out before admission",
    )
    started: list[bool] = []

    class Launcher:
        def start(self, *_args, **_kwargs):
            started.append(True)
            raise AssertionError("late owner must not create a payload")

    monkeypatch.setattr(supervisor, "OwnedProcessLauncher", Launcher)
    supervisor.run_owned_job(path, job.id, "a" * 64)

    assert started == []
    assert repository.get(job.id).state == "failed"
    conn.close()
