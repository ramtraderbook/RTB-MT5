import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.approved_location import demo_package
from tests.test_approved_export import _CANDIDATE_ID, workspace
from tests.test_approved_export import conn as conn


@pytest.mark.parametrize("shell", ["bash", "powershell.exe", "cmd.exe"])
def test_external_database_literal_absolute_path(tmp_path, conn, shell):
    root = tmp_path / "repo"
    root.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    workspace.__wrapped__(external)
    database = external / "research.db"
    disk = sqlite3.connect(database)
    conn.backup(disk)
    disk.close()
    before = hashlib.sha256(database.read_bytes()).digest()
    command = demo_package(root, _CANDIDATE_ID, source_db=database)["export_command"]
    assert command is not None
    command += " --dest approved-out"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    env["PSModuleAnalysisCachePath"] = str(tmp_path / "ps-cache")
    executable = shutil.which(shell)
    if shell == "bash":
        argv = [executable, "--noprofile", "--norc", "-c", command]
    elif shell == "powershell.exe":
        argv = [executable, "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        argv = subprocess.list2cmdline([executable]) + " /d /s /c " + command
    result = subprocess.run(argv, cwd=root, env=env, text=True, capture_output=True)
    assert hashlib.sha256(database.read_bytes()).digest() == before
    assert result.returncode == 0, (command, result.returncode, result.stdout, result.stderr)
    assert (root / "approved-out" / _CANDIDATE_ID / "MANIFEST.json").is_file()
