"""On-demand audit-execution endpoint (PR2, spec `web-api`, requirements
"Audit-Execution Endpoint Validates Terminal Mode Before Connecting" and
"Audit Execution Fails Closed With No Partial State").

Flow (design "Audit Execution Flow"): resolve `terminal_id` via the
registry (`KeyError` -> 404, translated locally here -- bugfix,
`jd-fix-round-1` FIX-3, `app.py` no longer maps every builtin `KeyError`
globally); reject a non-`audit_readonly` mode with
`TerminalModeRejectedError` (-> 403) BEFORE any MT5 connection attempt;
resolve `candidate_id`'s `approved_packages` row via a cheap SQLite read
(-> `ApprovedPackageNotFoundError`/404, bugfix `jd-fix-round-9` G5 --
a fast path only, `run_audit()` keeps its own authoritative check) also
BEFORE any MT5 connection attempt or lock acquisition; `MT5Connection.
connect()` (`TerminalNotInstalledError`/`TerminalConnectFailedError` ->
503); then `run_audit()` inside a `try`/`finally` so `disconnect()`
always runs, regardless of whether `run_audit()` returns normally or
raises. The whole connect->run_audit->disconnect section is serialized
under `_MT5_EXECUTION_LOCK` (bugfix, `jd-fix-round-1` FIX-1) -- see that
module-level lock's own docstring, and `_mt5_execution_lock()` for the
bounded acquire (`phase-8-consolidated-audit` C4) that turns an
unbounded queue wait into an honest 503.

Bugfix, `phase-8-consolidated-audit` C2: `disconnect()` no longer runs
bare in the `finally`. `run_audit()` persists its verdict write-once
BEFORE returning, so a `disconnect()` that raised AFTER a successful run
destroyed a result that was already computed AND stored -- the client
got a 5xx it could not distinguish from "the audit never happened",
while the row sat in `audit_results` forever (and the write-once
idempotency key meant a retry could not even recompute it). Worse, on
the failure path the same bare call MASKED whatever `run_audit()` itself
had raised, replacing a precise domain error (e.g.
`AccountInfoUnavailableError` -> 502) with the teardown error. Both are
now routed through `_disconnect_quietly()`, which keeps `disconnect()`
guaranteed on every exit path while making it structurally incapable of
changing what the caller observes.

`portable=False`: demo/real audit terminals are standard installs (per
phase-4c decision), distinct from a research terminal's cold-start
portable convention."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import ApiSettings, get_conn, get_registry, get_settings
from rtb.api.errors import TerminalModeRejectedError, not_found_from_key_error
from rtb.api.models import AuditResultResponse, AuditRunRequest
from rtb.audit.errors import ApprovedPackageNotFoundError
from rtb.audit.runner import run_audit
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode
from rtb.storage.campaigns import ApprovedPackageRepository

router = APIRouter()

# Same `rtb.api` logger `app.py`'s exception handlers write to, so the
# two server-side diagnostics this module emits directly (a swallowed
# `disconnect()` failure, a lock-acquire timeout) land in the same stream
# under the same name, and `_configure_logging()`'s root handler
# (`rtb.api.__main__`) formats them identically.
logger = logging.getLogger("rtb.api")

# Bugfix, `jd-fix-round-1` FIX-1: guards the whole connect()->run_audit()
# ->disconnect() critical section below. `_default_mt5_api_factory()`
# (`rtb.api.deps`) returns the process-global `MetaTrader5` module -- the
# real MT5 IPC channel is a SINGLE shared, process-wide resource, not one
# per request. FastAPI runs this sync `def` handler in a threadpool, so
# two concurrent `POST /audits/run` calls would otherwise race on that one
# channel: one request's `disconnect()`/`shutdown()` could tear down
# another's still-in-progress session, and a `history_deals_get()` read
# meant for one terminal could be attributed to the wrong `terminal_id` in
# the write-once `audit_results` row. Serializing the whole critical
# section (not just `connect()`/`disconnect()` individually) makes each
# audit execution atomic with respect to the shared MT5 connection.
_MT5_EXECUTION_LOCK = threading.Lock()

# `phase-8-consolidated-audit` C4: the bound on how long a queued request
# waits for `_MT5_EXECUTION_LOCK` before giving up. Chosen against the
# two real timescales this endpoint has: a normal audit execution
# (connect + one history read + disconnect) completes well inside it, so
# a legitimately queued second request still gets its audit run; a
# PATHOLOGICAL holder does not (`TerminalConnectionConfig.timeout_ms`
# alone allows `connect()` to block ~120s), so the queued client is told
# to come back instead of waiting minutes on an open socket. Any finite
# bound below the worst-case hold time restores HTTP-level feedback --
# the exact value only trades "wait a bit longer" against "answer now".
_MT5_LOCK_ACQUIRE_TIMEOUT_SECONDS = 30.0

# Deliberately says nothing about MT5, the lock, the terminal, or the
# other request -- 5xx bodies stay generic (spec `web-api`, requirement
# "5xx Responses Return Generic Error Detail"); the full detail is logged
# server-side in `_mt5_execution_lock()` below.
_AUDIT_EXECUTION_BUSY_DETAIL = "audit execution busy"


@contextmanager
def _mt5_execution_lock() -> Iterator[None]:
    """Acquire `_MT5_EXECUTION_LOCK` with a bounded wait, or fail the
    request with a generic 503 (`phase-8-consolidated-audit` C4).

    The lock's COVERAGE is unchanged -- it still spans the entire
    connect()->run_audit()->disconnect() critical section, is still the
    sole MT5 entry point, is still non-reentrant, and is still released
    on every exit path via this context manager's own `finally`. The only
    change is that the wait for it is now finite. Before this, a second
    concurrent `POST /audits/run` blocked indefinitely inside `with
    _MT5_EXECUTION_LOCK:` while the holder ran a `connect()` that can
    itself take ~120s, pinning an anyio threadpool worker and an open
    per-request SQLite connection for the whole time, with no HTTP-level
    signal of any kind reaching the client.

    Reads the module global by name on both `acquire` and `release` (not
    a captured reference), so a test that monkeypatches
    `_MT5_EXECUTION_LOCK` with a double still fully controls this."""
    if not _MT5_EXECUTION_LOCK.acquire(timeout=_MT5_LOCK_ACQUIRE_TIMEOUT_SECONDS):
        logger.error(
            "POST /audits/run -> 503 %s: could not acquire the process-global MT5 "
            "execution lock within %.1fs -- another audit execution is still inside "
            "its connect()->run_audit()->disconnect() section",
            _AUDIT_EXECUTION_BUSY_DETAIL,
            _MT5_LOCK_ACQUIRE_TIMEOUT_SECONDS,
        )
        raise HTTPException(status_code=503, detail=_AUDIT_EXECUTION_BUSY_DETAIL)
    try:
        yield
    finally:
        _MT5_EXECUTION_LOCK.release()


def _disconnect_quietly(connection: MT5Connection) -> None:
    """Run `connection.disconnect()` so that it can never change what the
    caller observes (`phase-8-consolidated-audit` C2).

    A teardown failure is logged in full (`logger.exception`, so the
    traceback is preserved server-side) and then dropped, because by the
    time this runs there are only two possible states and a raised
    teardown error is wrong in BOTH: `run_audit()` returned, in which
    case its verdict is already computed AND persisted write-once, so
    turning that into a 5xx would hide a stored result behind an error
    the client cannot tell apart from "the audit never ran"; or
    `run_audit()` raised, in which case this call sits in a `finally` and
    a new exception here would REPLACE the original domain error (losing
    e.g. the `AccountInfoUnavailableError` -> 502 mapping) with the
    teardown error.

    `Exception`, not `BaseException`: a `KeyboardInterrupt`/`SystemExit`
    arriving during teardown must still propagate."""
    try:
        connection.disconnect()
    except Exception:
        logger.exception(
            "POST /audits/run: MT5 disconnect() failed -- suppressed so it cannot "
            "mask the audit outcome; the MT5 IPC channel may be left attached"
        )


@router.post("/audits/run", response_model=AuditResultResponse)
def run_audit_endpoint(
    request: AuditRunRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    registry: TerminalRegistry = Depends(get_registry),
    settings: ApiSettings = Depends(get_settings),
) -> AuditResultResponse:
    # Unknown terminal_id -> KeyError, translated to 404 here (bugfix,
    # `jd-fix-round-1` FIX-3 -- `app.py` no longer maps every builtin
    # `KeyError` globally). No connection attempt is made -- the lookup
    # happens before any MT5 object is even constructed.
    try:
        terminal = registry.get(request.terminal_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc

    if terminal.mode != Mode.AUDIT_READONLY:
        raise TerminalModeRejectedError(
            f"terminal_id {request.terminal_id!r} has mode {terminal.mode.value!r}, "
            "not 'audit_readonly' -- refusing to connect"
        )

    # `jd-fix-round-9`, G5: a cheap SQLite read, BEFORE acquiring
    # `_MT5_EXECUTION_LOCK` and BEFORE any MT5 connect attempt -- an
    # unknown `candidate_id` was previously discovered only INSIDE
    # `run_audit()`, i.e. AFTER the lock was already held AND a full
    # connect/disconnect cycle had already completed (connect timeout
    # can be up to 120s), holding the process-global MT5 lock the whole
    # time for a request that could never succeed. This is a FAST PATH
    # only, not a correctness change: `run_audit()` keeps its own
    # authoritative `ApprovedPackageRepository.get()` check (see its own
    # docstring), so a package deleted in the race window between this
    # read and the lock still ends in the exact same 404 -- but for THAT
    # race case specifically, `MT5Connection` is still constructed and
    # `connect()` still runs (and the lock is still acquired) before
    # `run_audit()`'s authoritative check ever gets a chance to run; only
    # the COMMON case -- the package already absent at the time of THIS
    # read, caught right here -- skips the lock and MT5 entirely.
    if ApprovedPackageRepository(conn).get(request.candidate_id) is None:
        raise ApprovedPackageNotFoundError(
            f"candidate_id {request.candidate_id!r} has no approved_packages row -- "
            "nothing to audit"
        )

    connection = MT5Connection(
        api=settings.mt5_api_factory(),
        cfg=TerminalConnectionConfig(
            path=terminal.path,
            installed=terminal.installed,
            portable=False,
        ),
    )
    # FIX-1: the entire connect()->run_audit()->disconnect() critical
    # section is serialized against every other concurrent execution of
    # this same endpoint -- see `_MT5_EXECUTION_LOCK`'s own module-level
    # docstring above. Fail-closed behavior (`connect()`'s
    # `TerminalNotInstalledError`/`TerminalConnectFailedError`, and the
    # guaranteed `disconnect()` in `finally`) is unchanged; execution is
    # simply never interleaved with another request's. C4
    # (`phase-8-consolidated-audit`): the acquire is now bounded -- see
    # `_mt5_execution_lock()`; the section it guards is identical.
    with _mt5_execution_lock():
        connection.connect()  # TerminalNotInstalledError/TerminalConnectFailedError -> 503
        try:
            result = run_audit(
                conn,
                connection,
                candidate_id=request.candidate_id,
                terminal_id=request.terminal_id,
                window_start_utc=request.window_start_utc,
                window_end_utc=request.window_end_utc,
                now_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        finally:
            # C2: still GUARANTEED on every exit path (`finally`), but
            # structurally unable to destroy a persisted result or mask
            # an in-flight `run_audit()` exception -- see
            # `_disconnect_quietly()`.
            _disconnect_quietly(connection)

    return AuditResultResponse.from_audit_result(result)
