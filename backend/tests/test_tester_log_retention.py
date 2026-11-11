"""Tester journal retention (odd/tasks/tester-log-retention.md, S1-S4)."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest

from rtb import tester_log_retention as retention
from rtb.tester_log_retention import KEEP_DAYS, prune_tester_logs

TODAY = date(2026, 11, 11)


def _touch(path: Path, size: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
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
    real_unlink = Path.unlink

    def unlink(self: Path, *args, **kwargs) -> None:
        if self == locked:
            raise PermissionError("in use")
        real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)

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

    def scandir(path):
        raise PermissionError("denied")

    monkeypatch.setattr(retention.os, "scandir", scandir)

    result = prune_tester_logs(terminal, local_today=TODAY)

    assert result.deleted == ()
    assert result.failures and result.failures[0][0] == logs


# --- orchestrator hook (S3) -------------------------------------------------

_DRIVE_ARGS = [
    "--candidate-id", "candidate", "--db", "test.db", "--registry", "terminals.yaml",
    "--terminal-id", "research_01", "--config", "pipeline.json", "--symbol", "EURUSD",
    "--period", "H1", "--tick-pin-terminal-dir", "ticks", "--oos-spend-confirmed", "true",
]


def _drive_until_db_refusal(monkeypatch: pytest.MonkeyPatch, terminal: Path):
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

    def refuse(_path):
        raise orchestrator_main._Refusal("db refused for the test")

    monkeypatch.setattr(orchestrator_main, "_connect_db", refuse)
    return orchestrator_main


def test_the_drive_prunes_the_approved_terminal_and_keeps_its_outcome(
    terminal: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = _touch(_dirs(terminal)[0] / "20000101.log")
    today = _touch(_dirs(terminal)[0] / f"{date.today():%Y%m%d}.log")
    orchestrator_main = _drive_until_db_refusal(monkeypatch, terminal)

    document, status = orchestrator_main._drive(_DRIVE_ARGS)

    assert not old.exists()
    assert today.exists()
    assert document["kind"] == "REFUSED"
    assert "db refused for the test" in document["failure"]
    assert capsys.readouterr().out == ""
    baseline_status = status

    monkeypatch.setattr(
        orchestrator_main,
        "prune_tester_logs",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    document_after_failure, status_after_failure = orchestrator_main._drive(_DRIVE_ARGS)

    assert (document_after_failure, status_after_failure) == (document, baseline_status)
    assert capsys.readouterr().out == ""


def test_an_approval_without_a_path_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    from rtb.orchestrator import __main__ as orchestrator_main

    calls: list[object] = []
    monkeypatch.setattr(orchestrator_main, "prune_tester_logs", lambda *a, **k: calls.append(a))
    orchestrator_main._prune_tester_journals(object())
    assert calls == []
