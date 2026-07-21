"""FastAPI app factory for `rtb.api` (change `phase-8a-web-api`).

Purely additive read (PR1) + audit-execution (PR2) surface over Phases
1-7 storage. `rtb.api` never imports `rtb.tester`, `rtb.mcp`, or
`rtb.permissions` (spec `web-api`, `terminal-permissions`) -- see
`backend/tests/test_permissions.py::TestApiModuleCoveredByStructuralScan`
for the structural proof.

Exception handlers map domain errors to the HTTP status taxonomy design
decision "HTTP Error Taxonomy": `KeyError` / `ApprovedPackageNotFoundError`
-> 404; `TerminalModeRejectedError` (a non-`audit_readonly` or unknown
terminal, PR2) -> 403; `TerminalNotInstalledError` /
`TerminalConnectFailedError` -> 503; `AccountInfoUnavailableError` -> 502.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from rtb.api.deps import ApiSettings
from rtb.api.routes.campaigns import router as campaigns_router
from rtb.audit.errors import ApprovedPackageNotFoundError
from rtb.mt5client.account import AccountInfoUnavailableError
from rtb.mt5client.connection import TerminalConnectFailedError, TerminalNotInstalledError

__all__ = ["TerminalModeRejectedError", "create_app"]


class TerminalModeRejectedError(Exception):
    """Raised by the audit-execution route (PR2) when the named
    terminal's registry mode is not `audit_readonly`, or the terminal id
    is unknown to the registry -- both refused BEFORE any MT5 connection
    attempt (spec `web-api`, requirement "Audit-Execution Endpoint
    Validates Terminal Mode Before Connecting")."""


def _json_error_handler(status_code: int):
    async def _handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content={"detail": str(exc), "error": type(exc).__name__},
        )

    return _handler


def create_app(settings: ApiSettings) -> FastAPI:
    """Build the `rtb.api` FastAPI app. `settings` is stored on
    `app.state` and resolved per-request by `rtb.api.deps`."""
    app = FastAPI(title="RTB-MT5 API")
    app.state.settings = settings

    app.include_router(campaigns_router)

    app.add_exception_handler(KeyError, _json_error_handler(404))
    app.add_exception_handler(ApprovedPackageNotFoundError, _json_error_handler(404))
    app.add_exception_handler(TerminalModeRejectedError, _json_error_handler(403))
    app.add_exception_handler(TerminalNotInstalledError, _json_error_handler(503))
    app.add_exception_handler(TerminalConnectFailedError, _json_error_handler(503))
    app.add_exception_handler(AccountInfoUnavailableError, _json_error_handler(502))

    return app
