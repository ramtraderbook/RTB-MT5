"""FastAPI app factory for `rtb.api` (change `phase-8a-web-api`).

Purely additive read (PR1) + audit-execution (PR2) surface over Phases
1-7 storage. `rtb.api` never imports `rtb.tester`, `rtb.mcp`, or
`rtb.permissions` (spec `web-api`, `terminal-permissions`) -- see
`backend/tests/test_permissions.py::TestApiModuleCoveredByStructuralScan`
for the structural proof.

Exception handlers map domain errors to the HTTP status taxonomy design
decision "HTTP Error Taxonomy": `ApprovedPackageNotFoundError` -> 404;
`TerminalModeRejectedError` (PR2, a KNOWN terminal id whose registry
mode is not `audit_readonly`) -> 403; `TerminalNotInstalledError` /
`TerminalConnectFailedError` -> 503; `AccountInfoUnavailableError` ->
502. An UNKNOWN terminal id is a plain `KeyError` from
`TerminalRegistry.get()`, translated locally at the call site (see FIX-3
below) to 404 -- it never reaches `TerminalModeRejectedError`, which is
only raised once the terminal HAS been found and its mode checked.

Bugfix, `jd-fix-round-1` FIX-3: this factory deliberately does NOT
register a blanket handler for the builtin `KeyError` (it did, prior to
this fix, map every `KeyError` -> 404). A `KeyError` can be raised for
many reasons besides "unknown id looked up by a route" -- e.g. deep
inside `run_audit()` reading a malformed manifest dict -- and mapping
ALL of them to 404 hid genuine internal errors behind a misleading
"not found" response instead of a real 500. The legitimately-unknown-id
cases (`TerminalRegistry.get()`, `CampaignRepository.get()`,
`CandidateRepository.get()`) now translate their OWN `KeyError` locally,
at the call site, via `rtb.api.errors.not_found_from_key_error()` --
see `routes/campaigns.py` and `routes/audits.py`."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from rtb.api.deps import ApiSettings
from rtb.api.errors import TerminalModeRejectedError
from rtb.api.routes.audits import router as audits_router
from rtb.api.routes.campaigns import router as campaigns_router
from rtb.api.routes.packages import router as packages_router
from rtb.audit.errors import ApprovedPackageNotFoundError
from rtb.mt5client.account import AccountInfoUnavailableError
from rtb.mt5client.connection import TerminalConnectFailedError, TerminalNotInstalledError

__all__ = ["TerminalModeRejectedError", "create_app"]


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
    app.include_router(packages_router)
    app.include_router(audits_router)

    app.add_exception_handler(ApprovedPackageNotFoundError, _json_error_handler(404))
    app.add_exception_handler(TerminalModeRejectedError, _json_error_handler(403))
    app.add_exception_handler(TerminalNotInstalledError, _json_error_handler(503))
    app.add_exception_handler(TerminalConnectFailedError, _json_error_handler(503))
    app.add_exception_handler(AccountInfoUnavailableError, _json_error_handler(502))

    return app
