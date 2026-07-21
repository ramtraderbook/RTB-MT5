"""Loopback-only entrypoint for `rtb.api` (change `phase-8a-web-api`,
PR2). `python -m rtb.api --db <path> --registry <path> [--port 8000]`
starts a plain `uvicorn` server.

`_LOOPBACK_HOST` is a hardcoded module constant, NOT a CLI flag (design
decision "Entrypoint (Q5)"): a single-user local tool has no reason to
ever listen on a non-loopback interface, and making the host
non-configurable enforces that structurally rather than by convention
(spec `web-api`, requirement "Loopback Binding, No Authentication")."""

from __future__ import annotations

import argparse
import logging

import uvicorn

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings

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
    app = create_app(settings)
    uvicorn.run(app, host=_LOOPBACK_HOST, port=args.port)


if __name__ == "__main__":
    main()
