"""Independent-verification regressions for odd/tasks/retention-demo-package.md S2/S4/S5."""

import hashlib
import shlex

import pytest

from rtb.approved.export import ApprovedExportError, _preset_bytes
from rtb.approved_location import demo_package
from rtb.storage.isolated_upgrade import prune_isolated_upgrade_backups


def test_nested_junction_is_not_counted(tmp_path):
    winapi = pytest.importorskip("_winapi")
    target = tmp_path / "target"
    target.mkdir()
    data = target / "keep.db"
    data.write_bytes(b"outside-data")
    before = hashlib.sha256(data.read_bytes()).digest()
    run = tmp_path / "backend/var/db-backups/isolated-upgrade-20261001T000000Z"
    run.mkdir(parents=True)
    winapi.CreateJunction(str(target), str(run / "alias"))
    report = prune_isolated_upgrade_backups(
        tmp_path, now_utc="2026-11-20T12:00:00Z"
    )
    assert hashlib.sha256(data.read_bytes()).digest() == before
    assert report.freed_bytes == 0


@pytest.mark.parametrize("control", [chr(9), chr(127)])
def test_preset_rejects_unsafe_controls(control):
    with pytest.raises(ApprovedExportError):
        _preset_bytes({"InpLabel": "alpha" + control + "beta"})


def test_export_command_preserves_space_paths(tmp_path):
    from rtb.approved.__main__ import _parse_args

    db = tmp_path / "backend/var/missions/mission with spaces/research.db"
    (db.parent / "generation").mkdir(parents=True)
    package = demo_package(tmp_path, "cand-1", source_db=db)
    parsed = _parse_args(shlex.split(package["export_command"])[3:])
    assert (tmp_path / parsed.db).resolve() == db.resolve()
