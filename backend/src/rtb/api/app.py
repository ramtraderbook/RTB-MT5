"""FastAPI app factory for the local operator API (`rtb.api`).

The API exposes read projections plus the sanctioned mutation routes and
read-only compatibility POST defined by `rtb.api.route_policy`; none edits
write-once research evidence or adds a trade/order surface. Ordinary loopback
projections are unauthenticated, while divergence and screening decision POSTs
use scoped bearer-principal authentication. `rtb.api` never imports
`rtb.tester`, `rtb.mcp`, or `rtb.permissions` (spec `web-api`,
`terminal-permissions`) -- see
`backend/tests/test_permissions.py::TestApiModuleCoveredByStructuralScan`
for the structural proof. That constraint is why `rtb.api.models`
imports each robustness-config dataclass from its LEAF config module
rather than its package `__init__`; see that module's own docstring.

Exception handlers map domain errors to the HTTP status taxonomy design
decision "HTTP Error Taxonomy": `ApprovedPackageNotFoundError` -> 404;
`MissingLimitsError` / `InvalidCampaignWindowError` (campaign creation,
both raised before any INSERT) -> 422;
`TerminalModeRejectedError` (PR2, a KNOWN terminal id whose registry
mode is not `audit_readonly`) -> 403; `TerminalNotInstalledError` /
`TerminalConnectFailedError` -> 503; `AccountInfoUnavailableError` /
`HistoryUnavailableError` / `MarketDataUnavailableError` -> 502. An
UNKNOWN terminal id is a plain `KeyError` from `TerminalRegistry.get()`,
translated locally at the call site (see FIX-3 below) to 404 -- it never
reaches `TerminalModeRejectedError`, which is only raised once the
terminal HAS been found and its mode checked.

Bugfix, `jd-fix-round-5` FIX-1(b): `HistoryUnavailableError` (raised by
`mt5client.history.get_deals()` on an MT5 IPC `None` return) and
`MarketDataUnavailableError` (the analogous signal from
`mt5client.market`) had NO registered handler here. `run_audit()` itself
now catches `HistoryUnavailableError` and folds it into a persisted
BLOCKED `AuditResult` (see `rtb.audit.runner`'s own fix), so this route
handler is defense-in-depth for any OTHER consumer path that still lets
either exception propagate uncaught -- without it, such a path fell
through to a bare, diagnostic-leaking HTTP 500 instead of the same
generic 502 shape `AccountInfoUnavailableError` already gets.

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
see `routes/campaigns.py` and `routes/audits.py`.

Hardening (change `phase-8a-api-hardening`, spec `web-api`): the app is
wrapped in `TrustedHostMiddleware`, restricting the `Host` header to the
loopback names this server is ever meant to be reached through
(`127.0.0.1`, `localhost`), defeating DNS-rebinding against the
loopback-bound listener. Every 5xx response's `detail` is now a generic,
diagnostic-free string (`public_detail` below) -- no filesystem/install
path or MT5 diagnostic code ever reaches an HTTP client -- while every
4xx response keeps its existing descriptive `detail` unchanged. The full
detail (exception type, message, request path) is always logged
server-side via `logging.getLogger("rtb.api")`, regardless of what the
HTTP body shows.

DELIBERATE, unchanged this round (`jd-fix-round-9`, reviewed and
confirmed out of scope): `AuditResultResponse.blocked_reason` on a 200
BLOCKED verdict (`rtb.audit.criterion`/`rtb.audit.runner`) carries far
richer diagnostics than the genericized 5xx `public_detail` bodies
above -- e.g. the exact non-finite metric name, the offending deal
ticket, or the mismatched account identity. This asymmetry is
INTENTIONAL, not an oversight: a 200-BLOCKED row is the operator's own
audit RESULT (data the caller explicitly requested), not an
error-path leak, and it is only ever reachable through this same
loopback-bound, `TrustedHostMiddleware`-protected listener (see above)
-- degrading it to a generic string would hurt on-call diagnosability
for no corresponding security benefit. Response shape is unchanged.

Bugfix, `jd-fix-round-1` FIX-A: the spec's "4xx exception is also
logged" scenario originally covered only the domain exceptions wired
through `_json_error_handler` above (`ApprovedPackageNotFoundError` ->
404, `TerminalModeRejectedError` -> 403) -- 422 `RequestValidationError`
(malformed request bodies, including a non-canonical window bound) and
the local `HTTPException` 404s (`not_found_from_key_error()`, and
`routes/packages.py`'s unknown-`approved_package_id` 404) bypassed it
entirely and emitted NO `rtb.api` log record. `_logging_http_exception_handler`/
`_logging_validation_exception_handler` below now log first, then
delegate to FastAPI's own default handler for the actual response --
the 422/404 response body and status code are byte-for-byte unchanged
from stock FastAPI behavior; only the log side-effect is added."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler as _default_http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from rtb.api.deps import ApiSettings
from rtb.api.errors import TerminalModeRejectedError
from rtb.api.routes.audits import router as audits_router
from rtb.api.routes.campaigns import router as campaigns_router
from rtb.api.routes.edge_reference import router as edge_reference_router
from rtb.api.routes.final_results import router as final_results_router
from rtb.api.routes.jobs import router as jobs_router
from rtb.api.routes.packages import router as packages_router
from rtb.api.routes.pipeline_map import router as pipeline_map_router
from rtb.api.routes.reports import router as reports_router
from rtb.api.routes.research import router as research_router
from rtb.api.routes.results_source import router as results_source_router
from rtb.api.routes.strategy_library import router as strategy_library_router
from rtb.api.routes.strategy_library_export import router as strategy_library_export_router
from rtb.api.routes.walk_forward_policy import router as walk_forward_policy_router
from rtb.api.routes.workflow import router as workflow_router
from rtb.audit.errors import ApprovedPackageNotFoundError
from rtb.mt5client.account import AccountInfoUnavailableError
from rtb.mt5client.connection import TerminalConnectFailedError, TerminalNotInstalledError
from rtb.mt5client.history import HistoryUnavailableError
from rtb.mt5client.market import MarketDataUnavailableError
from rtb.operator_jobs.mutex import ApiDatabaseMutex
from rtb.operator_jobs.supervisor import (
    reconcile_running_jobs,
    shutdown_owned_jobs,
    start_accepting_jobs,
)
from rtb.serialization import sanitize_non_finite
from rtb.storage.errors import InvalidCampaignWindowError, MissingLimitsError

__all__ = ["TerminalModeRejectedError", "create_app"]

logger = logging.getLogger("rtb.api")

# Bugfix, `jd-fix-round-1` FIX-C: named so the same literal is never
# duplicated between the two `public_detail=` registrations below (both
# `TerminalNotInstalledError` and `TerminalConnectFailedError` map to the
# identical generic 503 body).
_AUDIT_TERMINAL_UNAVAILABLE_DETAIL = "audit terminal unavailable"


def _json_error_handler(status_code: int, *, public_detail: str | None = None):
    """Build an exception handler for `status_code`. The full exception
    detail is always logged server-side (warning for 4xx, error for
    5xx); the HTTP response body's `detail` is `public_detail` when
    given (5xx -- generic, diagnostic-free) or `str(exc)` otherwise (4xx
    -- unchanged, descriptive). `error` always carries the exception type
    name, which is not sensitive on its own."""

    async def _handler(request: Request, exc: Exception) -> JSONResponse:
        log = logger.error if status_code >= 500 else logger.warning
        log(
            "%s %s -> %d %s: %s",
            request.method,
            request.url.path,
            status_code,
            type(exc).__name__,
            exc,
        )
        detail = public_detail if public_detail is not None else str(exc)
        return JSONResponse(
            status_code=status_code,
            content={"detail": detail, "error": type(exc).__name__},
        )

    return _handler


async def _logging_http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Bugfix, `jd-fix-round-1` FIX-A: logs the local `HTTPException` 404s
    (`not_found_from_key_error()`, `routes/packages.py`) server-side as an
    `rtb.api` WARNING before delegating to FastAPI's own default handler
    for the actual response -- body/status are completely unchanged."""
    logger.warning(
        "%s %s -> %d %s: %s",
        request.method,
        request.url.path,
        exc.status_code,
        type(exc).__name__,
        exc.detail,
    )
    return await _default_http_exception_handler(request, exc)


async def _logging_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Bugfix, `jd-fix-round-1` FIX-A: logs every 422 `RequestValidationError`
    (e.g. a malformed/non-canonical audit window bound) server-side as an
    `rtb.api` WARNING before delegating to (a sanitized version of)
    FastAPI's own default handler for the actual response -- the standard
    validation body/422 status are otherwise unchanged.

    Bugfix, change `campaign-config-bound-at-creation` Judgment Day fix
    (completing the WARNING item on `CampaignCreateRequest.spec`): every
    error FastAPI's own default handler builds echoes the RAW offending
    value back in that error's `input` key -- when a rejected value
    contains a live NaN/Infinity float anywhere inside it (e.g. a
    `spec`/`monte_carlo` field a caller declared as `NaN`), Starlette's
    `JSONResponse.render()` encodes with `allow_nan=False` and raises an
    UNCAUGHT `ValueError`, turning the intended 422 into an unhandled 500
    -- the exact outcome `rtb.api.models._reject_non_finite_numbers()`'s
    own docstring says to avoid, just hit from the error-RESPONSE side
    instead of the persistence side. `sanitize_non_finite()` (the same
    helper this codebase already applies before every persisted
    `json.dumps(..., allow_nan=False)`, see `rtb.serialization`) is
    reused here for the identical reason: the client still gets a clean
    422 with the offending value visible as `null`, and this response
    body never carries a live non-finite float into a `json.dumps` call
    that forbids one."""
    logger.warning(
        "%s %s -> 422 %s: %s",
        request.method,
        request.url.path,
        type(exc).__name__,
        exc.errors(),
    )
    content = sanitize_non_finite(jsonable_encoder(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": content})


def create_app(settings: ApiSettings) -> FastAPI:
    """Build the `rtb.api` FastAPI app. `settings` is stored on
    `app.state` and resolved per-request by `rtb.api.deps`."""
    # Natural-language request contracts depend on the existing `rtb.flow`
    # model package, whose public facade intentionally imports tester adapters.
    # Keep that graph behind app construction so a plain `import rtb.api.app`
    # remains free of the tester process-launch surface.
    from rtb.api.routes.requests import router as requests_router

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # `create_app` is also used by path-validation tests with a missing
        # database. The real entrypoint validates before serving; this guard
        # keeps factory construction non-creating and fail-closed.
        db_path = Path(settings.db_path)
        mutex = ApiDatabaseMutex(db_path)
        owns_database = False
        try:
            if db_path.is_file():
                mutex.acquire()
                owns_database = True
                start_accepting_jobs(db_path)
                reconcile_running_jobs(db_path)
            yield
        finally:
            if owns_database:
                try:
                    shutdown_owned_jobs(db_path)
                finally:
                    mutex.close()

    app = FastAPI(title="RTB-MT5 API", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost"],
        www_redirect=False,
    )

    # Change `replace-results-source-404-probe`: the React shell used to read a
    # 404 here as "normal operator backend". This router answers
    # `200 {"mode": "operator"}` instead, so a normal page load carries no
    # expected HTTP failure. It is deliberately the ONE router in this app whose
    # handlers take no dependencies at all -- no database, no registry, no
    # settings -- and that is its contract, not an accident: a mode probe that
    # could open (and therefore CREATE) a database, or disclose a filesystem
    # path, would recreate the problem it exists to remove. The isolated results
    # viewer serves the same path from its own handler in
    # `rtb.api.results_viewer` and is untouched by this route.
    app.include_router(results_source_router)
    app.include_router(campaigns_router)
    app.include_router(walk_forward_policy_router)
    app.include_router(final_results_router)
    app.include_router(edge_reference_router)
    app.include_router(packages_router)
    app.include_router(audits_router)
    app.include_router(reports_router)
    app.include_router(pipeline_map_router)
    # Feature `reusable-strategy-library` (T3): the read-only library catalog,
    # dossier and compatibility preview. Included HERE, at module level, because
    # the router itself imports only storage-level modules -- the domain preview
    # evaluator, whose package pulls the generation graph, is imported inside
    # the handlers. See that module's docstring for why, and
    # `test_permissions.py` for the proof that `import rtb.api.app` still leaves
    # `rtb.tester` out of `sys.modules`.
    app.include_router(strategy_library_router)
    app.include_router(strategy_library_export_router)
    app.include_router(research_router)
    app.include_router(requests_router)
    app.include_router(jobs_router)
    app.include_router(workflow_router)

    app.add_exception_handler(ApprovedPackageNotFoundError, _json_error_handler(404))
    app.add_exception_handler(TerminalModeRejectedError, _json_error_handler(403))
    # Change `campaign-config-bound-at-creation`: the two typed refusals
    # `CampaignRepository.create()` raises for a semantically-invalid
    # campaign declaration (limits that are missing/non-positive/
    # non-finite/fractional-where-integral; a window that is not canonical
    # UTC or does not satisfy the train/validation/OOS ordering). Both are
    # raised BEFORE that method's first INSERT, so a 422 here provably
    # leaves no row behind -- which is why they map to 422 rather than
    # 400: they are the same class of failure as pydantic's own
    # request-validation 422, just expressed in rules that live in the
    # repository instead of in the request model. `str(exc)` is preserved
    # (4xx bodies stay descriptive per `_json_error_handler`), and it
    # names only the offending KEYS/bounds -- never a filesystem path or
    # any other server-side detail.
    app.add_exception_handler(MissingLimitsError, _json_error_handler(422))
    app.add_exception_handler(InvalidCampaignWindowError, _json_error_handler(422))
    app.add_exception_handler(
        TerminalNotInstalledError,
        _json_error_handler(503, public_detail=_AUDIT_TERMINAL_UNAVAILABLE_DETAIL),
    )
    app.add_exception_handler(
        TerminalConnectFailedError,
        _json_error_handler(503, public_detail=_AUDIT_TERMINAL_UNAVAILABLE_DETAIL),
    )
    app.add_exception_handler(
        AccountInfoUnavailableError,
        _json_error_handler(502, public_detail="audit account information unavailable"),
    )
    # Bugfix, `jd-fix-round-5` FIX-1(b): defense-in-depth 502 mappings for
    # any consumer path that still lets these two escape uncaught -- see
    # module docstring.
    app.add_exception_handler(
        HistoryUnavailableError,
        _json_error_handler(502, public_detail="audit history data unavailable"),
    )
    app.add_exception_handler(
        MarketDataUnavailableError,
        _json_error_handler(502, public_detail="audit market data unavailable"),
    )
    # Bugfix, `jd-fix-round-1` FIX-A: these two overrides replace FastAPI's
    # own default handlers for the SAME exception types (`app.exception_handlers`
    # is keyed by exact class -- `StarletteHTTPException`/`RequestValidationError`
    # -- so this REPLACES rather than shadows the stock entry). Response body
    # and status code are byte-for-byte identical to stock FastAPI; only the
    # `rtb.api` WARNING log side-effect is added.
    app.add_exception_handler(StarletteHTTPException, _logging_http_exception_handler)
    app.add_exception_handler(RequestValidationError, _logging_validation_exception_handler)

    return app
