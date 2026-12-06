"""Loopback-only entrypoint for `rtb.api` (change `phase-8a-web-api`,
PR2). `python -m rtb.api --db <path> --registry <path> [--port 8010]`
starts a plain `uvicorn` server.

`_LOOPBACK_HOST` is a hardcoded module constant, NOT a CLI flag (design
decision "Entrypoint (Q5)"): a single-user local tool has no reason to
ever listen on a non-loopback interface, and making the host
non-configurable enforces that structurally rather than by convention
(spec `web-api`, requirement "Loopback Binding and Scoped Operator-Decision Authentication").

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
terminal, rather than a 5xx buried in a client response.

Bugfix, `phase-8-round2` C3: `--init-db` is the shipped, explicit way to
create the initial database. `validate_paths()` grew teeth in this same
round (a 0-byte or non-RTB `--db` is now refused, not migrated in place),
and this module is the only entrypoint that can BRING A DATABASE INTO
EXISTENCE -- so without `--init-db` a first-time operator had no
sanctioned way to produce the file the gate demands, and the only
demonstrated remedy was
an ad-hoc `rtb.storage.db.connect(path)` call copied out of the test
suite. The flag is deliberately opt-in and terminal: it creates/migrates
and then EXITS without serving, so the fail-closed default is untouched
and no invocation can ever both create a database and start serving it
(which would reopen the very door C1 closed -- a typo would create the
phantom database and immediately serve it).

Change `mcp-server-launcher` added a SECOND CLI entrypoint under
`backend/src/rtb`: `python -m rtb.mcp` (`rtb/mcp/__main__.py`), the MCP
stdio launcher. Both of its modes run the same READ-ONLY preflight
(`_preflight_db_path`, `file:...?mode=ro`, which cannot create a file),
refusing a missing/0-byte/foreign `--db` outright and pointing the
operator back at `--init-db` here. It ships NO init flag of its own.

`audit_readonly` stops there: it opens `--db` read-only for that
preflight and NEVER migrates it -- a follow-up review round (W1) found
the launcher's earlier UNCONDITIONAL `rtb.storage.db.connect()` call was
migrating an `audit_readonly` operator's database that its 3 read tools
then never referenced, and moved that call inside the `research`-only
branch. Measured after the fix: a full `audit_readonly` stdio session
leaves the database file byte-identical (same sha256, same size). Note
the read-only preflight still creates the usual `-shm`/`-wal` sidecars
next to a WAL-mode database -- SQLite does that for any open of one,
read-only included (the same stray-sidecar effect C1 above describes).
That is filesystem litter beside a path the operator already named, not
a change to the database.

`research` goes on to call `db.connect()`, which DOES migrate -- its
authoring/verify tools genuinely need the schema. So for that mode the
preflight and the later `db.connect()` are two SEPARATE steps in the
same process, not one atomic check.

Disclosed, not solved (the same register as `rtb.audit.runner`'s own
`get_account_info()` TOCTOU comments): a residual window remains between
those two steps -- if the file at `--db` is deleted in between, the
launcher's own `db.connect()` call (a plain `sqlite3.connect()`, same as
this module's own C1 finding) recreates and migrates a phantom database
at that exact path. The window is narrow (back-to-back calls in one
process, not spanning a network hop or a user-facing pause) and its
failure mode is a phantom EMPTY database at the path the operator
already named, not data loss or misattribution elsewhere -- but it is a
real gap, not a theoretical one. So `--init-db` remains the SANCTIONED,
INTENDED way to bring a database into existence; it is not a structural
guarantee that literally nothing else, under any race, can ever create
one."""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sqlite3
from pathlib import Path

import uvicorn

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings, ApiSettingsPathError
from rtb.final_results_sources import (
    FinalResultsSourceError,
    default_final_results_sources_path,
    load_final_results_sources,
)
from rtb.operator_jobs.diagnostics import record_exception
from rtb.operator_jobs.recovery import recover_legacy_jobs
from rtb.operator_jobs.supervisor import run_owned_job
from rtb.storage.db import connect as db_connect
from rtb.storage.errors import OperatorJobRecoveryError, SchemaDowngradeError, StorageError
from rtb.storage.schema import current_version, latest_version

__all__ = ["main"]

_LOOPBACK_HOST = "127.0.0.1"

# User tables only -- SQLite's own internal bookkeeping tables
# (`sqlite_sequence`, `sqlite_stat*`, ...) are not part of any schema's
# identity and must never count as "foreign" (`phase-8-round2` R2).
_TABLE_NAMES_SQL = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
)


def _rtb_table_names() -> frozenset[str]:
    """Every table name a fully-migrated RTB database carries, DERIVED by
    migrating a throwaway in-memory database rather than hardcoded
    (`phase-8-round2` R2).

    A hardcoded list would silently drift the first time a migration adds
    a table, and the drift would surface as `--init-db` refusing a
    perfectly legitimate RTB database."""
    conn = db_connect(":memory:")
    try:
        return frozenset(row[0] for row in conn.execute(_TABLE_NAMES_SQL))
    finally:
        conn.close()


def _refuse_foreign_database(path: Path) -> None:
    """Refuse to adopt a SQLite database at `path` that already carries
    tables this build does not recognise as RTB's (`phase-8-round2` R2),
    leaving the file byte-identical.

    `--init-db` migrates whatever it is pointed at whose `user_version`
    is 0 -- which included a database belonging to a COMPLETELY DIFFERENT
    application: measured before this guard, an `--init-db` against a
    file holding a single `invoices` table exited 0 reporting "initialized
    at schema version 14", and the file came back with RTB's 15 tables
    injected in place alongside `invoices`. Worse, `_validate_db_path()`'s
    refusal for exactly that file class ends with the hint telling the
    operator to run `--init-db`, so FOLLOWING the guidance is what caused
    the damage.

    Deliberately NOT refused here, so the hint keeps pointing somewhere
    that works: a missing file, a 0-byte file (the state `--db`
    validation refuses -- see `_init_db`'s docstring), a SQLite database
    with no user tables at all, and any database whose tables are all
    RTB's (re-running `--init-db` on a real RTB database stays
    idempotent). A file that is not a SQLite database at all is left to
    `db_connect()`, which raises and is reported by `_init_db`'s own
    handler, exactly as before.

    Reads only -- `PRAGMA user_version` and one `sqlite_master` query, no
    `apply_migrations()`, no writes -- so a refusal never mutates the file
    it is refusing. A database NEWER than this build is passed through
    untouched on purpose: `db_connect()` then raises `SchemaDowngradeError`
    and `_init_db` reports that specific, accurate refusal instead of
    mislabelling a future RTB schema as somebody else's data."""
    if not path.exists() or path.stat().st_size == 0:
        return
    try:
        conn = sqlite3.connect(str(path))
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            tables = frozenset(row[0] for row in conn.execute(_TABLE_NAMES_SQL))
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return
    if version > latest_version():
        return
    foreign = sorted(tables - _rtb_table_names())
    if foreign:
        raise SystemExit(
            f"python -m rtb.api: --db '{path}' is an existing SQLite database holding "
            f"tables this build does not recognise as RTB's ({', '.join(foreign)}) -- "
            "refusing to initialize. --init-db would otherwise inject RTB's tables "
            "into another application's database IN PLACE. Nothing was written and the "
            "file is unchanged; point --db at a new path instead."
        )
    # `phase-8-round2 R2`: a NAME-ONLY comparison is not enough on its own. A
    # foreign database whose tables all happen to carry RTB names (`campaigns`,
    # `deals`, ...) leaves `foreign` empty and would sail through -- and because
    # `apply_migrations()` commits each migration in its own transaction, the
    # early migrations would COMMIT into that file before a later one collided,
    # leaving RTB tables permanently injected despite the refusal message
    # claiming nothing was created. `user_version` closes it: RTB stamps a
    # non-zero version the moment its first migration lands, so a file that
    # already holds tables while still reporting version 0 was never written by
    # this project, whatever its tables are called.
    if tables and version == 0:
        raise SystemExit(
            f"python -m rtb.api: --db '{path}' is an existing SQLite database that "
            f"already holds tables ({', '.join(sorted(tables))}) but reports schema "
            "version 0, so it was not created by this project -- refusing to "
            "initialize. Nothing was written and the file is unchanged; point --db "
            "at a new path instead."
        )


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


_OPERATOR_DECISION_ACTOR_ENV = "RTB_OPERATOR_DECISION_ACTOR"
_OPERATOR_DECISION_TOKEN_ENV = "RTB_OPERATOR_DECISION_TOKEN"


def _operator_decision_settings_from_environment() -> dict[str, str]:
    """Load the optional divergence-decision principal from process secrets.

    Both variables deliberately travel through the server process environment,
    never command-line arguments (which are routinely visible to local users).
    They are a pair: a partial or blank configuration is an operator startup
    error rather than a deployment that appears configured but always refuses.
    """
    actor = os.environ.get(_OPERATOR_DECISION_ACTOR_ENV)
    token = os.environ.get(_OPERATOR_DECISION_TOKEN_ENV)
    if actor is None and token is None:
        return {}
    if not isinstance(actor, str) or not actor.strip() or not isinstance(token, str) or not token:
        raise SystemExit(
            "python -m rtb.api: configure both "
            f"{_OPERATOR_DECISION_ACTOR_ENV} and {_OPERATOR_DECISION_TOKEN_ENV}, "
            "or neither."
        )
    return {"operator_decision_actor": actor, "operator_decision_token": token}


DEFAULT_PORT = 8010
"""The port `rtb.api` listens on unless told otherwise.

NOT 8000, and the difference is not arbitrary: on this operator's machine
port 8000 belongs permanently to a DIFFERENT repository (RTB-Flow, an
order-flow backend for Binance futures). Defaulting there meant
`python -m rtb.api` collided with a program that is not this one -- and,
worse, that every report link this project printed pointed at that other
API, where it 404s. A wrong link is worse than no link, because it reads
as a defect in the report rather than as a server on the wrong port.

The singular `rtb.reports_root.DEFAULT_REPORT_BASE_URL` authority and
`frontend/vite.config.ts`'s dev-proxy target must track this value. The
proxy in particular is load-bearing -- this repository's own React shell
reaches the backend through it and through nothing else, so a
port change made here and not there sends every request from that shell
to whatever else happens to be listening.
"""


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m rtb.api")
    parser.add_argument("--db", required=True, help="Path to the SQLite database file.")
    # C3: no longer `required=True` at the argparse level, because
    # `--init-db` genuinely does not need a registry -- it only touches
    # the database. Serving still requires it, enforced right below so a
    # bare `python -m rtb.api --db X` keeps failing with argparse's own
    # exit-code-2 usage error rather than starting a registry-less server.
    parser.add_argument(
        "--registry",
        default=None,
        help="Path to config/terminals.yaml. Required when serving, not for maintenance.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"TCP port to listen on (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--reports-root",
        default=None,
        help=(
            "Directory of generated operator reports to serve at /reports "
            "(default: backend/var/reports, where rtb.reporting writes them). "
            "Serving is read-only; the directory is never created here."
        ),
    )
    maintenance = parser.add_mutually_exclusive_group()
    maintenance.add_argument(
        "--init-db",
        action="store_true",
        help=(
            "Create and migrate the --db database, then exit WITHOUT serving. The "
            "only sanctioned way to produce the initial database; serving never "
            "creates one."
        ),
    )
    maintenance.add_argument(
        "--own-operator-job", default=None, metavar="JOB_ID", help=argparse.SUPPRESS,
    )
    parser.add_argument("--owner-handoff-token", default=None, help=argparse.SUPPRESS)
    maintenance.add_argument(
        "--upgrade-isolated-databases",
        action="store_true",
        help=(
            "Back up, migrate, backfill trade metrics and verify isolated mission/pilot "
            "databases the final-results page reads (never the --db database), then exit. "
            "Current databases with missing metrics use the same verified work-copy path. "
            "A failed upgrade restores its backup; busy, newer or foreign databases are skipped."
        ),
    )
    maintenance.add_argument(
        "--backfill-trade-metrics",
        action="store_true",
        help=(
            "Offline backfill of the latest-schema --db after a verified backup, then exit. "
            "Stop the API, missions and every other writer first; sidecar and active-job "
            "checks cannot prove that no writer can start concurrently."
        ),
    )
    maintenance.add_argument(
        "--recover-operator-jobs",
        action="store_true",
        help=(
            "Offline, fail-closed recovery of legacy v31 operator jobs after a "
            "verified reboot boundary; never signals a process."
        ),
    )
    args = parser.parse_args(argv)
    if args.own_operator_job and args.owner_handoff_token is None:
        parser.error("--owner-handoff-token is required with --own-operator-job")
    if args.owner_handoff_token is not None and not args.own_operator_job:
        parser.error("--owner-handoff-token requires --own-operator-job")
    if (
        not args.init_db
        and not args.backfill_trade_metrics
        and not args.recover_operator_jobs
        and not args.upgrade_isolated_databases
        and not args.own_operator_job
        and args.registry is None
    ):
        parser.error(
            "--registry is required (omit it only for --init-db, "
            "--upgrade-isolated-databases, --backfill-trade-metrics or "
            "--recover-operator-jobs)"
        )
    return args


def _repository_root() -> Path:
    """The checkout root that owns `config/final-results-sources.json`."""
    return Path(__file__).resolve().parents[4]


def _upgrade_isolated_databases(db_path: str) -> None:
    """Upgrade the isolated sources the final-results page reads, then exit.

    The source set is the page's own (`load_final_results_sources()`), so the
    two can never disagree about which databases exist. The `--db` database is
    excluded and never opened or created. Exits 0 unless a database `failed`
    (its original left unchanged) or needs `attention` (for example an upgrade
    interrupted after moving the original aside).
    """
    from datetime import UTC, datetime

    from rtb.storage.isolated_upgrade import (
        prune_isolated_upgrade_backups,
        upgrade_isolated_databases,
    )

    root = _repository_root()
    try:
        sources = load_final_results_sources(
            default_final_results_sources_path(root), api_db_path=db_path, repo_root=root
        )
    except FinalResultsSourceError as exc:
        raise SystemExit(
            f"python -m rtb.api: final-results source registry is invalid: {exc}"
        ) from exc
    now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = upgrade_isolated_databases(
        sources, repo_root=root, api_db_path=db_path, now_utc=now_utc
    )
    for line in report.summary_lines():
        print(line)
    # Retention runs AFTER the upgrade so this run's fresh backups are never
    # candidates; a pruning problem is reported and never changes the exit code.
    try:
        retention = prune_isolated_upgrade_backups(root, now_utc=now_utc)
    except OSError as exc:
        print(f"upgrade backups: not pruned: {type(exc).__name__}: {exc}")
    else:
        for line in retention.summary_lines():
            print(line)
    raise SystemExit(report.exit_code)


def _init_db(db_path: str) -> None:
    """Create and migrate the database at `db_path`, then return so
    `main()` can exit without serving (`phase-8-round2` C3).

    This is the ONE place in the server surface allowed to bring a
    database into existence, and it only ever runs because the operator
    typed `--init-db`. Nothing is silent: on success it prints the
    resulting schema version and the exact path, so an operator who
    mistyped `--db` sees a new database announced at the wrong location
    instead of discovering it later as an inexplicably empty API.

    Deliberately idempotent for an ALREADY-valid database (`connect()`'s
    migrations are idempotent, so re-running just reports the current
    version) and deliberately willing to migrate a 0-byte file in place:
    that is precisely the state `validate_paths()` now refuses to serve
    (`phase-8-round2` C1), and refusing it here too would leave the
    operator with a refusal that points at a command that also refuses.
    A file that is NOT a SQLite database is a different matter -- that is
    someone else's data, and `sqlite3` raising is the right outcome; so is
    a SQLite database that already holds tables that are not RTB's, which
    `_refuse_foreign_database()` turns away BEFORE anything is opened for
    migration (`phase-8-round2` R2).

    Every refusal in this flag is an operator-facing `SystemExit`, never a
    raw traceback -- including the one raised from INSIDE `db_connect()`
    when the target's `user_version` is newer than this build knows
    (`SchemaDowngradeError`, a `StorageError`, which is neither an
    `sqlite3.Error` nor an `OSError` and used to escape uncaught;
    `phase-8-round2` R2)."""
    path = Path(db_path)
    if path.is_dir():
        raise SystemExit(
            f"python -m rtb.api: --db '{path}' is a directory -- refusing to initialize."
        )
    _refuse_foreign_database(path)
    try:
        conn = db_connect(path)
    except SchemaDowngradeError as exc:
        # Raised BEFORE any statement that could mutate the database, so
        # the file is untouched. Same voice (and same remedy) as the
        # serving-side refusal in `deps._validate_db_path()`.
        raise SystemExit(
            f"python -m rtb.api: --db '{path}' is at a schema version newer than the "
            f"latest migration this build knows ({latest_version()}) -- refusing to "
            "initialize. Migrations are forward-only, so nothing was changed; run a "
            f"build that knows this schema version instead ({type(exc).__name__}: {exc})."
        ) from exc
    except (sqlite3.Error, OSError, StorageError) as exc:
        raise SystemExit(
            f"python -m rtb.api: could not initialize the database at '{path}' "
            f"({type(exc).__name__}: {exc}) -- nothing usable was created."
        ) from exc
    try:
        version = current_version(conn)
    finally:
        conn.close()
    print(
        f"python -m rtb.api: database at '{path}' is initialized at schema version "
        f"{version}. Start the server with: python -m rtb.api --db '{path}' "
        "--registry <path to terminals.yaml>"
    )


def _refuse_if_port_is_taken(port: int) -> None:
    """Fail with ONE readable line when something already holds `port`.

    Uvicorn already refuses, correctly -- but it prints "Application
    startup complete." and only THEN the bind error, because it builds
    the app before it opens the socket. An operator reading that top to
    bottom sees a successful start followed by an errno, and the usual
    reaction is to run the command again, which produces the same two
    lines. That happened; this exists because of it.

    Almost always the cause is an instance of this very command already
    serving, in which case nothing is wrong and the answer is to open the
    URL rather than to start anything. So the message says that first.

    NOT A GUARANTEE, and the docstring will not pretend otherwise: the
    probe socket is closed before `uvicorn.run()` opens its own, so a
    process that grabs the port in between still reaches uvicorn's error.
    This turns the COMMON case into a sentence, it does not remove the
    race.

    `SO_REUSEADDR` is deliberately NOT set. On Windows it does not mean
    what it means on Unix -- it lets a bind SUCCEED against a port
    another socket is actively listening on, which would make this
    preflight silently pass in exactly the situation it exists to catch.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((_LOOPBACK_HOST, port))
        except OSError as exc:
            raise SystemExit(
                "\n".join(
                    (
                        f"python -m rtb.api: {_LOOPBACK_HOST}:{port} is already in use "
                        f"({exc.strerror or exc}).",
                        "  Most likely this API is ALREADY RUNNING and there is nothing "
                        "to start:",
                        f"    http://{_LOOPBACK_HOST}:{port}/reports/index.html",
                        "  To see what holds the port:",
                        f"    netstat -ano | findstr :{port}",
                        "  To REPLACE a previous instance of this API (and the "
                        "React shell):",
                        "    ./.venv/Scripts/python.exe scripts/dev.py",
                        "  Port 8010 is deliberate -- 8000 belongs to another repository "
                        "on this machine and frontend/vite.config.ts proxies to 8010, "
                        "so move both or neither (see CLAUDE.md).",
                    )
                )
            ) from exc


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    _configure_logging()
    # C3: creating and serving are mutually exclusive by construction --
    # `--init-db` returns here and never reaches `validate_paths()`,
    # `create_app()` or `uvicorn.run()`.
    if args.init_db:
        _init_db(args.db)
        return
    if args.upgrade_isolated_databases:
        _upgrade_isolated_databases(args.db)
    if args.backfill_trade_metrics:
        from rtb.storage.migration_cli import MigrationSafetyError
        from rtb.storage.operational_trade_metrics import backfill_operational_trade_metrics

        try:
            backup, summary = backfill_operational_trade_metrics(args.db)
        except (MigrationSafetyError, StorageError, sqlite3.Error, OSError) as exc:
            raise SystemExit(f"python -m rtb.api: backfill refused or failed: {exc}") from exc
        print(f"trade metrics backup: {backup}")
        print("trade metrics: " + ", ".join(f"{key}={value}" for key, value in summary.items()))
        if summary['failed']:
            raise SystemExit(1)
        return
    if args.own_operator_job:
        path = Path(args.db).resolve()
        if not path.is_file():
            raise SystemExit(f"python -m rtb.api: --db '{path}' is not an existing regular file")
        try:
            run_owned_job(path, args.own_operator_job, args.owner_handoff_token)
        except Exception as error:
            # Normal SystemExit is an intentional CLI outcome, not owner death.
            record_exception(path, args.own_operator_job, "owner_exception", error)
            raise
        return
    if args.recover_operator_jobs:
        path = Path(args.db).resolve()
        if not path.is_file():
            raise SystemExit(f"python -m rtb.api: --db '{path}' is not an existing file")
        try:
            recovered = recover_legacy_jobs(path)
        except (OperatorJobRecoveryError, RuntimeError, sqlite3.Error) as exc:
            raise SystemExit(f"python -m rtb.api: {exc}") from exc
        print(f"Recovered {len(recovered)} legacy operator job(s) as lost.")
        return
    settings = ApiSettings(
        db_path=args.db,
        registry_path=args.registry,
        final_results_sources_path=default_final_results_sources_path(_repository_root()),
        **_operator_decision_settings_from_environment(),
        **({} if args.reports_root is None else {"reports_root": args.reports_root}),
    )
    # C1: fail closed on a mistyped/absent path BEFORE `create_app()` and
    # before any `sqlite3.connect()` can bring a phantom database into
    # existence. `SystemExit` (not a bare traceback) so the operator sees
    # the same shape argparse itself uses for a bad invocation; the
    # message names the flag and the exact path that failed.
    # `phase-8-round2` C1+C2 widened what this call checks (db contents,
    # registry loadability); the entrypoint's handling is unchanged --
    # one message, at startup, and the server never comes up.
    try:
        settings.validate_paths()
    except ApiSettingsPathError as exc:
        raise SystemExit(f"python -m rtb.api: {exc}") from exc
    # BEFORE `create_app()`, so a port collision costs nothing: building
    # the app opens the database and resolves the presentation assets,
    # and none of that is worth doing for a process that cannot listen.
    _refuse_if_port_is_taken(args.port)
    app = create_app(settings)
    uvicorn.run(app, host=_LOOPBACK_HOST, port=args.port)


if __name__ == "__main__":
    main()
