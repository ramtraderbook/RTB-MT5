"""Loopback-only entrypoint for `rtb.api` (change `phase-8a-web-api`,
PR2). `python -m rtb.api --db <path> --registry <path> [--port 8000]`
starts a plain `uvicorn` server.

`_LOOPBACK_HOST` is a hardcoded module constant, NOT a CLI flag (design
decision "Entrypoint (Q5)"): a single-user local tool has no reason to
ever listen on a non-loopback interface, and making the host
non-configurable enforces that structurally rather than by convention
(spec `web-api`, requirement "Loopback Binding, No Authentication").

Bugfix, `phase-8-consolidated-audit` C1: `main()` now validates
`--db`/`--registry` via `ApiSettings.validate_paths()` BEFORE building
the app or binding the port, and exits with an operator-facing
`SystemExit` message instead of serving. Without that gate, a mistyped
`--db` was silently fail-OPEN: `rtb.api.deps.get_conn` calls
`rtb.storage.db.connect()` per request, `sqlite3.connect()` CREATES the
missing file, and the migrations then populate it -- so the server came
up "healthy", answered every list endpoint 200 `[]` and every detail
endpoint 404 (indistinguishable from a genuinely empty database), and
left stray `.db`/`.db-wal`/`.db-shm` files at the typo location. Failing
here is also strictly better than failing per-request: the operator gets
one unambiguous message at the only moment they are still looking at the
terminal, rather than a 5xx buried in a client response."""

from __future__ import annotations

import argparse
import logging

import uvicorn

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings, ApiSettingsPathError

__all__ = ["main"]

_LOOPBACK_HOST = "127.0.0.1"


def _configure_logging() -> None:
    """Bugfix, `jd-fix-round-1` FIX-B: `uvicorn.run()`'s default log
    config (`uvicorn.config.LOGGING_CONFIG`) only configures `uvicorn*`
    loggers -- it does NOT attach a handler/formatter to `rtb.api`, so
    the sole server-side diagnostic record (`app.py`'s exception-handler
    logging) would otherwise only ever reach stderr via
    `logging.lastResort`: a bare, unformatted, level-less fallback.
    `basicConfig()` here (entrypoint-only, never at library import time --
    `rtb.api.app`/`rtb.api.models` etc. never call this) attaches a single
    timestamped/leveled `StreamHandler` to the root logger, which `rtb.api`
    propagates to, without touching uvicorn's own logger configuration."""
    logging.basicConfig(level=logging.INFO)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m rtb.api")
    parser.add_argument("--db", required=True, help="Path to the SQLite database file.")
    parser.add_argument("--registry", required=True, help="Path to config/terminals.yaml.")
    parser.add_argument(
        "--port", type=int, default=8000, help="TCP port to listen on (default: 8000)."
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    _configure_logging()
    settings = ApiSettings(db_path=args.db, registry_path=args.registry)
    # C1: fail closed on a mistyped/absent path BEFORE `create_app()` and
    # before any `sqlite3.connect()` can bring a phantom database into
    # existence. `SystemExit` (not a bare traceback) so the operator sees
    # the same shape argparse itself uses for a bad invocation; the
    # message names the flag and the exact path that failed.
    try:
        settings.validate_paths()
    except ApiSettingsPathError as exc:
        raise SystemExit(f"python -m rtb.api: {exc}") from exc
    app = create_app(settings)
    uvicorn.run(app, host=_LOOPBACK_HOST, port=args.port)


if __name__ == "__main__":
    main()
