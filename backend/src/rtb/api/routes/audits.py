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
module-level lock's own docstring.

`portable=False`: demo/real audit terminals are standard installs (per
phase-4c decision), distinct from a research terminal's cold-start
portable convention."""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime

from fastapi import APIRouter, Depends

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
    # simply never interleaved with another request's.
    with _MT5_EXECUTION_LOCK:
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
            connection.disconnect()

    return AuditResultResponse.from_audit_result(result)
