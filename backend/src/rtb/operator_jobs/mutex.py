"""Per-database Windows mutex shared by API serving and offline recovery."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any


def database_identity(db_path: Path) -> str:
    """Return one identity for every alias of an existing SQLite file.

    The exact SQLite ``:memory:`` token is a non-filesystem destination with
    its own deterministic identity; SQLite URIs are not supported here. Paths
    are only a creation-time fallback.  Once the file exists, the filesystem's
    device/inode tuple makes hard links and symlink targets share the same
    coordination identity.  Only a missing file may use the weaker path
    identity: any other stat failure must propagate because silently degrading
    an existing database could assign it a different mutex and defeat
    machine-wide exclusion.  This coordination does not make opening
    SQLite through a hard link safe: SQLite names WAL/SHM sidecars from the
    opened path, so offline recovery refuses multi-link files before connect.
    """
    path = Path(db_path)
    if str(path) == ":memory:":
        return "sqlite-memory"
    try:
        stat = path.stat()
    except FileNotFoundError:
        return "path:" + os.path.normcase(os.path.realpath(path))
    return f"file:{stat.st_dev}:{stat.st_ino}"


def mutex_name(db_path: Path) -> str:
    material = database_identity(db_path).encode()
    # Mutex objects may use the machine-wide Global namespace without
    # SeCreateGlobalPrivilege.  The default DACL intentionally limits access
    # to the creating account; a cross-account access denial is fail-closed.
    return f"Global\\RTB-MT5-API-{hashlib.sha256(material).hexdigest()[:24]}"


class ApiDatabaseMutex:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.handle: Any | None = None

    def acquire(self) -> None:
        import win32api
        import win32event

        handle = win32event.CreateMutex(None, False, mutex_name(self.db_path))
        if win32api.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            win32api.CloseHandle(handle)
            raise RuntimeError("another API or recovery process owns this database")
        self.handle = handle

    def close(self) -> None:
        if self.handle is None:
            return
        import win32api

        win32api.CloseHandle(self.handle)
        self.handle = None

    def __enter__(self) -> ApiDatabaseMutex:
        self.acquire()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


__all__ = ["ApiDatabaseMutex", "database_identity", "mutex_name"]
