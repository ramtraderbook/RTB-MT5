"""15-day retention of automatic upgrade backups (odd/tasks/retention-demo-package.md S2-S3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.storage.isolated_upgrade import prune_isolated_upgrade_backups

_NOW = "2026-11-20T12:00:00Z"


def _backups(root: Path) -> Path:
    path = root / "backend/var/db-backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _run_dir(root: Path, name: str, *, payload: bytes = b"x" * 1000) -> Path:
    directory = _backups(root) / name / "backend/var/missions/m1"
    directory.mkdir(parents=True)
    (directory / "research.db").write_bytes(payload)
    return _backups(root) / name


def test_runs_older_than_15_days_are_deleted_and_newer_are_kept(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    old = _run_dir(root, "isolated-upgrade-20261104T120000Z")
    suffixed = _run_dir(root, "isolated-upgrade-20261101T000000Z-1")
    edge = _run_dir(root, "isolated-upgrade-20261105T120000Z")
    fresh = _run_dir(root, "isolated-upgrade-20261119T000000Z")

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert not old.exists()
    assert not suffixed.exists()
    assert edge.exists(), "exactly 15 days old is not MORE than 15 days"
    assert fresh.exists()
    assert sorted(item.name for item in report.pruned) == [
        "isolated-upgrade-20261101T000000Z-1", "isolated-upgrade-20261104T120000Z",
    ]
    assert report.freed_bytes == 2000


def test_nothing_but_automatic_upgrade_runs_is_ever_deleted(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    backups = _backups(root)
    manual = backups / "research-before-watchdog-20260826-155314.db"
    manual.write_bytes(b"manual")
    lookalike = backups / "isolated-upgrade-notadate"
    lookalike.mkdir()
    stray = backups / "isolated-upgrade-20200101T000000Z.txt"
    stray.write_bytes(b"file, not a run directory")
    sibling = root / "backend/var/db-backups-20261101-pre-097"
    sibling.mkdir(parents=True)

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert manual.exists() and lookalike.exists() and stray.exists() and sibling.exists()
    assert report.pruned == ()


def test_a_run_holding_the_only_copy_of_an_original_is_kept(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    run = _run_dir(root, "isolated-upgrade-20261001T000000Z")
    aside = run / "backend/var/missions/m1/research.db.original"
    aside.write_bytes(b"the only surviving original")
    live = root / "backend/var/missions/m1/research.db"
    assert not live.exists()

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert aside.exists()
    assert report.pruned == ()
    assert [item.name for item in report.kept] == ["isolated-upgrade-20261001T000000Z"]
    assert "only copy" in report.kept[0].reason


def test_a_run_whose_originals_are_back_in_place_is_pruned(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    run = _run_dir(root, "isolated-upgrade-20261001T000000Z")
    (run / "backend/var/missions/m1/research.db.original").write_bytes(b"old original")
    live = root / "backend/var/missions/m1/research.db"
    live.parent.mkdir(parents=True)
    live.write_bytes(b"upgraded database in place")

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert not run.exists()
    assert live.read_bytes() == b"upgraded database in place"
    assert [item.name for item in report.pruned] == ["isolated-upgrade-20261001T000000Z"]


def test_an_aliased_backups_tree_is_never_followed(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "outside"
    target = outside / "isolated-upgrade-20261001T000000Z"
    target.mkdir(parents=True)
    (target / "keep.db").write_bytes(b"outside data")
    (root / "backend/var").mkdir(parents=True)
    (root / "backend/var/db-backups").symlink_to(outside, target_is_directory=True)

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert (target / "keep.db").exists()
    assert report.pruned == ()
    assert report.refused


def test_an_aliased_run_entry_is_never_followed(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.db").write_bytes(b"outside data")
    (_backups(root) / "isolated-upgrade-20261001T000000Z").symlink_to(
        outside, target_is_directory=True
    )

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert (outside / "keep.db").exists()
    assert report.pruned == ()
    assert report.kept and "alias" in report.kept[0].reason


def test_no_backups_directory_is_a_quiet_no_op(tmp_path: Path) -> None:
    report = prune_isolated_upgrade_backups(tmp_path / "repo", now_utc=_NOW)
    assert report.pruned == () and report.kept == () and not report.refused
    assert report.summary_lines() == []


def test_the_summary_names_the_pruned_runs_and_freed_size(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _run_dir(root, "isolated-upgrade-20261001T000000Z", payload=b"x" * 3 * 1024 * 1024)

    lines = prune_isolated_upgrade_backups(root, now_utc=_NOW).summary_lines()

    assert lines[0] == "upgrade backups: 1 folder older than 15 days deleted (3.0 MB freed)"


@pytest.mark.parametrize("days", [0, -1])
def test_a_nonpositive_retention_is_refused(tmp_path: Path, days: int) -> None:
    with pytest.raises(ValueError):
        prune_isolated_upgrade_backups(tmp_path, now_utc=_NOW, keep_days=days)


def test_the_cli_prunes_after_upgrading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from rtb.api import __main__ as api_main
    from tests.test_isolated_db_upgrade import _repo

    root = _repo(tmp_path)
    old = _run_dir(root, "isolated-upgrade-20200101T000000Z")
    monkeypatch.setattr(api_main, "_repository_root", lambda: root)

    with pytest.raises(SystemExit) as exited:
        api_main.main(["--db", str(root / "research.db"), "--upgrade-isolated-databases"])

    assert exited.value.code == 0
    assert not old.exists()
    assert "upgrade backups: 1 folder older than 15 days deleted" in capsys.readouterr().out
