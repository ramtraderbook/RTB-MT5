"""Independent S2/S3 probes; no native MT5 or operational data."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from rtb.storage import isolated_upgrade as u
from tests.test_isolated_db_upgrade import _old_database, _repo, _run

NOW = "2026-11-20T12:00:00Z"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wal_case(tmp_path):
    root = tmp_path / "repo"
    run = root / "backend/var/db-backups/isolated-upgrade-20261001T000000Z"
    aside = run / "backend/var/missions/m1/research.db.original"
    aside.parent.mkdir(parents=True)
    source = tmp_path / "source.db"
    conn = sqlite3.connect(source)
    conn.executescript("CREATE TABLE campaigns(id); CREATE TABLE schema_migrations(id); "
                       "CREATE TABLE evidence(value); PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("INSERT INTO evidence VALUES ('committed only in WAL')")
    conn.commit()
    live = root / "backend/var/missions/m1/research.db"
    live.parent.mkdir(parents=True)
    shutil.copyfile(source, live)
    wal = run / "retained-wal"
    shutil.copyfile(Path(str(source) + "-wal"), wal)
    backup = sqlite3.connect(aside)
    conn.backup(backup)
    backup.execute("PRAGMA journal_mode=DELETE")
    backup.close()
    conn.close()
    check = sqlite3.connect(f"{live.as_uri()}?immutable=1", uri=True)
    assert check.execute("SELECT * FROM evidence").fetchall() == []
    check.close()
    return root, run, aside, live, wal


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "parent_symlink", "parent_junction"])
def test_committed_wal_cannot_vouch_for_its_own_run(tmp_path, kind):
    root, run, aside, live, wal = wal_case(tmp_path)
    if kind.startswith("parent_"):
        physical = run / "physical-live"
        physical.mkdir()
        shutil.copyfile(live, physical / live.name)
        shutil.copyfile(wal, physical / (live.name + "-wal"))
        live.unlink()
        live.parent.rmdir()
        if kind == "parent_symlink":
            live.parent.symlink_to(physical, target_is_directory=True)
        else:
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(live.parent), str(physical)],
                                    capture_output=True, text=True)
            assert result.returncode == 0, result.stderr
    elif kind == "symlink":
        Path(str(live) + "-wal").symlink_to(wal)
    else:
        os.link(wal, Path(str(live) + "-wal"))
    before = digest(aside), digest(wal), digest(live)
    report = u.prune_isolated_upgrade_backups(root, now_utc=NOW)
    print(kind, report.summary_lines())
    assert run.exists() and aside.exists() and wal.exists(), report
    assert not report.pruned and report.kept
    assert any(word in report.kept[0].reason for word in ("alias", "hard link"))
    assert before == (digest(aside), digest(wal), digest(live))


@pytest.mark.parametrize("suffix", ["-shm", "-journal"])
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "junction"])
def test_other_sidecars_are_independent(tmp_path, suffix, kind):
    root, run, aside, live, wal = wal_case(tmp_path)
    # A self-contained live main makes a false acceptance reproducible without WAL.
    live.write_bytes(aside.read_bytes())
    sidecar = Path(str(live) + suffix)
    if kind == "symlink":
        sidecar.symlink_to(wal)
    elif kind == "hardlink":
        os.link(wal, sidecar)
    else:
        directory = run / "sidecar-dir"
        directory.mkdir()
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(sidecar), str(directory)],
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    before = digest(aside), digest(live), digest(wal)
    report = u.prune_isolated_upgrade_backups(root, now_utc=NOW)
    print(suffix, kind, report.summary_lines())
    assert not report.pruned and aside.exists() and report.kept
    assert suffix in report.kept[0].reason
    assert before == (digest(aside), digest(live), digest(wal))


def test_independent_wal_is_sufficient(tmp_path):
    root, run, aside, live, wal = wal_case(tmp_path)
    shutil.copyfile(wal, Path(str(live) + "-wal"))
    report = u.prune_isolated_upgrade_backups(root, now_utc=NOW)
    assert report.pruned and not run.exists(), report
    check = sqlite3.connect(f"{live.as_uri()}?mode=ro", uri=True)
    assert check.execute("SELECT * FROM evidence").fetchall() == [("committed only in WAL",)]
    check.close()


@pytest.mark.parametrize("manual", [False, True])
def test_actual_interrupt_is_reported_every_time(tmp_path, monkeypatch, manual):
    root = _repo(tmp_path)
    live = root / "backend/var/missions/m1/research.db"
    _old_database(live)
    if manual:
        registry = root / "config/final-results-sources.json"
        data = json.loads(registry.read_text())
        data["sources"].append({
            "id": "m1", "label": "Manual m1", "database": live.relative_to(root).as_posix(),
        })
        registry.write_text(json.dumps(data))
    before = digest(live)
    def crash(_aside):
        raise KeyboardInterrupt("between renames")
    with monkeypatch.context() as patch:
        patch.setattr(u, "_fingerprint_of_aside", crash)
        with pytest.raises(KeyboardInterrupt):
            _run(root)
    assert not live.exists()
    aside, = (root / "backend/var/db-backups").rglob("*.original")
    assert digest(aside) == before
    reports = [_run(root) for _ in range(2)]
    for report in reports:
        print("manual", manual, report.exit_code, report.summary_lines())
        assert report.exit_code == 1, report
        assert any(e.outcome == "attention" and aside.relative_to(root).as_posix() in e.detail
                   for e in report.entries), report
        assert digest(aside) == before
