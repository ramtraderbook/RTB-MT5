"""Reusable failure-isolated preservation for disposable operational runners."""

from pathlib import Path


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
