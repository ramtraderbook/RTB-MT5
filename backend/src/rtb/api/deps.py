"""Dependency-injection wiring for the `rtb.api` FastAPI app.

`ApiSettings` is the process-wide configuration `create_app()` stores on
`app.state`: the SQLite database path, the terminal registry YAML path,
and a factory for constructing the injected MT5 API object
(`mt5_api_factory`) -- mirroring `rtb.mt5client`'s own DI convention
(design decision "DI of infra") so tests can inject a `FakeMT5` double
without ever importing the real `MetaTrader5` module.

SQLite lifecycle (design decision "SQLite lifecycle"): `get_conn` opens
one fresh connection per request via `rtb.storage.db.connect()` (which
applies migrations idempotently) and closes it in `finally` -- `sqlite3`
connections are thread-bound, and FastAPI's sync `def` handlers run in a
threadpool, so a shared connection would need locking across requests
for zero benefit.

Terminal registry (design decision "Terminal registry"): `get_registry`
reloads `load_registry()` per request rather than once at startup -- the
YAML is tiny, and a per-request reload keeps each entry's derived
`installed` flag fresh (fail-closed).

Startup path validation (bugfix, `phase-8-consolidated-audit` C1):
`ApiSettings.validate_paths()` exists because `get_conn`'s per-request
`connect()` is fail-OPEN on a path typo -- `sqlite3.connect()` CREATES a
missing database file, and `rtb.storage.db.connect()` then happily
migrates that brand-new empty file. Serving `--db` against a mistyped
path therefore produced a fully "working" API whose list endpoints all
answered 200 `[]` and whose detail endpoints all answered 404 --
indistinguishable from "no data recorded yet" -- while leaving stray
`.db`/`.db-wal`/`.db-shm` files behind at the typo location. Every other
part of this surface is rigorously fail-closed; the entrypoint was not.
See `validate_paths()`'s own docstring for why the check is an explicit
STARTUP call rather than a `__post_init__` invariant."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import Request

from rtb.mt5client.connection import MT5API
from rtb.registry.loader import TerminalRegistry, load_registry
from rtb.storage.db import connect

__all__ = [
    "ApiSettings",
    "ApiSettingsPathError",
    "get_conn",
    "get_registry",
    "get_settings",
]


class ApiSettingsPathError(ValueError):
    """Raised by `ApiSettings.validate_paths()` when `db_path` or
    `registry_path` does not resolve to an existing FILE (bugfix,
    `phase-8-consolidated-audit` C1). A startup-only, operator-facing
    configuration error: it is never raised while handling a request, so
    it deliberately has NO `app.py` exception handler and can never turn
    into an HTTP status."""


def _default_mt5_api_factory() -> MT5API:
    """Lazily imports the real `MetaTrader5` module -- never imported at
    this module's own load time, so `rtb.api` can be imported (e.g. by
    the structural source scan) on a machine with no MT5 install."""
    import MetaTrader5

    return MetaTrader5


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """Process-wide configuration stored on `app.state` by
    `create_app()`. `mt5_api_factory` defaults to a lazy import of the
    real `MetaTrader5` module; tests override it with a callable
    returning a `FakeMT5` double."""

    db_path: str | Path
    registry_path: str | Path
    mt5_api_factory: Callable[[], MT5API] = field(default=_default_mt5_api_factory)

    def validate_paths(self) -> None:
        """Fail closed at STARTUP when `db_path` or `registry_path` is
        not an existing file (bugfix, `phase-8-consolidated-audit` C1).
        Raises `ApiSettingsPathError` with the offending path and flag
        name; returns `None` when both resolve.

        Checks EXISTENCE, never contents: a legitimately empty but
        already-migrated database is a valid thing to serve (a fresh
        install has no campaigns yet), so emptiness must stay
        indistinguishable from "no data" -- only a path that does not
        exist at all is an operator error.

        Deliberately NOT a `__post_init__` invariant. `ApiSettings` is
        constructed by in-process consumers -- most importantly the test
        suite -- that legitimately point at paths which do not exist at
        construction time: `backend/tests/test_api_read.py` builds every
        read-endpoint client with a `registry_path` that is never written
        at all (no read endpoint ever loads the registry), and other
        callers create the database file after the settings object.
        Enforcing this in the constructor would break those valid uses
        while adding nothing: the fail-open hazard C1 describes belongs
        exclusively to the long-lived `python -m rtb.api` server, whose
        entrypoint calls this explicitly BEFORE `create_app()` -- so the
        operator sees one clear startup error instead of a fleet of
        200-`[]`/404 responses (or a per-request 5xx) that look like
        normal empty-database behavior."""
        # The path is interpolated with `str()`, never `!r`: on Windows
        # `repr()` escapes every separator, so a reported path reads
        # `'C:\\Users\\...'` and no longer matches what the operator
        # actually typed on the command line.
        for flag, field_name, raw_path, rationale in (
            (
                "--db",
                "db_path",
                self.db_path,
                "A missing database file would otherwise be CREATED empty and migrated "
                "on the first request, making a path typo look exactly like an empty "
                "database.",
            ),
            (
                "--registry",
                "registry_path",
                self.registry_path,
                "Without the terminal registry no audit can resolve its terminal, so "
                "every audit request would fail one-by-one at runtime instead of once "
                "at startup.",
            ),
        ):
            path = Path(raw_path)
            if not path.exists():
                raise ApiSettingsPathError(
                    f"{flag} ({field_name}) '{path}' does not exist -- refusing to "
                    f"serve. {rationale}"
                )
            if not path.is_file():
                raise ApiSettingsPathError(
                    f"{flag} ({field_name}) '{path}' exists but is not a file -- "
                    "refusing to serve."
                )


def get_settings(request: Request) -> ApiSettings:
    """The `ApiSettings` `create_app()` stored on `request.app.state`."""
    return request.app.state.settings


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One fresh, migrated SQLite connection for this request only --
    closed in `finally`, regardless of whether the handler raises."""
    settings = get_settings(request)
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_registry(request: Request) -> TerminalRegistry:
    """The terminal registry, reloaded fresh from
    `settings.registry_path` for this request."""
    settings = get_settings(request)
    return load_registry(settings.registry_path)
