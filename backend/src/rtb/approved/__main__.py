"""`python -m rtb.approved` — export an approved Expert for paper trading.

The FIFTH composition root, and it is a new one for the same reason the
fourth (`rtb.reporting`) was: neither existing root can host it.
`rtb.api` is a server and may not grow a filesystem-writing subcommand;
attaching this to `rtb.orchestrator` would put a harmless read behind the
one entry point that spends a campaign's out-of-sample look. It opens the
database READ-ONLY structurally (`?mode=ro`) -- never connects to
MT5, and never launches a terminal.

    python -m rtb.approved --candidate-id <id> --db research.db

Add `--dest <dir>` to write somewhere other than `backend/var/approved/`.
An identical existing bundle is verified and reused; `--overwrite` is
required to replace divergent content.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from rtb.approved.export import (
    ApprovedExportError,
    default_approved_root,
    export_approved_package,
)

_DEFAULT_GENERATION_ROOT = Path(__file__).resolve().parents[3] / "var" / "generation"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m rtb.approved",
        description="Export an APPROVED_FOR_DEMO candidate as a runnable MQL5 bundle.",
    )
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--dest", default=None, help="default: backend/var/approved")
    parser.add_argument("--generation-root", default=None, help="default: backend/var/generation")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    db_path = Path(args.db)
    if not db_path.is_file():
        # Never let sqlite3 CREATE the database: an operator who mistyped
        # --db would otherwise get an empty file and a "no candidate"
        # error that describes the wrong problem entirely.
        print(f"error: no database at {str(db_path)!r}", file=sys.stderr)
        return 2

    # READ-ONLY structurally, not by convention. This project's safety
    # invariant is enforced by making the dangerous thing unrepresentable
    # rather than by promising not to do it, and the same reasoning
    # applies here: a plain connect() would also take a write lock and
    # contend with a driver running a campaign in the next window.
    #
    # Guarded, because opening read-only is a REFUSAL SURFACE of its own:
    # every database this project writes is WAL (`storage/db.py`), and a
    # read-only open can fail when the -shm file is absent or the
    # containing directory is not writable. A UNC `--db` fails here too,
    # since SQLite's URI parser rejects a non-empty authority. All of
    # those must read as the module's own error, not as a traceback.
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    except (sqlite3.Error, ValueError, OSError) as exc:
        print(f"error: {str(db_path)!r} could not be opened read-only: {exc}", file=sys.stderr)
        return 2

    try:
        outcome = export_approved_package(
            conn,
            args.candidate_id,
            generation_root=Path(args.generation_root or _DEFAULT_GENERATION_ROOT),
            destination_root=Path(args.dest) if args.dest else default_approved_root(),
            overwrite=args.overwrite,
        )
    except ApprovedExportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    finally:
        conn.close()

    print(f"exported {outcome.candidate_id} -> {outcome.destination}")
    print(f"  campaign  {outcome.campaign_id}")
    print(f"  strategy  {outcome.strategy_id}")
    print(f"  source    {outcome.source_sha256}  (verified against the compile receipt)")
    print(f"  ex5       {outcome.exported_ex5_sha256}")
    print(f"  ex5 frozen {outcome.frozen_code_sha256}")
    if not outcome.binary_matches_frozen:
        print("            (differs from the mint-time digest: the orchestrator recompiled,")
        print("             and MQL5 builds are not byte-reproducible -- see README.md)")
    print("  approved parameters:")
    for name in sorted(outcome.approved_params):
        print(f"    {name:<18} {outcome.approved_params[name]}")
    print("  files:")
    for relpath in outcome.files:
        print(f"    {relpath}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
