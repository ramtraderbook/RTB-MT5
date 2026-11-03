"""An upgrade interrupted mid-swap is reported on every later run.

odd/tasks/jd-isolated-upgrade-followups.md S3.

Judgment Day JD-A-002/JD-B-004: a crash, kill or power loss between moving the
original aside and installing the upgrade left the live database missing, and the
next run reported nothing (the missing file is no longer discovered) with exit 0.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.storage import isolated_upgrade
from tests.test_isolated_db_upgrade import _old_database, _repo, _run


def _interrupted(root: Path) -> tuple[Path, Path]:
    """A backup run holding an `.original` whose live database is missing."""
    run = root / "backend/var/db-backups/isolated-upgrade-20261102T120000Z"
    aside = run / "backend/var/missions/m1/research.db.original"
    _old_database(aside)
    (root / "backend/var/missions/m1").mkdir(parents=True, exist_ok=True)
    return run, aside


def test_a_missing_live_database_with_its_original_aside_needs_attention(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _run_dir, aside = _interrupted(root)

    report = _run(root)

    (entry,) = [item for item in report.entries if item.outcome == "attention"]
    assert entry.path == "backend/var/missions/m1/research.db"
    assert aside.relative_to(root).as_posix() in entry.detail
    assert "interrupted" in entry.detail
    assert report.exit_code == 1
    assert any("attention" in line and "research.db.original" in line
               for line in report.summary_lines())
    assert aside.is_file(), "detection never moves or deletes the original"


def test_an_original_whose_live_database_is_present_is_not_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _run_dir, aside = _interrupted(root)
    live = root / "backend/var/missions/m1/research.db"
    _old_database(live, version=isolated_upgrade.latest_version())

    report = _run(root)

    assert not [item for item in report.entries if item.outcome == "attention"]
    assert report.exit_code == 0


def test_an_actual_crash_after_moving_the_original_is_detected_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(tmp_path)
    live = root / "backend/var/missions/m1/research.db"
    _old_database(live)

    def crash(_aside):
        raise KeyboardInterrupt("simulated kill right after the original moved aside")

    monkeypatch.setattr(isolated_upgrade, "_fingerprint_of_aside", crash)
    with pytest.raises(KeyboardInterrupt):
        _run(root)
    monkeypatch.undo()
    assert not live.exists()

    report = _run(root)

    (entry,) = [item for item in report.entries if item.outcome == "attention"]
    assert entry.path == "backend/var/missions/m1/research.db"
    assert "research.db.original" in entry.detail
    assert report.exit_code == 1


def test_an_aliased_backup_tree_is_not_scanned_for_interrupted_swaps(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    outside = tmp_path / "outside"
    stray = outside / "isolated-upgrade-20261102T120000Z/backend/var/missions/m1"
    stray.mkdir(parents=True)
    _old_database(stray / "research.db.original")
    try:
        (root / "backend/var/db-backups").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot create a symlink: {exc}")

    report = _run(root)

    assert not [item for item in report.entries if item.outcome == "attention"]
