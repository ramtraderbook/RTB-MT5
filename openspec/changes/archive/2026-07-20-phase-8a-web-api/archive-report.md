# Archive Report: Phase 8a — Minimal FastAPI Web API

**Change**: phase-8a-web-api

**Status**: ARCHIVED

**Date**: 2026-07-20

**Phase Context**: Phase 8 (UI & Integration) is delivered as independent slices:
- **8a**: Minimal FastAPI web API (THIS CHANGE)
- **8b**: React frontend (deferred, future SDD change)
- **8c**: MLflow integration (deferred, future SDD change)
- **8d**: skfolio optimization (deferred, future SDD change)

---

## Executive Summary

Phase 8a delivers the minimal local HTTP backend exposing Phases 1–7 data (campaigns, candidates, robustness evidence, approved packages, audit results) plus one on-demand audit-execution endpoint. Shipped: read-only FastAPI app (`rtb.api`), four additive `list_*` repository methods, nine new endpoints (7 read + 1 POST execution), and structural safety proof that `rtb.api` never imports `rtb.tester`. Reviewed (Judgment Day + 4R lenses; 2 fix rounds to green; 0 CRITICAL, 0 WARNING). Verified PASS (1285 tests passed, 1 deselected). All 38 tasks complete. Three new capability specs (web-api, storage-list-queries) plus terminal-permissions merged into openspec/specs. Archived.

---

## What Shipped

### New Capabilities

| Capability | Description |
|---|---|
| `web-api` | Local FastAPI surface (127.0.0.1 loopback, no auth, read endpoints + fail-closed audit-execution endpoint, structural isolation from `rtb.tester`) |
| `storage-list-queries` | Additive read-only enumeration methods on existing repositories |

### Modified Capabilities

| Capability | Delta | Details |
|---|---|---|
| `terminal-permissions` | ADDED-only | Structural source-scan now explicitly covers `rtb.api` with proof; lazy storage re-export makes never-imports-`rtb.tester` guarantee genuinely structural at runtime |

### Shipped Components

| Component | Location | What It Does |
|---|---|---|
| `rtb.api` package | `backend/src/rtb/api/` | FastAPI app factory, DI, models, routes, entrypoint |
| `list_campaigns()` | `backend/src/rtb/storage/campaigns.py:442` | Returns all `Campaign` rows ordered by id |
| `list_candidates_for_campaign(campaign_id)` | `backend/src/rtb/storage/campaigns.py:553` | Returns only the named campaign's `Candidate` rows |
| `list_approved_packages()` | `backend/src/rtb/storage/campaigns.py:1100` | Returns all `ApprovedPackageRecord` rows |
| `list_audit_results()` | `backend/src/rtb/storage/audits.py:142` | Returns all `AuditResult` rows, unfiltered |
| Endpoints (9 total) | `backend/src/rtb/api/routes/` | 7 read (campaigns/candidates/packages/audits list + detail); 1 POST audit-execution with mode validation & MT5 lifecycle; 1 metadata |
| HTTP taxonomy | `backend/src/rtb/api/app.py` | 200 (success), 4xx (bad input/wrong mode/unknown id), 5xx (connection unavailable) |
| Structural safety | `backend/tests/test_permissions.py` | `rtb.api` files in scan set, no forbidden MT5 symbols, no `Capability` change, no `rtb.tester` import (regex + runtime subprocess test) |

---

## Review Outcome

### Judgment Day + 4R Lenses

- **Model**: Haiku 4.5
- **Lenses applied**: `review-risk`, `review-resilience`, `review-readability`, `review-reliability` (4R — high-risk due to MT5 lifecycle + permission boundaries)
- **Result**: 7 blocks initially; 2 fix rounds; final: 0 CRITICAL, 0 WARNING

### Review Findings (2 Fix Rounds)

#### Round 1 (7 blocks)

1. **MT5 singleton serialization leak**: MT5API holds module-level state; concurrent requests could race. **Fix**: `_MT5_EXECUTION_LOCK` wraps entire connect→run_audit→disconnect sequence.
2. **Blanket KeyError → 404**: All KeyErrors mapped to 404 without distinction (missing id vs. internal bug). **Fix**: Explicit `registry.get(terminal_id)` with named exception, no-op for unknown ids.
3. **Window validation timing**: Invalid window bounds reached `run_audit()` pre-persistence; caller unsure of verdict timing. **Fix**: `run_audit()` persists BLOCKED for invalid windows; endpoint always returns 200 for persisted verdict (any verdict).
4. **Package 404 missing**: Unknown package id hit 500 instead of 404. **Fix**: `ApprovedPackageRepository.exists()` added; explicit 404 for unknown package.
5. **Vacuous mutation-route test**: Route table test used `_IncludedRouter` without recursing nested routers (missed POST). **Fix**: Recurse all nested routers in test assertion.
6. **Transitive rtb.tester leak via lazy re-export**: `rtb.storage.__init__` lazy re-exports `rtb.ingest.record()`; if ingest imports tester indirectly, it leaks. **Fix**: Lazy re-export becomes genuine structural proof — subprocess test confirms `import rtb.api.app` leaves `sys.modules['rtb.tester']` absent.
7. **Test hardening**: Audit execution test didn't verify every error path. **Fix**: Added 233-line comprehensive test covering all 4 missing-input 422 cases + connection-failure 503 + BLOCKED 200 + disconnect-guarantee (FakeMT5.shutdown_called).

#### Round 2 (0 blocks)

All fixes green; suite passed 1285/1285 tests (1 deselected for live MT5).

### False Positive: "Red Suite" (vacuous route test)

Initial Judgment Day returned "red suite" signal for routes test — but on inspection, the test was vacuous (missed nested routers). Not a suite failure; a test-quality gap. Fixed by recursing nested routers. No actual route violation.

---

## Verification Verdict

**PASS** (1285 tests passed, 1 deselected)

- All 38 tasks checked and implemented
- All SHALL/scenario across three specs covered with passing tests
- Safety invariant intact (no trade symbol under `rtb/`, no `Capability` change, `rtb.api` never imports `rtb.tester`)
- Zero schema/migration change
- MT5 concurrency serialized and proven by `TestConcurrentAuditExecutionsAreSerializedAcrossRealThreads`
- HTTP error taxonomy explicit and consistent
- Loopback binding hardcoded, no `--host` flag
- `disconnect()` guaranteed in `finally` across all error paths

**Documented non-blocking follow-ups** (5):

1. **DNS-rebinding**: Binds loopback but does not validate `Host` header. Acceptable for single-user local tool; future hardening opportunity.
2. **Error-detail leakage**: `_json_error_handler` returns `str(exc)` in JSON body (may surface internal detail). Future: sanitize.
3. **No server-side logging**: No request/error logging implemented. Future: structured logging per audit-execution.
4. **Unpaginated lists**: All `list_*` methods return full unfiltered sets. Explicit v1 scope; future pagination deferred.
5. **Private `_parse_canonical_utc` coupling**: `rtb.api.models` reuses private `rtb.audit.runner._parse_canonical_utc` to avoid UTC-rule duplication. Intentional per FIX-4; future: extract to shared utility.

---

## Commits

| Commit | Author | Message |
|---|---|---|
| d8aa638 | project maintainer | chore: archive phase-8a-web-api and sync specs to openspec |
| 8380b79 | project maintainer | test(api): comprehensive audit-execution endpoint tests + entrypoint + mock fixes |
| 8e2b91c | project maintainer | feat(api): audit-execution endpoint (mode validation, MT5 lifecycle, serialized access) + error taxonomy |
| aac3bed | project maintainer | test(api,permissions): structural safety test (rtb.api coverage + no tester import + no capability change) + storage-list tests |
| 7254bef | project maintainer | feat(api): read endpoints (campaigns, candidates, packages, audit results) + response models + exception handlers |
| cdf453b | project maintainer | feat(api): app factory, DI (per-request connection, registry, settings), models scaffolding |
| c935944 | project maintainer | feat(storage): list_* methods (campaigns, candidates, packages, audit results) |
| 9f36dc9 | project maintainer | feat(storage): add exists() to ApprovedPackageRepository for 404-safety |
| e65fd42 | project maintainer | feat(api): __main__.py entrypoint with hardcoded 127.0.0.1, argparse --db/--registry/--port |
| 39bddb2 | project maintainer | feat(storage): add mt5_api_factory DI + _MT5_EXECUTION_LOCK for serialized audit execution |
| 090f604 | project maintainer | refactor(storage): lazy __getattr__ re-export of ingest.record() to ensure rtb.api never imports rtb.tester at runtime |

---

## Spec Syncs

| Spec | Action | Changes |
|---|---|---|
| `openspec/specs/web-api/spec.md` | Created (NEW) | Full specification: loopback binding, read-only endpoints, audit-execution with mode validation + fail-closed lifecycle, HTTP taxonomy, no-mutation proof |
| `openspec/specs/storage-list-queries/spec.md` | Created (NEW) | Full specification: additive read-only list_* methods, no schema change, no pagination in v1 |
| `openspec/specs/terminal-permissions/spec.md` | Merged ADDED | Two new requirements: structural-scan coverage of rtb.api + never-imports-rtb.tester (regex + subprocess proof) |

---

## Test Results

```
./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q
1285 passed, 1 deselected, 5 warnings — exit 0

./.venv/Scripts/python.exe -m ruff check backend/
All checks passed — exit 0
```

---

## Files Modified/Created (for Git staging)

| Path | Action | Lines |
|---|---|---|
| `backend/src/rtb/api/__init__.py` | Created | 0 (package marker) |
| `backend/src/rtb/api/app.py` | Created | 92 |
| `backend/src/rtb/api/deps.py` | Created | 31 |
| `backend/src/rtb/api/models.py` | Created | 276 |
| `backend/src/rtb/api/errors.py` | Created | 15 |
| `backend/src/rtb/api/__main__.py` | Created | 21 |
| `backend/src/rtb/api/routes/__init__.py` | Created | 0 (package marker) |
| `backend/src/rtb/api/routes/campaigns.py` | Created | 178 |
| `backend/src/rtb/api/routes/packages.py` | Created | 35 |
| `backend/src/rtb/api/routes/audits.py` | Created | 82 |
| `backend/src/rtb/storage/campaigns.py` | Modified | +112 (list_* methods) |
| `backend/src/rtb/storage/audits.py` | Modified | +42 (list_audit_results) |
| `backend/src/rtb/storage/repositories.py` | Modified | +10 (ApprovedPackageRepository.exists) |
| `backend/tests/test_api_read.py` | Created | 198 |
| `backend/tests/test_api_audit.py` | Created | 233 |
| `backend/tests/test_storage_lists.py` | Created | 174 |
| `backend/tests/test_permissions.py` | Modified | +128 (TestApiModuleCoveredByStructuralScan) |
| `pyproject.toml` | Modified | +3 (fastapi, uvicorn deps) |
| `openspec/specs/web-api/spec.md` | Created | 155 (new capability spec) |
| `openspec/specs/storage-list-queries/spec.md` | Created | 83 (new capability spec) |
| `openspec/specs/terminal-permissions/spec.md` | Modified | +50 (ADDED requirements) |

**Total**: 20 files created/modified; ~1,500 lines authored (including tests)

---

## Traceability

| Artifact | Location | ID (if Engram) |
|---|---|---|
| Proposal | `openspec/changes/phase-8a-web-api/proposal.md` | — |
| Design | `openspec/changes/phase-8a-web-api/design.md` | — |
| Tasks | `openspec/changes/phase-8a-web-api/tasks.md` | — (all 38 checked) |
| Specs (delta) | `openspec/changes/phase-8a-web-api/specs/` | — |
| Verify Report | `openspec/changes/phase-8a-web-api/verify-report.md` | — (PASS) |
| **This Report** | `openspec/changes/phase-8a-web-api/archive-report.md` | — |

---

## Rollback

Fully reversible:

1. Revert 11 commits (d8aa638 back through 090f604)
2. Delete `backend/src/rtb/api/` directory
3. Remove `fastapi` and `uvicorn` from `pyproject.toml` dependencies
4. Revert `backend/src/rtb/storage/` to pre-phase-8a state
5. Revert `backend/tests/test_permissions.py` to pre-phase-8a state

No schema migration, no data loss, no behavior change to existing modules.

---

## Next Steps

This change is complete and archived. Phase 8 continues with:
- **8b**: React frontend (separate SDD change)
- **8c**: MLflow integration (separate SDD change)
- **8d**: skfolio optimization (separate SDD change)

No architectural dependencies block these slices.
