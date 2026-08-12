"""Cross-process ownership for autonomous generation and candidate handoff."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from rtb.orchestrator.errors import HandoffConflictError

__all__ = ["claim_handoff", "handoff_claim_path"]


def _database_path(conn: sqlite3.Connection) -> Path:
    rows = conn.execute("PRAGMA database_list").fetchall()
    for _, name, filename in rows:
        if name == "main" and filename:
            return Path(filename).resolve()
    raise ValueError("autonomous handoff requires a file-backed main SQLite database")


def handoff_claim_path(conn: sqlite3.Connection, design_id: str) -> Path:
    """Return a contained, opaque claim path for one database/design pair."""

    database = _database_path(conn)
    root = database.parent / ".rtb-handoff"
    if root.exists() and root.is_symlink():
        raise ValueError(f"handoff claim root must not be a symlink: {root}")
    root.mkdir(mode=0o700, exist_ok=True)
    resolved_root = root.resolve()
    digest = hashlib.sha256(
        f"{database}\0{design_id}".encode("utf-8", errors="strict")
    ).hexdigest()
    claim = (resolved_root / f"{digest}.claim").resolve()
    if claim.parent != resolved_root:
        raise ValueError("derived handoff claim escaped its contained root")
    return claim


def _try_lock(handle: BinaryIO) -> bool:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock(handle: BinaryIO) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return

    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def claim_handoff(
    conn: sqlite3.Connection, *, design_id: str, owner: str
) -> Iterator[Path]:
    """Own one handoff until context exit; OS ownership is released on crash."""

    claim = handoff_claim_path(conn, design_id)
    handle = claim.open("a+b")
    try:
        if claim.stat().st_size == 0:
            handle.write(b"\0")
            handle.flush()
        if not _try_lock(handle):
            raise HandoffConflictError(
                f"design {design_id!r} is owned by another autonomous invocation"
            )
        payload = json.dumps(
            {"design_id": design_id, "owner": owner, "pid": os.getpid()},
            sort_keys=True,
        ).encode("utf-8")
        handle.seek(0)
        handle.truncate()
        handle.write(payload or b"\0")
        handle.flush()
        os.fsync(handle.fileno())
        yield claim
    finally:
        try:
            _unlock(handle)
        except OSError:
            pass
        handle.close()
