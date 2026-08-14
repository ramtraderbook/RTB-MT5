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
STARTUP call rather than a `__post_init__` invariant.

Bugfix, `phase-8-round2` C1+C2: existence and file-ness alone were not
enough -- two adjacent doors reproduced the SAME fail-open symptom the
paragraph above describes.
  * C1: a ZERO-BYTE file at `--db` passed the existence check (it
    exists, it is a file), and `rtb.storage.db.connect()` then migrated
    it into a brand-new database carrying all 15 RTB tables on the first
    request (15 is the TABLE COUNT; the schema VERSION those migrations
    stop at is a separate number, `latest_version()`). The
    operator got exactly the original experience: a fresh empty database
    served as if it were the real one. `_validate_db_path()` now checks
    the CONTENTS -- non-empty, SQLite file header, and an RTB schema
    actually present -- so only a genuine RTB database is served.
  * C2: a malformed `terminals.yaml` also passed, and `load_registry()`
    then raised (e.g. a PyYAML `ParserError`) while HANDLING A REQUEST,
    so the operator learned about the corrupt file one failed audit at a
    time. A startup gate that only checks existence defeats its own
    purpose; `_validate_registry_path()` now confirms the registry
    genuinely LOADS, through the real loader."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import Request

from rtb.mt5client.connection import MT5API
from rtb.registry.loader import TerminalRegistry, load_registry
from rtb.reports_root import default_reports_root
from rtb.research_binding import default_binding_path
from rtb.storage.db import connect
from rtb.storage.schema import latest_version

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
    `phase-8-consolidated-audit` C1), or -- `phase-8-round2` C1+C2 --
    when it exists but is not usable: a `db_path` that is empty, is not
    a SQLite file, or carries no RTB schema; a `registry_path` the real
    loader cannot load. A startup-only, operator-facing configuration
    error: it is never raised while handling a request, so it
    deliberately has NO `app.py` exception handler and can never turn
    into an HTTP status."""


# The first 16 bytes of every SQLite database file (SQLite file-format
# spec, "1.3. The Database Header"). Checked BEFORE opening the file with
# `sqlite3` so a 0-byte or plainly-wrong `--db` is named for what it is,
# rather than surfacing as a generic `DatabaseError` (`phase-8-round2`
# C1).
_SQLITE_FILE_HEADER = b"SQLite format 3\x00"

# Migration 001's first table. Presence proves the schema really is THIS
# project's, not just some SQLite file that happens to carry a non-zero
# `user_version` (`phase-8-round2` C1).
_RTB_SENTINEL_TABLE = "strategies"

# Appended to every `--db` refusal (`phase-8-round2` C3). Before this,
# tightening the gate left an operator with a legitimately new install
# and no shipped way forward: `python -m rtb.api` was the only CLI under
# `backend/src/rtb`, and the only demonstrated remedy was an ad-hoc
# `rtb.storage.db.connect(path)` call. The remedy is now an explicit,
# opt-in flag -- the default stays fail-closed and nothing is ever
# created implicitly.
#
# `phase-8-round2` R2: the hint now states the flag's ACTUAL boundary.
# `--init-db` adopts only a missing, 0-byte, or table-less file (and
# re-migrating a real RTB database stays idempotent); it REFUSES a SQLite
# database already holding tables that are not RTB's, rather than
# injecting RTB's schema into another application's file in place. Before
# that, this hint sent operators hitting the "no RTB schema" refusal
# straight at a command that damaged the very file they were refused for.
_INIT_DB_HINT = (
    "If this is a new installation, create the database EXPLICITLY with "
    "`python -m rtb.api --db <path> --init-db` -- serving never creates one. That "
    "flag creates a MISSING, empty or table-less file only; it refuses a SQLite "
    "database that already holds tables which are not this project's, and never "
    "writes to one."
)


def _default_mt5_api_factory() -> MT5API:
    """Lazily imports the real `MetaTrader5` module -- never imported at
    this module's own load time, so `rtb.api` can be imported (e.g. by
    the structural source scan) on a machine with no MT5 install."""
    import MetaTrader5

    return MetaTrader5


_REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass(frozen=True, slots=True)
class ResearchPipelineComposition:
    """Provider-owned adapters injected as one complete production unit.

    The API never selects a provider or model.  An operator composition module
    supplies the interpreter and the already-constructed deterministic pipeline
    dependencies together, preventing partially configured production paths.
    """

    interpreter: object
    request_factory: Callable[[object], object]
    deps: object
    design_runner: Callable[..., object] | None = None

    def validate(self) -> None:
        if not callable(getattr(self.interpreter, "interpret", None)):
            raise ValueError("research interpreter must expose callable interpret()")
        if not callable(self.request_factory):
            raise ValueError("research request_factory must be callable")
        if self.deps is None:
            raise ValueError("research pipeline deps must be configured")
        if self.design_runner is not None and not callable(self.design_runner):
            raise ValueError("research design_runner must be callable when supplied")


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """Process-wide configuration stored on `app.state` by
    `create_app()`. `mt5_api_factory` defaults to a lazy import of the
    real `MetaTrader5` module; tests override it with a callable
    returning a `FakeMT5` double."""

    db_path: str | Path
    registry_path: str | Path
    mt5_api_factory: Callable[[], MT5API] = field(default=_default_mt5_api_factory)
    research_binding_path: str | Path = field(
        default_factory=lambda: default_binding_path(_REPO_ROOT)
    )
    """Where the research MCP server reads its campaign binding from.

    Resolved through the same leaf `rtb.mcp` reads it with, for the
    reason the reports root is: two packages that may not import each
    other need one answer, and a duplicated path expression drifts.
    """

    staging_root: str = "C:/MT5/Research-01/MQL5/Experts"
    """Where a research terminal stages generated Experts.

    A property of the MACHINE's terminal layout rather than of a
    campaign, which is why activating a campaign does not ask for it.
    """

    reports_root: str | Path = field(default_factory=default_reports_root)
    """Where `rtb.reporting` writes generated reports, for `GET /reports`.

    Resolved from `rtb.reports_root` -- a leaf importing nothing from
    `rtb` -- rather than from the reporting package, which reaches
    `rtb.tester` and which this package may never load (`CLAUDE.md`,
    package map). Serving those files needs no import of the code that
    produces them, which is exactly why the reports are a directory of
    static HTML rather than something rendered on demand.

    Deliberately NOT covered by `validate_paths()`: a missing reports
    directory is the normal state of an install where no backtest has run
    yet, and refusing to start over it would make the API unusable on a
    fresh checkout. `GET /reports` answers `[]` for it.
    """

    approved_root: str | Path = field(
        default_factory=lambda: _REPO_ROOT / "backend" / "var" / "approved"
    )
    generation_root: str | Path = field(
        default_factory=lambda: _REPO_ROOT / "backend" / "var" / "generation"
    )
    pipeline_profile_root: str | Path = field(default_factory=lambda: _REPO_ROOT)
    research_composition: ResearchPipelineComposition | None = None

    def require_research_composition(self) -> ResearchPipelineComposition:
        """Return a complete provider-neutral composition or fail explicitly."""

        composition = self.research_composition
        if composition is None:
            raise ValueError(
                "natural-language research is not configured; supply an operator-owned "
                "ResearchPipelineComposition (the API never selects a provider or model)"
            )
        composition.validate()
        return composition

    def validate_paths(self) -> None:
        """Fail closed at STARTUP when `db_path` or `registry_path` is
        not something this server can actually be backed by (bugfix,
        `phase-8-consolidated-audit` C1; widened by `phase-8-round2`
        C1+C2). Raises `ApiSettingsPathError` naming the flag, the field,
        the path and WHICH condition failed; returns `None` when both
        resolve.

        The single question both checks answer is "would serving this
        silently look like a working, merely-empty install?" -- because
        that, not a crash, is the failure mode this gate exists for.
        `--db` must therefore be an existing file that is non-empty, is
        genuinely a SQLite database, and already carries an RTB schema;
        `--registry` must be an existing file the REAL loader can load.

        What is deliberately still ACCEPTED: an existing, already-migrated
        but data-EMPTY database. A fresh install has no campaigns yet, and
        that emptiness must stay indistinguishable from "no data recorded
        yet" -- it is legitimate data, never a configuration error. The
        C1 refusals below are all about a file that was never an RTB
        database in the first place, which is a different thing entirely.
        Likewise an empty-but-parseable `terminals.yaml` (zero terminals)
        loads fine and is accepted; only a file the loader REJECTS is an
        operator error.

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
        normal empty-database behavior. `phase-8-round2` C2 keeps that
        placement for the same reason and adds a second one: the registry
        check now RUNS the loader, which is real work that in-process
        consumers must not be forced to pay for at construction time.
        """
        self._validate_db_path()
        self._validate_registry_path()

    # Every message below interpolates the path with `str()`, never `!r`:
    # on Windows `repr()` escapes each separator, so a reported path reads
    # `'C:\\Users\\...'` and no longer matches what the operator actually
    # typed on the command line.

    def _validate_db_path(self) -> None:
        """`--db` must be an existing, non-empty SQLite file already
        carrying an RTB schema (`phase-8-consolidated-audit` C1, widened
        by `phase-8-round2` C1).

        Each condition below gets its OWN message, because they call for
        different operator actions: a typo is a different mistake from
        "I created the file with `touch`", which is different again from
        "this database was written by a newer build". The checks run
        cheapest-first (stat, then a 16-byte header read, then one
        connection issuing two reads), so the common typo never pays for
        a SQLite open."""
        path = Path(self.db_path)
        if not path.exists():
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' does not exist -- refusing to serve. A "
                "missing database file would otherwise be CREATED empty and migrated "
                "on the first request, making a path typo look exactly like an empty "
                f"database. {_INIT_DB_HINT}"
            )
        if not path.is_file():
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' exists but is not a file -- refusing to serve."
            )
        # C1: a 0-byte file is the exact fail-open case the existence
        # check alone let through -- `sqlite3` treats an empty file as a
        # brand-new database, so `rtb.storage.db.connect()` migrates it on
        # the first request and the operator is served a fresh, empty
        # database presented as the real one.
        if path.stat().st_size == 0:
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' is empty (0 bytes) -- refusing to serve. An "
                "empty file is not a database: SQLite would treat it as a brand-new "
                "one and migrate it on the first request, so every endpoint would "
                f"answer as if the real database were simply empty. {_INIT_DB_HINT}"
            )
        with path.open("rb") as handle:
            header = handle.read(len(_SQLITE_FILE_HEADER))
        if header != _SQLITE_FILE_HEADER:
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' is not a SQLite database file (its header "
                f"is not {_SQLITE_FILE_HEADER!r}) -- refusing to serve. "
                f"{_INIT_DB_HINT}"
            )
        # Read-write open, deliberately: the file provably exists by now,
        # so nothing can be CREATED here, and a read-only open would
        # refuse a database left with a hot `-wal` sidecar by a crashed
        # writer -- a legitimate database this gate must not reject.
        # `apply_migrations()` is NOT called: validation must never
        # mutate the schema it is validating.
        try:
            conn = sqlite3.connect(str(path))
            try:
                version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                sentinel = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (_RTB_SENTINEL_TABLE,),
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.DatabaseError as exc:
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' could not be read as a SQLite database "
                f"({type(exc).__name__}: {exc}) -- refusing to serve. {_INIT_DB_HINT}"
            ) from exc
        if version == 0 or sentinel is None:
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' is a SQLite database but carries no RTB "
                f"schema (PRAGMA user_version = {version}, table "
                f"'{_RTB_SENTINEL_TABLE}' "
                f"{'present' if sentinel else 'absent'}) -- refusing to serve. It "
                "would otherwise be migrated in place on the first request and served "
                f"as if it were this installation's database. {_INIT_DB_HINT}"
            )
        # A database written by a NEWER build is the same class of hazard
        # as C2: `apply_migrations()` would raise `SchemaDowngradeError`
        # per request, so the operator would discover it one 5xx at a
        # time instead of once, here, at startup.
        if version > latest_version():
            raise ApiSettingsPathError(
                f"--db (db_path) '{path}' is at schema version {version}, newer than "
                f"the latest migration this build knows ({latest_version()}) -- "
                "refusing to serve. Migrations are forward-only, so every request "
                "would fail; run a build that knows this schema version instead."
            )

    def _validate_registry_path(self) -> None:
        """`--registry` must be an existing file that the REAL loader
        actually loads (`phase-8-consolidated-audit` C1, widened by
        `phase-8-round2` C2).

        Semantic validation, via `load_registry()` itself, is the whole
        point: a startup gate that only checked existence and file-ness
        let a malformed `terminals.yaml` through, and `get_registry`'s
        per-request `load_registry()` then raised while HANDLING A
        REQUEST -- so the operator learned about the corrupt file one
        failed audit at a time. Re-implementing a lighter-weight check
        here would be worse than useless: it could disagree with the
        loader in either direction. The loaded registry is intentionally
        DISCARDED -- `get_registry` keeps reloading per request so each
        entry's derived `installed` flag stays fresh (see this module's
        docstring); this call only proves loadability.

        `Exception` is caught broadly on purpose. `load_registry()`
        documents at least four unrelated failure types
        (`yaml.YAMLError`, `pydantic.ValidationError`,
        `DuplicateTerminalIdError`, `DuplicateRegistryKeyError`) and can
        additionally surface `OSError`/`UnicodeDecodeError` from its own
        `read_text()`; enumerating them would silently fail OPEN the day a
        fifth is added. Every one of them means the same thing here --
        this registry cannot be served -- so all of them fail closed
        identically, with the original type and message preserved in the
        text and the original exception chained."""
        path = Path(self.registry_path)
        if not path.exists():
            raise ApiSettingsPathError(
                f"--registry (registry_path) '{path}' does not exist -- refusing to "
                "serve. Without the terminal registry no audit can resolve its "
                "terminal, so every audit request would fail one-by-one at runtime "
                "instead of once at startup."
            )
        if not path.is_file():
            raise ApiSettingsPathError(
                f"--registry (registry_path) '{path}' exists but is not a file -- "
                "refusing to serve."
            )
        try:
            load_registry(path)
        except Exception as exc:
            raise ApiSettingsPathError(
                f"--registry (registry_path) '{path}' exists but could not be loaded "
                f"({type(exc).__name__}: {exc}) -- refusing to serve. Every audit "
                "request would otherwise fail with this same error, one request at a "
                "time, instead of once here at startup."
            ) from exc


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
