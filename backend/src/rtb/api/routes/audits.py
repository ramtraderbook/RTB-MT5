"""On-demand audit-execution endpoint (PR2, spec `web-api`, requirements
"Audit-Execution Endpoint Validates Terminal Mode Before Connecting" and
"Audit Execution Fails Closed With No Partial State").

Flow (design "Audit Execution Flow"): resolve `terminal_id` via the
registry (`KeyError` -> 404, handled by `app.py`'s registered handler);
reject a non-`audit_readonly` mode with `TerminalModeRejectedError`
(-> 403) BEFORE any MT5 connection attempt; `MT5Connection.connect()`
(`TerminalNotInstalledError`/`TerminalConnectFailedError` -> 503); then
`run_audit()` inside a `try`/`finally` so `disconnect()` always runs,
regardless of whether `run_audit()` returns normally or raises.

`portable=False`: demo/real audit terminals are standard installs (per
phase-4c decision), distinct from a research terminal's cold-start
portable convention."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from rtb.api.deps import ApiSettings, get_conn, get_registry, get_settings
from rtb.api.errors import TerminalModeRejectedError
from rtb.api.models import AuditResultResponse, AuditRunRequest
from rtb.audit.runner import run_audit
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode

router = APIRouter()


@router.post("/audits/run", response_model=AuditResultResponse)
def run_audit_endpoint(
    request: AuditRunRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    registry: TerminalRegistry = Depends(get_registry),
    settings: ApiSettings = Depends(get_settings),
) -> AuditResultResponse:
    # Unknown terminal_id -> KeyError, mapped to 404 by app.py's handler.
    # No connection attempt is made -- the lookup happens before any MT5
    # object is even constructed.
    terminal = registry.get(request.terminal_id)

    if terminal.mode != Mode.AUDIT_READONLY:
        raise TerminalModeRejectedError(
            f"terminal_id {request.terminal_id!r} has mode {terminal.mode.value!r}, "
            "not 'audit_readonly' -- refusing to connect"
        )

    connection = MT5Connection(
        api=settings.mt5_api_factory(),
        cfg=TerminalConnectionConfig(
            path=terminal.path,
            installed=terminal.installed,
            portable=False,
        ),
    )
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
