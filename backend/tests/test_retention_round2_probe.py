import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.approved.export import ApprovedExportError, _preset_bytes
from rtb.approved_location import demo_package
from rtb.storage import isolated_upgrade as storage
from tests.test_approved_export import _CANDIDATE_ID, conn, workspace  # noqa: F401 (fixtures)


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_only_original_beyond_nested_alias_survives(tmp_path, kind):
    root = tmp_path / "repo"
    run = root / "backend/var/db-backups/isolated-upgrade-20261001T000000Z"
    run.mkdir(parents=True)
    target = tmp_path / "only-original"
    target.mkdir()
    original = target / "research.db.original"
    wal = target / "research.db.original-wal"
    original.write_bytes(b"only original")
    wal.write_bytes(b"only wal")
    before = [hashlib.sha256(p.read_bytes()).digest() for p in (original, wal)]
    if kind == "junction":
        import _winapi
        _winapi.CreateJunction(str(target), str(run / "alias"))
    else:
        (run / "alias").symlink_to(target, target_is_directory=True)
    report = storage.prune_isolated_upgrade_backups(root, now_utc="2026-11-20T12:00:00Z")
    assert [hashlib.sha256(p.read_bytes()).digest() for p in (original, wal)] == before
    # Parent adaptation (follow-up S2 tightening): a run containing any alias is
    # now kept and reported instead of pruned; the alias target is still untouched.
    assert run.exists() and report.pruned == () and report.freed_bytes == 0
    assert report.kept and "alias" in report.kept[0].reason


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("error", [PermissionError, FileNotFoundError])
def test_scandir_failure_preserves_cli_exit(tmp_path, monkeypatch, capsys, failed, error):
    from rtb.api import __main__ as api
    from tests.test_isolated_db_upgrade import _repo
    root = _repo(tmp_path)
    run = root / "backend/var/db-backups/isolated-upgrade-20200101T000000Z"
    run.mkdir(parents=True)
    sentinel = run / "keep"
    sentinel.write_bytes(b"keep")
    before = hashlib.sha256(sentinel.read_bytes()).digest()
    original = storage.os.scandir
    def denied(path):
        if Path(path) == run:
            raise error("probe refusal")
        return original(path)
    monkeypatch.setattr(storage.os, "scandir", denied)
    monkeypatch.setattr(api, "_repository_root", lambda: root)
    report = storage.IsolatedUpgradeReport((storage.IsolatedUpgradeEntry(
        "fixture", "fixture.db", "failed" if failed else "current"),))
    monkeypatch.setattr(storage, "upgrade_isolated_databases", lambda *a, **kw: report)
    with pytest.raises(SystemExit) as caught:
        api.main(["--db", str(root / "research.db"), "--upgrade-isolated-databases"])
    assert caught.value.code == int(failed)
    assert "upgrade backups: not pruned:" in capsys.readouterr().out
    assert hashlib.sha256(sentinel.read_bytes()).digest() == before


@pytest.mark.parametrize("ordinal", [*range(32), 127])
@pytest.mark.parametrize("in_key", [False, True])
def test_every_tester_control_refused(ordinal, in_key):
    key = "Inp" + (chr(ordinal) if in_key else "")
    value = "text" + ("" if in_key else chr(ordinal))
    with pytest.raises(ApprovedExportError):
        _preset_bytes({key: value})


@pytest.mark.parametrize("shell,folder", [
    ("bash", "mission with spaces"),
    ("bash", "mission$RTB_QUOTE_SENTINEL"),
    ("powershell", "mission with spaces"),
    ("powershell", "mission$RTB_QUOTE_SENTINEL"),
    ("cmd", "mission with spaces"),
    ("cmd", "mission%RTB_QUOTE_SENTINEL%"),
])
def test_generated_command_uses_literal_path(tmp_path, conn, shell, folder):  # noqa: F811
    root = tmp_path / "repo"
    mission = root / "backend/var/missions" / folder
    mission.mkdir(parents=True)
    workspace.__wrapped__(mission)  # builds the generation workspace the export reads
    database = mission / "research.db"
    disk = sqlite3.connect(database)
    conn.backup(disk)
    disk.close()
    before = hashlib.sha256(database.read_bytes()).digest()
    command = demo_package(root, _CANDIDATE_ID, source_db=database)["export_command"]
    if "$" in folder or "%" in folder:
        # Parent adaptation: no single quoting keeps $ and % literal in bash,
        # PowerShell and cmd alike, so such a path gets NO command rather than
        # one that exports from another folder.
        assert command is None
        assert hashlib.sha256(database.read_bytes()).digest() == before
        return
    # Parent safety adaptation: run THIS checkout's code (not the editable
    # install of another checkout) and confine the export to tmp_path, so the
    # probe can never write into a real backend/var/approved tree.
    command += " --dest approved-out"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parents[1] / "src"), env.get("PYTHONPATH", "")]
    )
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    env["RTB_QUOTE_SENTINEL"] = "expanded"
    env["PSModuleAnalysisCachePath"] = str(tmp_path / "ps-cache")
    if shell == "bash":
        argv = [shutil.which("bash"), "--noprofile", "--norc", "-c", command]
    elif shell == "powershell":
        argv = [shutil.which("powershell.exe"), "-NoProfile", "-NonInteractive",
                "-Command", "$RTB_QUOTE_SENTINEL='expanded'; " + command]
    else:
        argv = subprocess.list2cmdline([shutil.which("cmd.exe")]) + " /d /s /c " + command
    result = subprocess.run(argv, cwd=root, env=env, text=True, capture_output=True)
    assert hashlib.sha256(database.read_bytes()).digest() == before
    assert result.returncode == 0, (command, result.returncode, result.stdout, result.stderr)
    assert (root / "approved-out" / _CANDIDATE_ID / "MANIFEST.json").is_file()
