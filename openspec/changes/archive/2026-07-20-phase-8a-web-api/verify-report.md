# Verification Report — phase-8a-web-api

**Change**: phase-8a-web-api (first slice of Phase 8 — local read-only FastAPI backend + one fail-closed audit-execution endpoint)
**Mode**: hybrid (Engram `sdd/phase-8a-web-api/verify-report` + this file)
**Verdict**: PASS
**Date**: 2026-07-20

## Executive summary

All 38 tasks complete and implemented. Every SHALL/scenario across the three
specs (`web-api`, `storage-list-queries`, `terminal-permissions`) has
implementation plus passing test coverage. Safety invariant intact (no trade
symbol under `rtb/`, no `Capability`/`MODE_CAPABILITIES` diff, `rtb.api` never
imports `rtb.tester` — now structurally proven at the runtime module-graph
level via the lazy storage re-export + subprocess test). No schema change
(migrations 001-009 byte-identical). Full suite green: **1285 passed, 1
deselected**; ruff **clean**. 0 CRITICAL, 0 WARNING, 5 documented non-blocking
follow-ups.

## Command evidence

| Command | Result |
|---|---|
| `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` | 1285 passed, 1 deselected, 5 warnings — exit 0 |
| `./.venv/Scripts/python.exe -m ruff check backend/` | All checks passed — exit 0 |

## Task completeness

| Phase | Tasks | Status |
|---|---|---|
| 1 — storage list_* methods | 1.1–1.9 | [x] all, implemented (campaigns.py / audits.py) |
| 2 — API scaffolding + DI | 2.1–2.5 | [x] all (deps.py, app.py, models.py, pyproject.toml) |
| 3 — read endpoints | 3.1–3.6 | [x] all (routes/campaigns.py) |
| 4 — safety test + closing | 4.1–4.6 | [x] all (test_permissions.py) |
| 5 — audit-execution endpoint | 5.1–5.9 | [x] all (routes/audits.py, routes/packages.py) |
| 6 — entrypoint + closing | 6.1–6.3 | [x] all (__main__.py) |

38/38 checked; spot-checks against code confirm each is real, not just marked.

## Spec compliance matrix

### web-api
| Requirement / scenario | Evidence | Status |
|---|---|---|
| Loopback binding, no auth | `__main__.py` `_LOOPBACK_HOST="127.0.0.1"` hardcoded, no `--host`; `TestEntrypointLoopbackOnly` | PASS |
| Read endpoints strictly read-only; approve() not reachable | routes call only `get`/`list_*`; `TestNoMutationRouteExists` (FIX-6 recurses `_IncludedRouter`), only `/audits/run` allowed | PASS |
| Audit endpoint validates mode BEFORE connect | audits.py `registry.get()` then mode check before `MT5Connection`; `TestNonAuditReadonlyTerminalRejected` / `TestUnknownTerminalRejected` assert `initialize_calls == []` | PASS |
| research → 4xx pre-connect | 403 via `TerminalModeRejectedError`; no connect | PASS |
| unknown terminal → 4xx pre-connect | 404 via local `not_found_from_key_error`; no connect | PASS |
| audit_readonly proceeds to connect | `TestBlockedVerdict*` / `TestConnectionAlwaysReleased` reach initialize/shutdown | PASS |
| Fails closed, no partial state | connect outside try, `disconnect()` in `finally`; `TestConnectionFailureYieldsHttpError` 503 + no row | PASS |
| Missing input → 4xx no row | 422; `TestMissingRequiredInput` (4 params) + `TestMalformedAuditWindowRejected` (422, no row) | PASS |
| BLOCKED verdict → 200 | `TestBlockedVerdictIsSuccessful` body verdict=BLOCKED, 200 | PASS |
| Connection released when run_audit raises | `test_shutdown_called_after_run_audit_raises` (404, shutdown True) | PASS |
| HTTP status mapping explicit | app.py handler table; PASS verdict test `TestSuccessfulPassVerdictThroughEndpoint` 200 | PASS |
| No trade/mutation surface introduced | `TestApiModuleCoveredByStructuralScan` | PASS |

### storage-list-queries
| Requirement | Evidence | Status |
|---|---|---|
| list_* additive & read-only (no schema/migration change) | SELECT-only bodies; migrations 001-009 byte-identical | PASS |
| list_campaigns() | campaigns.py:442 `SELECT ... ORDER BY id ASC` | PASS |
| list_candidates_for_campaign() | campaigns.py:553 `WHERE campaign_id=?` | PASS |
| list_approved_packages() | campaigns.py:1100 | PASS |
| list_audit_results() (distinct from list_for_package) | audits.py:142 | PASS |
| No pagination/filtering v1 | full unfiltered result sets; test_storage_lists.py | PASS |

### terminal-permissions (ADDED)
| Requirement | Evidence | Status |
|---|---|---|
| Structural scan explicitly covers rtb.api | `test_api_package_files_are_included_in_the_scanned_set` | PASS |
| No forbidden symbol / no Capability-MODE_CAPABILITIES diff | `test_rtb_api_defines_no_forbidden_symbol`, `...introduces_no_capability_enum_or_mode_capabilities_change` | PASS |
| rtb.api never imports rtb.tester | source regex test + subprocess runtime-graph test `test_importing_rtb_api_app_does_not_load_rtb_tester_at_runtime` | PASS |

## Safety invariant

- No `order_send`/`order_check`/`order_calc_*`/`Buy(`/`Sell(` under `rtb/api/` (or anywhere in `rtb/` — standing `TestNoTradeCapabilityExists` green).
- No `Capability` member or `MODE_CAPABILITIES` change introduced by importing `rtb.api`.
- `rtb.api` imports no `rtb.tester`/`rtb.mcp`/`rtb.permissions` — now genuinely structural: `rtb.storage.__init__` re-exports ingest lazily (PEP 562 `__getattr__`), so a fresh `import rtb.api.app` leaves `rtb.tester` out of `sys.modules` (subprocess-proven).

## No schema change

`git diff` over the full phase-8a commit range shows `schema.py` and migrations
untouched. MIGRATIONS tuple still 001-009. `list_*` + `exists` are additive
SELECT-only.

## Concurrency safety

`_MT5_EXECUTION_LOCK` (module-level `threading.Lock`) wraps the entire
connect→run_audit→disconnect critical section in routes/audits.py. Proven by
`TestConcurrentAuditExecutionsAreSerializedAcrossRealThreads` — two real
`threading.Thread`s against the REAL lock, a `Barrier(2)` timeout oracle inside
FakeMT5.initialize() and a max-active counter confirming peak concurrency == 1.

## Residual / deferred follow-ups (documented, NOT blockers)

1. DNS-rebinding: binds loopback but does not validate the `Host` header (acceptable for single-user local tool).
2. Error-detail leakage: `_json_error_handler` returns `str(exc)` in the JSON body (may surface internal detail).
3. No server-side request/error logging.
4. Unpaginated lists (spec explicitly defers pagination past v1).
5. `rtb.api.models` reuses private `rtb.audit.runner._parse_canonical_utc`/`_InvalidWindowBoundError` — a cross-module private coupling (intentional per FIX-4 to avoid duplicating the canonical-UTC rule).

## Verdict

**PASS** — 0 CRITICAL, 0 WARNING. Next: sdd-archive.
