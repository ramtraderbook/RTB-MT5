"""Start a scoped Pi maintenance session with a fresh, in-memory approval."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from session_boundary import (
    BoundaryError,
    acquire_session_lock,
    inherited_environment,
    pi_command,
    release_session_lock,
    repository_root,
    require_scope,
    run_child,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, help="human-readable maintenance purpose")
    parser.add_argument(
        "--scope", action="append", required=True, type=Path, help="exact writable path"
    )
    parser.add_argument("--pi", help="Pi executable (default: installed pi)")
    parser.add_argument("--pi-arg", action="append", default=[], help="repeatable Pi argument")
    return parser


def main(argv: list[str] | None = None) -> int:
    lock = None
    try:
        if not sys.flags.isolated and argv is None:
            raise BoundaryError("launch with python -I scripts/maintenance_session.py")
        args = _parser().parse_args(argv)
        root = repository_root(Path(__file__))
        scopes = [
            require_scope(scope, root=root).relative_to(root).as_posix()
            for scope in args.scope
        ]
        lock = acquire_session_lock(root)
        request = json.dumps({"task": args.task, "scopes": scopes})
        command = pi_command(root, args.pi, args.pi_arg)
        environment = inherited_environment({
            "RTB_SESSION_BOUNDARY": "maintenance",
            "RTB_MAINTENANCE_REQUEST": request,
        })
        return run_child(command, root=root, environment=environment)
    except BoundaryError as error:
        print(f"maintenance session refused: {error}", file=sys.stderr)
        return 2
    finally:
        if lock is not None:
            release_session_lock(lock)


if __name__ == "__main__":
    raise SystemExit(main())
