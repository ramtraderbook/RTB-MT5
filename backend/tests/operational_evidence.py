"""Reusable failure-isolated preservation for disposable operational runners."""

from pathlib import Path


def stable_database_backup(source: Path, destination: Path, *, timeout: float = 5.0) -> str:
    """Close and checkpoint a standalone SQLite snapshot before returning its digest."""
    import hashlib
    import sqlite3
    import time
    from contextlib import closing

    source, destination = source.resolve(), destination.resolve()
    if source == destination:
        raise ValueError("Evidence backup cannot replace its source")
    started = time.monotonic()
    def progress(*_args):
        if time.monotonic() - started > timeout:
            raise TimeoutError("Evidence backup exceeded its declared deadline")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=1)) as reader:
        with closing(sqlite3.connect(destination, timeout=1)) as writer:
            reader.backup(writer, pages=256, progress=progress, sleep=0.05)
            writer.commit()
            assert writer.execute("pragma wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            assert writer.execute("pragma journal_mode=DELETE").fetchone()[0] == "delete"
            writer.commit()
    return hashlib.sha256(destination.read_bytes()).hexdigest()


def isolated_database(pytest_root: Path) -> Path | None:
    root = pytest_root.resolve()
    physical = {p.resolve() for p in root.glob("*/operational.db")}
    if any(not path.is_relative_to(root) for path in physical):
        raise ValueError("isolated database escapes its declared root")
    if len(physical) > 1:
        raise ValueError("multiple distinct isolated databases")
    return next(iter(physical), None)


def preserve_best_effort(preserve, record) -> bool:
    try:
        preserve()
        return True
    except Exception as error:
        record("preservation_failure", error_type=type(error).__name__, error=str(error))
        return False


def finish_with_preservation(collect_exit, preserve, record):
    """Collect the actual exit first; a backup exception cannot replace it."""
    code = collect_exit()
    record("child_exit", exit_code=code)
    preserved = preserve_best_effort(preserve, record)
    record("finished", exit_code=code, preservation_complete=preserved)
    return code


def preservation_tick(preserve, record, **liveness):
    """A copy exception cannot abort the runner's heartbeat/reap loop."""
    preserved = preserve_best_effort(preserve, record)
    record("heartbeat", preservation_complete=preserved, **liveness)
    return preserved
