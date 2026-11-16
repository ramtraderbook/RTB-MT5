"""Tester journal retention (odd/tasks/tester-log-retention.md, S1-S4)."""

from __future__ import annotations

import itertools
import os
from datetime import date
from pathlib import Path

import pytest

from rtb import tester_log_retention as retention
from rtb.tester_log_retention import KEEP_DAYS, prune_tester_logs

TODAY = date(2026, 11, 11)


_MTIMES = itertools.count(1_000_000)


def _touch(path: Path, size: int = 3) -> Path:
    """Create a file whose mtime is strictly later than every earlier ``_touch``,
    so "written later" means "newer" regardless of filesystem timestamp resolution."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    stamp = next(_MTIMES) * 1_000_000_000
    os.utime(path, ns=(stamp, stamp))
    return path


@pytest.fixture
def terminal(tmp_path: Path) -> Path:
    return tmp_path / "Research-01"


def _dirs(terminal: Path) -> tuple[Path, Path, Path]:
    return (
        terminal / "Tester" / "logs",
        terminal / "Tester" / "Agent-127.0.0.1-3000" / "logs",
        terminal / "Tester" / "Agent-127.0.0.1-3000" / "logs" / "archive",
    )


def test_keep_days_is_two() -> None:
    assert KEEP_DAYS == 2


def test_deletes_only_names_older_than_today_minus_two_in_all_three_dirs(terminal: Path) -> None:
    deleted, kept = [], []
    for directory in _dirs(terminal):
        deleted.append(_touch(directory / "20261108.log", 5))
        kept += [
            _touch(directory / "20261109.log"),
            _touch(directory / "20261110.log"),
            _touch(directory / "20261111.log"),
            _touch(directory / "20261112.log"),
        ]

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == tuple(sorted(deleted))
    assert result.bytes_freed == 15
    assert result.failures == ()
    assert all(not path.exists() for path in deleted)
    assert all(path.exists() for path in kept)


def test_archive_style_names_follow_the_same_date_rule(terminal: Path) -> None:
    archive = _dirs(terminal)[2]
    old = _touch(archive / "20261105-pre-donchian-mid-h1-091523.log")
    recent = _touch(archive / "20261110-pre-smart-ind-h4-031827.log")

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == (old,)
    assert recent.exists()


def test_non_matching_names_and_deeper_files_are_never_touched(terminal: Path) -> None:
    logs = _dirs(terminal)[0]
    untouched = [
        _touch(logs / "2026111.log"),
        _touch(logs / "20261399.log"),
        _touch(logs / "20260230.log"),
        _touch(logs / "foo.log"),
        _touch(logs / "20261101.txt"),
        _touch(logs / "20261101 copy.log"),
        _touch(logs / "nested" / "20261101.log"),
        _touch(terminal / "Tester" / "20261101.log"),
        _touch(terminal / "logs" / "20261101.log"),
        _touch(terminal / "Bases" / "20261101.log"),
    ]
    (logs / "20261101-dir.log").mkdir()

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert result.failures == ()
    assert all(path.exists() for path in untouched)
    assert (logs / "20261101-dir.log").is_dir()


def test_missing_directories_are_a_clean_no_op(terminal: Path) -> None:
    result = prune_tester_logs(terminal, local_today=TODAY)
    assert (result.deleted, result.bytes_freed, result.failures) == ((), 0, ())


def test_a_per_file_failure_is_recorded_and_the_rest_still_deleted(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs = _dirs(terminal)[0]
    locked = _touch(logs / "20261101.log")
    other = _touch(logs / "20261102.log")
    _touch(logs / "20261111.log")
    real_delete = retention._delete_candidate

    def delete(path: Path, expected_directory: str) -> int:
        if path == locked:
            raise PermissionError("in use")
        return real_delete(path, expected_directory)

    monkeypatch.setattr(retention, "_delete_candidate", delete)

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == (other,)
    assert [path for path, _ in result.failures] == [locked]
    assert "PermissionError" in result.failures[0][1]
    assert locked.exists()
    assert not other.exists()


def _symlink_or_skip(link: Path, target: Path, *, directory: bool) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation not permitted: {exc}")


def test_a_symlinked_log_file_is_not_deleted_or_followed(terminal: Path, tmp_path: Path) -> None:
    target = _touch(tmp_path / "outside" / "precious.log")
    link = _dirs(terminal)[0] / "20261101.log"
    _symlink_or_skip(link, target, directory=False)

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert target.exists()
    assert os.path.lexists(link)


def test_a_symlinked_logs_directory_is_not_scanned(terminal: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    target = _touch(outside / "20261101.log")
    _symlink_or_skip(_dirs(terminal)[0], outside, directory=True)

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert target.exists()


def test_a_directory_listing_failure_is_recorded_not_raised(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs = _dirs(terminal)[0]
    _touch(logs / "20261101.log")
    _touch(logs / "20261111.log")

    def scandir(path):
        raise PermissionError("denied")

    monkeypatch.setattr(retention.os, "scandir", scandir)

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert result.failures
    assert (logs / "20261101.log").exists()


# --- orchestrator hook (S3) -------------------------------------------------

_DRIVE_ARGS = [
    "--candidate-id", "candidate", "--db", "test.db", "--registry", "terminals.yaml",
    "--terminal-id", "research_01", "--config", "pipeline.json", "--symbol", "EURUSD",
    "--period", "H1", "--tick-pin-terminal-dir", "ticks", "--oos-spend-confirmed", "true",
]


def _running(*executables: str):
    from types import SimpleNamespace

    return lambda: tuple(SimpleNamespace(executable_path=path) for path in executables)


def _proc(pid: int, parent: int, command: str, executable: str = "C:/py/python.exe"):
    from types import SimpleNamespace

    return SimpleNamespace(
        pid=pid, parent_pid=parent, command_line=command, executable_path=executable
    )


def _only_this_drive():
    return [_proc(os.getpid(), 0, "python -m pytest")]


def _drive_until_db_refusal(
    monkeypatch: pytest.MonkeyPatch, terminal: Path, inventory=None, python_processes=None
):
    from types import SimpleNamespace

    from rtb.orchestrator import __main__ as orchestrator_main

    monkeypatch.setattr(orchestrator_main, "_preflight_db_path", lambda _path: None)
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda _path: object())
    monkeypatch.setattr(
        orchestrator_main,
        "_approve",
        lambda *_args: SimpleNamespace(path=str(terminal / "terminal64.exe")),
    )
    monkeypatch.setattr(
        orchestrator_main, "_preflight_professional_evidence_authority", lambda *_args: None
    )
    monkeypatch.setattr(orchestrator_main, "list_terminal_processes", inventory or _running())
    monkeypatch.setattr(
        orchestrator_main, "list_processes", python_processes or _only_this_drive
    )
    monkeypatch.setattr(orchestrator_main, "list_process_names", lambda: {})

    def refuse(_path):
        raise orchestrator_main._Refusal("db refused for the test")

    monkeypatch.setattr(orchestrator_main, "_connect_db", refuse)
    return orchestrator_main


def test_the_drive_prunes_a_quiet_terminal_and_keeps_its_outcome(
    terminal: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = _touch(_dirs(terminal)[0] / "20000101.log")
    today = _touch(_dirs(terminal)[0] / f"{date.today():%Y%m%d}.log")
    orchestrator_main = _drive_until_db_refusal(
        monkeypatch, terminal, _running("C:/MT5/Darwinex-Demo/terminal64.exe")
    )

    document, status = orchestrator_main._drive(_DRIVE_ARGS)

    assert not old.exists()
    assert today.exists()
    assert document["kind"] == "REFUSED"
    assert "db refused for the test" in document["failure"]
    assert capsys.readouterr().out == ""

    monkeypatch.setattr(
        orchestrator_main,
        "prune_tester_logs",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert orchestrator_main._drive(_DRIVE_ARGS) == (document, status)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "busy",
    ["terminal-running", "inventory-fails", "path-unreadable", "recent-journal",
     "journal-unreadable", "other-orchestrator", "python-inventory-fails"],
)
def test_the_drive_never_prunes_a_terminal_that_is_not_quiet(
    terminal: Path, monkeypatch: pytest.MonkeyPatch, busy: str
) -> None:
    old = _touch(_dirs(terminal)[0] / "20000101.log")
    newest = _touch(_dirs(terminal)[0] / f"{date.today():%Y%m%d}.log")
    inventory = _running()
    if busy == "terminal-running":
        inventory = _running(str(terminal / "terminal64.exe"))
    elif busy == "inventory-fails":
        def inventory():
            raise RuntimeError("inventory failed")
    elif busy == "path-unreadable":
        inventory = _running(None)
    elif busy == "recent-journal":
        os.utime(newest)
    python_processes = None
    if busy == "other-orchestrator":
        def python_processes():
            return _only_this_drive() + [
                _proc(999_999_001, 1, "python.exe -m rtb.orchestrator --candidate-id other"),
            ]
    elif busy == "python-inventory-fails":
        def python_processes():
            raise RuntimeError("inventory failed")
    orchestrator_main = _drive_until_db_refusal(
        monkeypatch, terminal, inventory, python_processes
    )
    if busy == "journal-unreadable":
        def unreadable(_terminal):
            raise PermissionError("denied")

        monkeypatch.setattr(orchestrator_main, "newest_journal_mtime_ns", unreadable)
    calls: list[object] = []
    monkeypatch.setattr(orchestrator_main, "prune_tester_logs", lambda *a, **k: calls.append(a))

    document, _status = orchestrator_main._drive(_DRIVE_ARGS)

    assert calls == []
    assert old.exists()
    assert document["kind"] == "REFUSED"


def test_an_approval_without_a_path_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    calls: list[object] = []
    monkeypatch.setattr(orchestrator_main, "prune_tester_logs", lambda *a, **k: calls.append(a))
    orchestrator_main._prune_tester_journals(object())
    assert calls == []


# --- verifier round 1 regressions ---------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="NTFS junction regression")
@pytest.mark.parametrize("location", ["root", "tester", "agent-logs"])
def test_retention_never_traverses_ancestor_junctions(
    terminal: Path, tmp_path: Path, location: str
) -> None:
    import hashlib
    import subprocess

    outside = tmp_path / "outside"
    if location == "root":
        link = terminal
        victim = _touch(outside / "Tester/logs/20261101.log")
        _touch(outside / "Tester/logs/20261111.log")
    elif location == "tester":
        link = terminal / "Tester"
        victim = _touch(outside / "logs/20261101.log")
        _touch(outside / "logs/20261111.log")
    else:
        link = terminal / "Tester/Agent-probe/logs"
        victim = _touch(outside / "archive/20261101.log")
        _touch(outside / "archive/20261111.log")

    link.parent.mkdir(parents=True, exist_ok=True)
    before = hashlib.sha256(victim.read_bytes()).digest()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
        check=True, capture_output=True, text=True,
    )
    assert link.is_junction()

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert victim.exists()
    assert hashlib.sha256(victim.read_bytes()).digest() == before


def test_the_most_recently_modified_log_is_always_kept(terminal: Path) -> None:
    logs = _dirs(terminal)[0]
    older = _touch(logs / "20261101.log")
    newest = _touch(logs / "20261102.log")
    os.utime(older, ns=(1_000_000_000, 1_000_000_000))

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == (older,)
    assert newest.exists()


def test_retention_preserves_watchdog_diagnostic_evidence(terminal: Path) -> None:
    from types import SimpleNamespace

    from rtb.operator_jobs.watchdog import _log_tails

    _touch(terminal / "Tester/logs/20261101.log")
    _touch(terminal / "Tester/Agent-127.0.0.1-3000/logs/20261101.log")
    job = SimpleNamespace(arguments=("--tick-pin-terminal-dir", str(terminal)))
    before = _log_tails(job)
    assert before

    prune_tester_logs(terminal, local_today=TODAY)

    assert _log_tails(job) == before


def test_directory_inspection_failure_is_reported(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    victim = _touch(terminal / "Tester/logs/20261101.log")
    _touch(terminal / "Tester/logs/20261111.log")
    before = hashlib.sha256(victim.read_bytes()).digest()
    real_lstat = retention.os.lstat

    def denied(path, *args, **kwargs):
        if Path(path) == victim.parent:
            raise PermissionError("inspection denied")
        return real_lstat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(retention.os, "lstat", denied)
        result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert any(path == victim.parent for path, _ in result.failures)
    assert hashlib.sha256(victim.read_bytes()).digest() == before


# --- verifier round 2 regressions ---------------------------------------------


def test_newest_protection_matches_watchdog_with_a_symlink(
    terminal: Path, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from rtb.operator_jobs.watchdog import _log_tails

    logs = terminal / "Tester/logs"
    selected = _touch(logs / "20261101.log")
    target = _touch(tmp_path / "older-diagnostic.txt")
    selected.write_bytes(b"latest diagnostic")
    target.write_bytes(b"older diagnostic")
    os.utime(selected, ns=(200_000_000_000, 200_000_000_000))
    os.utime(target, ns=(100_000_000_000, 100_000_000_000))
    link = logs / "alias.log"
    _symlink_or_skip(link, target, directory=False)
    assert link.lstat().st_mtime_ns > selected.stat().st_mtime_ns

    job = SimpleNamespace(arguments=("--tick-pin-terminal-dir", str(terminal)))
    before = _log_tails(job)
    assert before[0]["path"] == "Tester/logs/20261101.log"

    prune_tester_logs(terminal, local_today=TODAY)

    assert selected.exists()
    assert _log_tails(job) == before


def test_mtime_inspection_failure_is_reported_and_blocks_that_directory(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs = terminal / "Tester/logs"
    victim = _touch(logs / "20261101.log")
    other = _touch(logs / "20261102.log")
    _touch(logs / "20261111.log")
    real_scandir = retention.os.scandir

    class Entry:
        def __init__(self, entry):
            self.name = entry.name
            self.path = entry.path
            self.entry = entry

        def stat(self, *args, **kwargs):
            if self.name == victim.name:
                raise PermissionError("mtime denied")
            return self.entry.stat(*args, **kwargs)

    def scan(path):
        if Path(path) != logs:
            return real_scandir(path)
        with real_scandir(path) as entries:
            return iter([Entry(entry) for entry in entries])

    with monkeypatch.context() as patch:
        patch.setattr(retention.os, "scandir", scan)
        result = prune_tester_logs(terminal, local_today=TODAY)

    assert any(
        path == victim and "PermissionError" in error for path, error in result.failures
    )
    assert result.deleted == ()
    assert victim.exists() and other.exists()


@pytest.mark.parametrize("target_stamp", [100, 200, 300])
def test_watchdog_symlink_target_mtime_orderings(
    terminal: Path, tmp_path: Path, target_stamp: int
) -> None:
    import hashlib
    from types import SimpleNamespace

    from rtb.operator_jobs.watchdog import _log_tails

    logs = terminal / "Tester/logs"
    regular = _touch(logs / "20261101.log")
    expendable = _touch(logs / "20261031.log")
    target = _touch(tmp_path / "external.txt")
    target.write_bytes(b"external diagnostic")
    for path, stamp in ((regular, 200), (expendable, 50), (target, target_stamp)):
        os.utime(path, ns=(stamp * 10**9, stamp * 10**9))
    link = logs / "alias.log"
    _symlink_or_skip(link, target, directory=False)
    target_hash = hashlib.sha256(target.read_bytes()).digest()
    job = SimpleNamespace(arguments=("--tick-pin-terminal-dir", str(terminal)))
    before = _log_tails(job)

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert _log_tails(job) == before
    assert regular.exists() == (target_stamp <= 200)
    assert not expendable.exists()
    assert link.is_symlink()
    assert hashlib.sha256(target.read_bytes()).digest() == target_hash
    assert result.failures == ()


def test_swapped_ancestor_after_scan_preserves_outside_file(
    terminal: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    logs = _dirs(terminal)[0]
    _touch(logs / "20261101.log")
    _touch(logs / "20261111.log")
    outside = tmp_path / "outside"
    victim = _touch(outside / "20261101.log")
    before = victim.read_bytes()
    real_newest = retention._newest_logs

    def swap(entries, failures):
        result = real_newest(entries, failures)
        logs.rename(logs.with_name("original-logs"))
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(logs), str(outside)],
                           check=True, capture_output=True)
        else:
            os.symlink(outside, logs, target_is_directory=True)
        return result

    monkeypatch.setattr(retention, "_newest_logs", swap)
    result = prune_tester_logs(terminal, local_today=TODAY)
    assert result.deleted == ()
    assert result.failures
    assert victim.read_bytes() == before


def test_overlapping_drive_keeps_rotating_journal_evidence(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rtb.tester.journal import RotatingJournal

    logs = _dirs(terminal)[0]
    first = _touch(logs / "20261108.log")
    current = [date(2026, 11, 8)]
    reader = RotatingJournal(lambda day: logs / f"{day:%Y%m%d}.log",
                             local_date=lambda: current[0], journal_mode="replace")
    reader.begin()
    _touch(logs / "20261111.log")
    current[0] = TODAY
    before = reader.read_bytes()
    orchestrator_main = _drive_until_db_refusal(
        monkeypatch, terminal, _running(str(terminal / "terminal64.exe"))
    )
    orchestrator_main._drive(_DRIVE_ARGS)
    assert first.exists()
    assert reader.read_bytes() == before


@pytest.mark.skipif(os.name != "nt", reason="Windows handle regression")
def test_handle_refuses_ancestor_swapped_immediately_before_open(
    terminal: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    logs = _dirs(terminal)[0]
    _touch(logs / "20261101.log")
    _touch(logs / "20261111.log")
    outside = tmp_path / "outside"
    victim = _touch(outside / "20261101.log")
    before = victim.read_bytes()
    real_delete = retention._delete_candidate

    def swap(path, expected):
        logs.rename(logs.with_name("original-logs"))
        subprocess.run(["cmd", "/c", "mklink", "/J", str(logs), str(outside)],
                       check=True, capture_output=True)
        return real_delete(path, expected)

    monkeypatch.setattr(retention, "_delete_candidate", swap)
    result = prune_tester_logs(terminal, local_today=TODAY)
    assert result.deleted == ()
    assert result.failures
    assert victim.read_bytes() == before


# --- Judgment Day round 2 (JD-A-002): post-exit reader of another drive -------------


def test_another_live_drive_keeps_its_multi_day_journal_after_its_terminal_exits(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rtb.tester.journal import RotatingJournal

    logs = _dirs(terminal)[0]
    first = _touch(logs / "20261108.log")
    first.write_bytes(b"START-EVIDENCE")
    current = [date(2026, 11, 8)]
    reader = RotatingJournal(lambda day: logs / f"{day:%Y%m%d}.log",
                             local_date=lambda: current[0], journal_mode="replace")
    reader.begin()
    _touch(logs / "20261111.log").write_bytes(b"END-EVIDENCE")
    os.utime(logs / "20261111.log", ns=(10**9, 10**9))
    current[0] = date.today()
    before = reader.read_bytes()

    def other_drive_alive():
        return _only_this_drive() + [
            _proc(999_999_002, 1, "C:/venv/python.exe -m rtb.orchestrator --candidate-id live"),
        ]

    orchestrator_main = _drive_until_db_refusal(
        monkeypatch, terminal, _running(), other_drive_alive
    )
    orchestrator_main._drive(_DRIVE_ARGS)

    assert first.read_bytes() == b"START-EVIDENCE"
    assert reader.read_bytes() == before


def test_the_drive_and_its_venv_launcher_are_not_another_drive() -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    me = os.getpid()
    rows = [
        _proc(me, 41, "python -m rtb.orchestrator"),
        _proc(41, 40, ".venv/python -m rtb.orchestrator"),
        _proc(40, 1, "python run_unattended_mission.py"),
        _proc(50, 1, "python -m rtb.api"),
    ]
    assert orchestrator_main._other_orchestrator_running(rows) is False
    rows.append(
        _proc(60, 40, "python -m rtb.orchestrator")
    )
    assert orchestrator_main._other_orchestrator_running(rows) is True


def test_a_drive_missing_from_the_inventory_is_not_quiet() -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    with pytest.raises(ValueError):
        orchestrator_main._other_orchestrator_running(
            [_proc(7, 1, "python")]
        )


# --- JD-A-002 escalation closure: an unreadable python command line is not quiet ----


@pytest.mark.parametrize(
    "executable", ["C:/venv/Scripts/python.exe", "C:/Python314/PYTHONW.EXE", "C:/py/python3.exe"]
)
def test_a_python_process_with_an_unreadable_command_line_is_not_quiet(executable: str) -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    rows = _only_this_drive() + [_proc(70, 1, "", executable)]
    assert orchestrator_main._other_orchestrator_running(rows) is True


def test_non_python_processes_without_a_command_line_do_not_block_retention() -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    rows = _only_this_drive() + [
        _proc(4, 0, "", ""),
        _proc(80, 1, "", "C:/Windows/System32/svchost.exe"),
    ]
    assert orchestrator_main._other_orchestrator_running(rows) is False


def test_whitespace_python_command_is_busy() -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    rows = _only_this_drive() + [_proc(700, 1, " \t", r"C:\Python314\PYTHONW.EXE")]
    assert orchestrator_main._other_orchestrator_running(rows)


def test_a_protected_python_process_identified_only_by_name_is_busy() -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    rows = _only_this_drive() + [_proc(710, 1, "", ""), _proc(4, 0, "", "")]
    names = {710: "python.exe", 4: "System"}
    assert orchestrator_main._other_orchestrator_running(rows, names) is True
    assert orchestrator_main._other_orchestrator_running(rows, {4: "System"}) is False


def test_a_python_process_missing_from_the_command_snapshot_is_busy() -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    assert orchestrator_main._other_orchestrator_running(
        _only_this_drive(), {720: "python.exe"}
    ) is True


def test_list_process_names_parses_and_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from rtb import process_inventory

    def run(stdout: str, code: int = 0):
        return lambda *a, **k: SimpleNamespace(returncode=code, stdout=stdout, stderr="")

    monkeypatch.setattr(process_inventory.subprocess, "run",
                        run('[{"ProcessId":4,"Name":"System"},{"ProcessId":9,"Name":"python.exe"}]'))
    assert process_inventory.list_process_names() == {4: "System", 9: "python.exe"}
    monkeypatch.setattr(process_inventory.subprocess, "run", run('{"ProcessId":9,"Name":"x"}'))
    assert process_inventory.list_process_names() == {9: "x"}
    for stdout, code in (("", 0), ("not json", 0), ("[]", 1), ('[{"ProcessId":true}]', 0)):
        monkeypatch.setattr(process_inventory.subprocess, "run", run(stdout, code))
        with pytest.raises(process_inventory.ProcessInventoryError):
            process_inventory.list_process_names()


# --- Oversized current-day journal rotation -------------------------------------


def test_rotation_threshold_is_512_mib() -> None:
    assert retention.ROTATE_AT_BYTES == 512 * 1024 * 1024


def test_rotates_only_todays_oversized_log_in_live_journal_directories(terminal: Path) -> None:
    live, agent, archive = _dirs(terminal)
    rotated = [_touch(live / "20261111.log", 10), _touch(agent / "20261111.log", 12)]
    untouched = [
        _touch(live / "20261110.log", 50),
        _touch(agent / "20261111-manual.log", 50),
        _touch(archive / "20261111.log", 50),
        _touch(agent / "20261112.log", 50),
    ]
    contents = {path: path.read_bytes() for path in rotated}

    result = retention.rotate_oversized_current_logs(
        terminal, local_today=TODAY, limit_bytes=10
    )

    assert result.failures == ()
    assert [source for source, _ in result.rotated] == sorted(rotated)
    for source, target in result.rotated:
        assert not source.exists()
        assert target.parent == source.parent
        assert target.name.startswith("20261111-rtb-rotated-") and target.name.endswith(".log")
        assert retention._name_date(target.name) == TODAY
        assert target.read_bytes() == contents[source]
    assert all(path.exists() for path in untouched)


def test_a_current_log_below_the_limit_is_not_rotated(terminal: Path) -> None:
    small = _touch(_dirs(terminal)[1] / "20261111.log", 9)

    result = retention.rotate_oversized_current_logs(
        terminal, local_today=TODAY, limit_bytes=10
    )

    assert result.rotated == () and result.failures == ()
    assert small.exists()


def test_a_symlinked_current_log_is_not_rotated(terminal: Path, tmp_path: Path) -> None:
    target = _touch(tmp_path / "outside" / "precious.log", 20)
    link = _dirs(terminal)[0] / "20261111.log"
    _symlink_or_skip(link, target, directory=False)

    result = retention.rotate_oversized_current_logs(
        terminal, local_today=TODAY, limit_bytes=10
    )

    assert result.rotated == ()
    assert target.exists() and os.path.lexists(link)


def test_rotated_logs_are_later_pruned_by_the_date_rule(terminal: Path) -> None:
    _touch(_dirs(terminal)[1] / "20261111.log", 10)
    (_, target), = retention.rotate_oversized_current_logs(
        terminal, local_today=TODAY, limit_bytes=10
    ).rotated
    _touch(_dirs(terminal)[1] / "20261115.log")

    result = prune_tester_logs(terminal, local_today=date(2026, 11, 15))

    assert target in result.deleted and not target.exists()


def test_the_drive_rotates_after_pruning_only_when_quiet(
    terminal: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    orchestrator_main = _drive_until_db_refusal(
        monkeypatch, terminal, _running("C:/MT5/Darwinex-Demo/terminal64.exe")
    )
    order: list[str] = []
    monkeypatch.setattr(
        orchestrator_main, "prune_tester_logs",
        lambda *a, **k: order.append("prune") or retention.RetentionResult((), 0, ()),
    )

    def rotate(terminal_dir, *, local_today):
        order.append("rotate")
        assert terminal_dir == terminal and local_today == date.today()
        return retention.RotationResult((), ())

    monkeypatch.setattr(orchestrator_main, "rotate_oversized_current_logs", rotate)

    document, _status = orchestrator_main._drive(_DRIVE_ARGS)

    assert order == ["prune", "rotate"]
    assert document["kind"] == "REFUSED"
    assert capsys.readouterr().out == ""


def test_the_drive_never_rotates_a_terminal_that_is_not_quiet(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = _touch(_dirs(terminal)[1] / f"{date.today():%Y%m%d}.log")
    orchestrator_main = _drive_until_db_refusal(
        monkeypatch, terminal, _running(str(terminal / "terminal64.exe"))
    )
    calls: list[object] = []
    monkeypatch.setattr(
        orchestrator_main, "rotate_oversized_current_logs", lambda *a, **k: calls.append(a)
    )

    orchestrator_main._drive(_DRIVE_ARGS)

    assert calls == [] and current.exists()


def test_a_rotation_failure_is_recorded_and_keeps_the_source(
    terminal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _touch(_dirs(terminal)[0] / "20261111.log", 10)
    before = source.read_bytes()

    def denied(*_args):
        raise PermissionError("rotation denied")

    monkeypatch.setattr(retention.os, "rename", denied)
    result = retention.rotate_oversized_current_logs(
        terminal, local_today=TODAY, limit_bytes=10
    )

    assert result.rotated == ()
    assert result.failures == ((source, "PermissionError: rotation denied"),)
    assert source.read_bytes() == before
    assert tuple(source.parent.iterdir()) == (source,)


def test_a_rotated_log_keeps_the_cutoff_and_newest_protection(terminal: Path) -> None:
    _touch(_dirs(terminal)[0] / "20261111.log", 10)
    (_, target), = retention.rotate_oversized_current_logs(
        terminal, local_today=TODAY, limit_bytes=10
    ).rotated
    before = target.read_bytes()
    _touch(target.parent / "20261113.log")
    assert target not in prune_tester_logs(terminal, local_today=date(2026, 11, 13)).deleted
    os.utime(target, ns=(2 * 10**18, 2 * 10**18))
    assert target not in prune_tester_logs(terminal, local_today=date(2026, 11, 15)).deleted
    assert target.read_bytes() == before
