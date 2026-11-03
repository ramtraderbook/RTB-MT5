"""S2/S3 direct-regression probes for registered interruptions and alias retention."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.storage import isolated_upgrade as u
from tests.test_isolated_backup_retention import _expired_run_with_independent_live
from tests.test_isolated_db_upgrade import _old_database, _repo


@pytest.mark.parametrize("dangling", [False, True])
def test_alias_retention_does_not_poison_a_later_clean_run(tmp_path, dangling):
    root = tmp_path / "repo"
    run, aside, live = _expired_run_with_independent_live(root)
    before = hashlib.sha256(live.read_bytes()).digest()
    nested = run / "ordinary/nested"
    nested.mkdir(parents=True)
    link = nested / "not-an-original"
    link.symlink_to(run / ("missing" if dangling else "backend"), target_is_directory=True)
    report = u.prune_isolated_upgrade_backups(root, now_utc="2026-11-20T12:00:00Z")
    assert not report.pruned and aside.exists() and "alias" in report.kept[0].reason
    assert hashlib.sha256(live.read_bytes()).digest() == before
    link.unlink()
    report = u.prune_isolated_upgrade_backups(root, now_utc="2026-11-20T12:00:00Z")
    assert report.pruned and not run.exists()
    assert hashlib.sha256(live.read_bytes()).digest() == before


def test_real_module_cli_reports_registered_original_repeatedly(tmp_path):
    root = _repo(tmp_path)
    source = Path(__file__).resolve().parents[1] / "src"
    shutil.copytree(source, root / "backend/src")
    relative = "backend/var/missions/manual/research.db"
    aside = (root / "backend/var/db-backups/isolated-upgrade-20261001T000000Z"
             / (relative + ".original"))
    _old_database(aside)
    before = hashlib.sha256(aside.read_bytes()).digest()
    registry = root / "config/final-results-sources.json"
    registry.write_text(json.dumps({"schema_version": 1, "sources": [
        {"id": "manual", "label": "Manual", "database": relative},
    ]}))
    env = dict(os.environ, PYTHONPATH=str(root / "backend/src"))
    command = [sys.executable, "-m", "rtb.api", "--db", str(root / "excluded.db"),
               "--upgrade-isolated-databases"]
    for _ in range(2):
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
        assert result.returncode == 1 and not result.stderr
        assert "attention: Interrupted upgrade" in result.stdout
        assert "0 unavailable" in result.stdout
        assert aside.relative_to(root).as_posix() in result.stdout
        assert hashlib.sha256(aside.read_bytes()).digest() == before
        assert not (root / "excluded.db").exists()
