"""Start a portable, cooperative Pi research session from this checkout."""

from __future__ import annotations

import argparse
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
    run_child,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pi", help="Pi executable (default: installed pi)")
    parser.add_argument("--pi-arg", action="append", default=[], help="repeatable Pi argument")
    return parser


def main(argv: list[str] | None = None) -> int:
    lock = None
    try:
        # -I is launcher hygiene only; it is deliberately not presented as isolation.
        if not sys.flags.isolated and argv is None:
            raise BoundaryError("launch with python -I scripts/research_session.py")
        args = _parser().parse_args(argv)
        root = repository_root(Path(__file__))
        lock = acquire_session_lock(root)
        command = pi_command(root, args.pi, args.pi_arg)
        environment = inherited_environment({"RTB_SESSION_BOUNDARY": "research"})
        return run_child(command, root=root, environment=environment)
    except BoundaryError as error:
        print(f"research session refused: {error}", file=sys.stderr)
        return 2
    finally:
        if lock is not None:
            release_session_lock(lock)


if __name__ == "__main__":
    raise SystemExit(main())
