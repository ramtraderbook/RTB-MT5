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
`installed` flag fresh (fail-closed)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import Request

from rtb.mt5client.connection import MT5API
from rtb.registry.loader import TerminalRegistry, load_registry
from rtb.storage.db import connect

__all__ = ["ApiSettings", "get_conn", "get_registry", "get_settings"]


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
