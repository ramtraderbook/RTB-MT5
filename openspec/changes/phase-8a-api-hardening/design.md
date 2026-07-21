# Design: phase-8a-api-hardening

## Technical Approach

Single small PR touching only `backend/src/rtb/api/app.py`, a new `backend/src/rtb/audit/window.py`, import switches in `runner.py`/`models.py`, and tests. Behavior-preserving except: non-loopback `Host` now rejected, 5xx bodies now generic, errors now logged server-side.

## Architecture Decisions

### Decision: TrustedHostMiddleware placement and allow-list

**Choice**: In `create_app()`, immediately after `app.state.settings = settings`:
```python
from fastapi.middleware.trustedhost import TrustedHostMiddleware
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"], www_redirect=False)
```
Starlette strips the port before matching (`127.0.0.1:8000` passes) and rejects non-matching hosts with **400** plain-text `Invalid host header` (not the JSON envelope — acceptable; tests assert status only). `www_redirect=False` so `www.localhost` fails closed instead of redirecting.

**Alternatives considered**: adding `testserver` to the allow-list (weakens the production guarantee for test convenience); custom middleware (reinvents Starlette).
**Rationale**: exact orchestrator-confirmed list; middleware wraps the whole app so router order is irrelevant.

**TestClient resolution**: do NOT allow `testserver`. All 3 construction sites pass `base_url="http://127.0.0.1"`:
- `test_api_read.py:92` (`client` fixture), `:309` (`empty_client`), `test_api_audit.py:74` (`_client`) → `TestClient(create_app(settings), base_url="http://127.0.0.1")`.

### Decision: Error-detail hygiene via optional `public_detail`

**Choice**: extend the existing factory, keep the `error` type field:
```python
logger = logging.getLogger("rtb.api")

def _json_error_handler(status_code: int, *, public_detail: str | None = None):
    async def _handler(request: Request, exc: Exception) -> JSONResponse:
        log = logger.error if status_code >= 500 else logger.warning
        log("%s %s -> %d %s: %s", request.method, request.url.path,
            status_code, type(exc).__name__, exc)
        detail = public_detail if public_detail is not None else str(exc)
        return JSONResponse(status_code=status_code,
                            content={"detail": detail, "error": type(exc).__name__})
    return _handler
```
Wiring in `create_app()`:

| Exception | Status | Detail | Log level |
|---|---|---|---|
| `ApprovedPackageNotFoundError` | 404 | `str(exc)` (unchanged) | warning |
| `TerminalModeRejectedError` | 403 | `str(exc)` (unchanged) | warning |
| `TerminalNotInstalledError` / `TerminalConnectFailedError` | 503 | `"audit terminal unavailable"` | error |
| `AccountInfoUnavailableError` | 502 | `"audit account information unavailable"` | error |

422 (`RequestValidationError`) and the local `HTTPException` 404s from `not_found_from_key_error()` (and `routes/packages.py`'s unknown-`approved_package_id` 404) stay on FastAPI's default *response* — descriptive body, unchanged status — but are NOW also logged server-side (bugfix, `jd-fix-round-1` FIX-A): `create_app()` registers `_logging_http_exception_handler`/`_logging_validation_exception_handler`, which log an `rtb.api` WARNING with the full detail (method, path, status, exception type/detail) and then delegate to FastAPI's own `http_exception_handler`/`request_validation_exception_handler` for the actual response, so the body/status stay byte-for-byte stock. `type(exc).__name__` in the body is not sensitive (class name only).

**Alternatives considered**: separate generic/descriptive handler functions (duplication); scrubbing `str(exc)` with regex (fragile, still leak-prone).
**Rationale**: one parameter, per-registration choice, zero change to the 4xx contract.

### Decision: stdlib module logger, no config in library code

**Choice**: `logging.getLogger("rtb.api")` at module level in `app.py`. No `basicConfig`, no handlers in `app.py`/`models.py`/any library module; tests assert via `caplog`. Each handler logs method, path, status, exception type, and full `str(exc)` (the detail the body no longer carries). Levels: warning for 4xx, error for 5xx.

Bugfix, `jd-fix-round-1` FIX-B: the original claim that "uvicorn's logging config picks it up" is WRONG — `uvicorn.run()`'s default `LOGGING_CONFIG` only configures `uvicorn`/`uvicorn.error`/`uvicorn.access` loggers, never `rtb.api`. Without any handler attached, `rtb.api`'s records only ever reach stderr via `logging.lastResort` (a bare, unformatted, level-less fallback) — diagnostically weak for the one server-side log line this design exists to guarantee. `__main__.main()` now calls `logging.basicConfig(level=logging.INFO)` once, at the entrypoint only (never at library import time), attaching a formatted `StreamHandler` to the root logger that `rtb.api` propagates to. `uvicorn`'s own logger configuration is untouched.
**Alternatives considered**: `structlog`/new dependency (forbidden by proposal); logging inside routes (misses handler-mapped errors).

### Decision: `rtb.audit.window` module (behavior-preserving move)

**Choice**: new `backend/src/rtb/audit/window.py` with `__all__ = ["CANONICAL_UTC_FORMAT", "InvalidWindowBoundError", "parse_canonical_utc"]` — `_CANONICAL_UTC_FORMAT`, `_InvalidWindowBoundError`, `_parse_canonical_utc` moved **verbatim** (bodies untouched; docstrings re-pointed to public names). `_render_canonical_utc` stays in `runner.py`. Runner imports with private aliases so all internal call sites (lines 313-316, 366, 410, `_render_canonical_utc`) need zero edits:
```python
from rtb.audit.window import (
    CANONICAL_UTC_FORMAT as _CANONICAL_UTC_FORMAT,
    InvalidWindowBoundError as _InvalidWindowBoundError,
    parse_canonical_utc as _parse_canonical_utc,
)
```
`models.py` imports the public names (`from rtb.audit.window import InvalidWindowBoundError, parse_canonical_utc`), updates the validator and its docstring; the `rtb.audit.runner` import is removed.
**Alternatives considered**: renaming call sites throughout runner (churn, review noise); making runner's privates public in place (API surface still couples `rtb.api` to the runner).

## Data Flow

    request → TrustedHostMiddleware (400 if Host ∉ {127.0.0.1, localhost}) → routes
    domain exception → _json_error_handler → log full detail (rtb.api logger)
                                           → JSON body (generic 5xx / descriptive 4xx)
    models.py ──→ rtb.audit.window ←── runner.py (aliased)

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/api/app.py` | Modify | middleware, logger, `public_detail` handler, wiring |
| `backend/src/rtb/audit/window.py` | Create | public canonical-UTC parse + error + format constant |
| `backend/src/rtb/audit/runner.py` | Modify | delete moved code; aliased import |
| `backend/src/rtb/api/models.py` | Modify | import public names; validator/docstring update |
| `backend/tests/test_api_read.py` | Modify | `base_url` at 2 sites; new `TestHostHeaderHardening` (evil host → 400; `127.0.0.1:8000` and `localhost` → 200) |
| `backend/tests/test_api_audit.py` | Modify | `base_url` at 1 site; 503 body == generic string, no registry-path substring; `caplog` asserts ERROR record with type + full message; 403 detail still descriptive; 502 generic via FakeMT5 `account_info() -> None` |
| `backend/tests/test_audit_window.py` | Create | parse accepts canonical; rejects naive / non-UTC offset / sub-second; `InvalidWindowBoundError` is `ValueError`; source-text scan: `models.py` contains neither `rtb.audit.runner` nor `_parse_canonical_utc` |

Existing tests assert no 503/403 body detail text (verified), so only the 3 `TestClient` sites need touching; everything else stays green.

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | window parsing semantics identical | direct tests on public names |
| Integration | Host rejection, generic 5xx + logging, unchanged 4xx/422 | TestClient + caplog |
| Structural | no runner-private import outside runner; `rtb.api` still never imports `rtb.tester`/`rtb.mcp`/`rtb.permissions` | source scan (existing + new assertion) |

## Threat Matrix

N/A — no shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. The HTTP host boundary is covered by the dedicated middleware tests above.

## Migration / Rollout

No migration. Schema 001-009 byte-identical. Revert = revert the single PR commit. Estimated diff well under the 400-line budget (~250 lines).

## Safety

No trade/order-mutation surface is added; no `Capability` member is added or granted; no schema change; `rtb.api` still never imports `rtb.tester`, `rtb.mcp`, or `rtb.permissions`. Structural source-scan tests must remain green.

## Open Questions

None — all decisions above are final; tasks/apply follow them without re-opening.
