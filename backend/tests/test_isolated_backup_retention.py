"""15-day retention of automatic upgrade backups (odd/tasks/retention-demo-package.md S2-S3)."""

from __future__ import annotations

import os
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
    from tests.test_isolated_db_upgrade import _old_database

    aside = run / "backend/var/missions/m1/research.db.original"
    _old_database(aside)
    live = root / "backend/var/missions/m1/research.db"
    live.parent.mkdir(parents=True)
    live.write_bytes(aside.read_bytes())

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert not run.exists()
    assert live.is_file()
    assert [item.name for item in report.pruned] == ["isolated-upgrade-20261001T000000Z"]


@pytest.mark.parametrize("alias_kind", ["symlink", "hardlink", "parent_symlink"])
def test_live_alias_of_original_keeps_run(tmp_path: Path, alias_kind: str) -> None:
    from tests.test_isolated_db_upgrade import _old_database

    root = tmp_path / "repo"
    run = _run_dir(root, "isolated-upgrade-20261001T000000Z")
    aside = run / "backend/var/missions/m1/research.db.original"
    _old_database(aside)
    live = root / "backend/var/missions/m1/research.db"
    live.parent.parent.mkdir(parents=True)
    try:
        if alias_kind == "parent_symlink":
            # A matching live name within the run makes the alias resolve there.
            (aside.parent / "research.db").write_bytes(aside.read_bytes())
            live.parent.symlink_to(aside.parent, target_is_directory=True)
        else:
            live.parent.mkdir()
            if alias_kind == "symlink":
                live.symlink_to(aside)
            else:
                os.link(aside, live)
    except OSError as exc:
        pytest.skip(f"cannot create {alias_kind}: {exc}")

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert aside.is_file()
    assert report.pruned == ()
    assert report.kept and any(
        word in report.kept[0].reason for word in ("alias", "same file", "hard link")
    )


def _expired_run_with_independent_live(root: Path) -> tuple[Path, Path, Path]:
    """An expired run whose `.original` is genuinely preserved by a live copy."""
    from tests.test_isolated_db_upgrade import _old_database

    run = _run_dir(root, "isolated-upgrade-20261001T000000Z")
    aside = run / "backend/var/missions/m1/research.db.original"
    _old_database(aside)
    live = root / "backend/var/missions/m1/research.db"
    live.parent.mkdir(parents=True)
    live.write_bytes(aside.read_bytes())
    return run, aside, live


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
@pytest.mark.parametrize("alias_kind", ["symlink", "hardlink"])
def test_a_live_sidecar_aliasing_the_run_keeps_it(
    tmp_path: Path, suffix: str, alias_kind: str
) -> None:
    """JD round-2 evidence: a live sidecar pointing into the run supplies rows from it."""
    root = tmp_path / "repo"
    run, aside, live = _expired_run_with_independent_live(root)
    target = run / "backend/var/missions/m1/retained-sidecar"
    target.write_bytes(b"rows the proof would read from the run")
    sidecar = live.with_name(live.name + suffix)
    try:
        if alias_kind == "symlink":
            sidecar.symlink_to(target)
        else:
            os.link(target, sidecar)
    except OSError as exc:
        pytest.skip(f"cannot create {alias_kind}: {exc}")

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert aside.is_file() and target.is_file()
    assert report.pruned == ()
    assert report.kept and suffix in report.kept[0].reason


def test_a_live_database_with_another_name_on_disk_keeps_the_run(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    run, aside, live = _expired_run_with_independent_live(root)
    elsewhere = tmp_path / "elsewhere.db"
    try:
        os.link(live, elsewhere)
    except OSError as exc:
        pytest.skip(f"cannot create a hard link: {exc}")

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert aside.is_file()
    assert report.pruned == ()
    assert report.kept and "another name" in report.kept[0].reason


def test_regular_independent_sidecars_still_allow_pruning(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    run, _aside, live = _expired_run_with_independent_live(root)
    live.with_name(live.name + "-shm").write_bytes(b"\x00" * 32)

    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert not run.exists()
    assert [item.name for item in report.pruned] == ["isolated-upgrade-20261001T000000Z"]


def test_attention_original_survives_phantom_and_next_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rtb.storage import isolated_upgrade
    from rtb.storage.db import connect
    from tests.test_isolated_db_upgrade import _entry, _old_database, _repo, _run

    root = _repo(tmp_path)
    live = root / "backend/var/missions/m1/research.db"
    _old_database(live)
    real_backup = isolated_upgrade._backup
    real_rename = os.rename

    def backup_then_commit(path: Path, backup: Path) -> None:
        real_backup(path, backup)
        conn = isolated_upgrade._open(path, readonly=False)
        try:
            conn.execute(
                "INSERT INTO strategies(strategy_id,version,magic_number,symbol,timeframe,"
                "created_at_utc) VALUES ('extra',1,8,'XAUUSD','H1','2026-01-01T00:00:00Z')"
            )
            conn.commit()
        finally:
            conn.close()

    def block_restore(source, destination):
        if str(source).endswith('.original'):
            Path(destination).write_bytes(b'recreated')
            raise OSError('simulated occupied live path')
        return real_rename(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(isolated_upgrade, '_backup', backup_then_commit)
        patch.setattr(isolated_upgrade.os, 'rename', block_restore)
        entry = _entry(_run(root), 'm1')
    assert entry.outcome == 'attention'
    aside = (root / entry.backup).with_name('research.db.original')
    assert aside.is_file() and live.read_bytes() == b'recreated'
    live.unlink()
    conn = connect(live)
    conn.close()
    assert _entry(_run(root), 'm1').outcome == 'current'
    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)
    assert aside.is_file()
    assert any('m1/research.db' in item.reason for item in report.kept)


def test_missing_original_row_keeps_run(tmp_path: Path) -> None:
    from rtb.storage.db import connect
    from tests.test_isolated_db_upgrade import _old_database

    root = tmp_path / 'repo'
    run = _run_dir(root, 'isolated-upgrade-20261001T000000Z')
    aside = run / 'backend/var/missions/m1/research.db.original'
    _old_database(aside)
    live = root / 'backend/var/missions/m1/research.db'
    live.parent.mkdir(parents=True)
    conn = connect(live)
    conn.close()
    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)
    assert aside.exists()
    assert report.kept and 'm1/research.db' in report.kept[0].reason


def test_successful_upgrade_original_is_pruned(tmp_path: Path) -> None:
    from tests.test_isolated_db_upgrade import _entry, _old_database, _repo, _run

    root = _repo(tmp_path)
    live = root / 'backend/var/missions/m1/research.db'
    _old_database(live)
    entry = _entry(_run(root), 'm1')
    assert entry.outcome == 'upgraded'
    aside = (root / entry.backup).with_name('research.db.original')
    assert aside.exists()
    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)
    assert not aside.exists()
    assert report.pruned


def test_unreadable_original_keeps_run(tmp_path: Path) -> None:
    from rtb.storage.db import connect

    root = tmp_path / 'repo'
    run = _run_dir(root, 'isolated-upgrade-20261001T000000Z')
    aside = run / 'backend/var/missions/m1/research.db.original'
    aside.write_bytes(b'not sqlite')
    live = root / 'backend/var/missions/m1/research.db'
    live.parent.mkdir(parents=True)
    conn = connect(live)
    conn.close()
    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)
    assert aside.exists()
    assert report.kept and 'm1/research.db' in report.kept[0].reason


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


def test_a_folder_that_cannot_be_deleted_keeps_the_report_of_what_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JD-B-003: a deletion error never hides the folders already deleted."""
    from rtb.storage import isolated_upgrade

    root = tmp_path / "repo"
    first = _run_dir(root, "isolated-upgrade-20261001T000000Z")
    second = _run_dir(root, "isolated-upgrade-20261002T000000Z")
    real_rmtree = isolated_upgrade.shutil.rmtree

    def locked(path, *args, **kwargs):
        if Path(path).name == second.name:
            raise PermissionError("a file in this backup is open elsewhere")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(isolated_upgrade.shutil, "rmtree", locked)
    report = prune_isolated_upgrade_backups(root, now_utc=_NOW)

    assert not first.exists() and second.exists()
    assert [item.name for item in report.pruned] == [first.name]
    assert [item.name for item in report.kept] == [second.name]
    assert "could not be deleted" in report.kept[0].reason
    assert report.freed_bytes == 1000
