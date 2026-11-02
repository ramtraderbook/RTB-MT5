"""Native Windows and publication rechecks for S4/S6/S9."""
import ctypes
import sqlite3
from ctypes import wintypes
from pathlib import Path

import pytest

from rtb.storage import isolated_upgrade as u
from rtb.storage.schema import latest_version
from tests.test_isolated_db_upgrade import _old_database, _repo, _run, _version


def _input(tmp_path):
    root = _repo(tmp_path)
    path = root / "backend/var/missions/a/research.db"
    _old_database(path)
    return root, path


@pytest.mark.parametrize("share_delete", [False, True])
def test_native_aside_read_denial_is_recovered_or_located(tmp_path, monkeypatch, share_delete):
    root, path = _input(tmp_path)
    before = path.read_bytes()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    handles = []
    rename = u.os.rename

    def lock_after_move(source, target):
        rename(source, target)
        if Path(source) == path:
            handle = create(str(target), 0x80000000, 4 if share_delete else 0,
                            None, 3, 0x80, None)
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)

    monkeypatch.setattr(u.os, "rename", lock_after_move)
    try:
        report = _run(root)
    finally:
        for handle in handles:
            close(handle)
    print("NATIVE_ASIDE", share_delete, report.summary_lines())
    assert handles
    assert report.exit_code == 1
    entry = report.entries[0]
    if share_delete:
        assert entry.outcome == "failed"
        assert path.read_bytes() == before
    else:
        assert entry.outcome == "attention"
        aside = Path(str(root / entry.backup) + ".original")
        assert aside.read_bytes() == before
        assert str(aside) in entry.detail


def test_late_commit_before_rename_is_not_lost(tmp_path, monkeypatch):
    root, path = _input(tmp_path)
    rename = u.os.rename

    def commit_then_rename(source, target):
        if Path(source) == path:
            conn = sqlite3.connect(path)
            conn.execute(
                "INSERT INTO strategies(strategy_id,version,magic_number,symbol,timeframe,"
                "created_at_utc) VALUES ('late',1,8,'XAUUSD','H1','2026-01-01T00:00:00Z')"
            )
            conn.commit()
            conn.close()
        return rename(source, target)

    monkeypatch.setattr(u.os, "rename", commit_then_rename)
    report = _run(root)
    assert report.entries[0].outcome == "in_use"
    assert _version(path) == latest_version() - 1
    conn = u._open(path, readonly=True)
    try:
        assert conn.execute("SELECT count(*) FROM strategies WHERE strategy_id='late'") \
            .fetchone() == (1,)
    finally:
        conn.close()


def test_non_os_publication_exception_recovers_original(tmp_path, monkeypatch):
    root, path = _input(tmp_path)
    before = path.read_bytes()
    rename = u.os.rename

    def fail_install(source, target):
        if str(source).endswith(".upgraded"):
            raise RuntimeError("publication boundary failure")
        return rename(source, target)

    monkeypatch.setattr(u.os, "rename", fail_install)
    report = _run(root)
    assert report.entries[0].outcome == "failed"
    assert report.exit_code == 1
    assert path.read_bytes() == before


def test_recreated_path_never_overwritten(tmp_path, monkeypatch):
    root, path = _input(tmp_path)
    before = path.read_bytes()
    rename = u.os.rename

    def recreate(source, target):
        if str(source).endswith(".upgraded"):
            path.write_bytes(b"other actor")
        return rename(source, target)

    monkeypatch.setattr(u.os, "rename", recreate)
    report = _run(root)
    entry = report.entries[0]
    assert entry.outcome == "attention"
    assert report.exit_code == 1
    assert path.read_bytes() == b"other actor"
    aside = Path(str(root / entry.backup) + ".original")
    assert aside.read_bytes() == before
    assert str(aside) in entry.detail


def test_open_reader_still_prevents_swap(tmp_path):
    root, path = _input(tmp_path)
    before = path.read_bytes()
    reader = u._open(path, readonly=True)
    reader.execute("SELECT * FROM strategies").fetchall()
    try:
        report = _run(root)
    finally:
        reader.close()
    assert report.entries[0].outcome == "in_use"
    assert path.read_bytes() == before
