# Proposal: phase-8a-api-hardening

## Intent

Close the 4 actionable non-blocking follow-ups documented in the `phase-8a-web-api` verify report: the unauthenticated loopback listener is exposed to DNS-rebinding from a same-machine browser; 5xx bodies leak `str(exc)` (filesystem install paths, MT5 diagnostic codes); errors are invisible server-side (no logging); and `rtb.api.models` imports `rtb.audit.runner` privates (`_parse_canonical_utc`, `_InvalidWindowBoundError`). All decisions below are confirmed by the orchestrator — encode, do not re-open.

## Scope

### In Scope
1. **Host-header hardening**: Starlette `TrustedHostMiddleware` in `create_app()`, allowed hosts `127.0.0.1` and `localhost` (defeats DNS-rebinding despite loopback bind).
2. **Error-detail hygiene**: 5xx handlers (`TerminalNotInstalledError`/`TerminalConnectFailedError`→503, `AccountInfoUnavailableError`→502) return a GENERIC `detail`; 4xx (404/403/422, user-caused) keep descriptive detail. `error` type field kept.
3. **Server-side logging**: a `logging` logger in the exception-handler path records full detail (exception type, message, request path) even when the HTTP body is generic.
4. **Decouple private import**: move `_parse_canonical_utc`/`_InvalidWindowBoundError` to a public shared module (`rtb.audit.window` — public names, e.g. `parse_canonical_utc`/`InvalidWindowBoundError`); both `rtb.audit.runner` and `rtb.api.models` import it. Behavior-preserving: identical parsing/validation semantics, all existing tests green.

### Out of Scope
- Pagination/filtering on list endpoints — intentional non-goal (single-user local v1, small DB).
- Auth, non-loopback binding, multi-user; any trade surface (forbidden forever); any schema/migration change (001-009 byte-identical).

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `web-api`: Host-header restriction to loopback names; generic 5xx error detail with server-side full logging (4xx detail unchanged).

(Decouple refactor is implementation-only — no `audit-verdict` requirement change.)

## Approach

Single small PR: add middleware + rewrite `_json_error_handler` (generic-detail flag per status class) + logger in `backend/src/rtb/api/app.py`; new `backend/src/rtb/audit/window.py` with the moved functions; `runner.py` and `models.py` switch imports (runner may keep private aliases). Tests: rejected non-loopback Host, generic 5xx body, log-record assertion, unchanged 4xx and window-validation behavior.

## Affected Areas

| Area | Impact |
|---|---|
| `backend/src/rtb/api/app.py` | Modified — middleware, handlers, logging |
| `backend/src/rtb/audit/window.py` | New — public canonical-UTC window parsing |
| `backend/src/rtb/audit/runner.py`, `backend/src/rtb/api/models.py` | Modified — import switch |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| TestClient requests break under TrustedHost | Low | TestClient default host `testserver` — add to allowed list or set client base_url; decide in design |
| Refactor drifts parsing semantics | Low | Move code verbatim; existing runner/API tests stay green |

## Rollback Plan

Revert the single PR commit; no schema/data migration involved.

## Success Criteria

- [ ] Non-loopback `Host` rejected (400); loopback requests unaffected.
- [ ] 5xx bodies contain no path/diagnostic detail; full detail in server log; 4xx unchanged.
- [ ] No `rtb.audit.runner` private imported outside the module; full suite + ruff + structural scan green.

## Proposal question round

Decisions were pre-confirmed by the orchestrator; no open product questions. Residual assumption for user review: `testserver`/TestClient host allowance is an implementation detail left to design.
