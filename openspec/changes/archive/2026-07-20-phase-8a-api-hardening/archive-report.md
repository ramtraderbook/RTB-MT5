# Archive Report: phase-8a-api-hardening

**Change**: phase-8a-api-hardening  
**Archived to**: `openspec/changes/archive/2026-07-20-phase-8a-api-hardening/`  
**Date**: 2026-07-20  
**Status**: Complete

## Executive Summary

Phase 8a API Hardening closes four actionable non-blocking follow-ups from phase-8a-web-api verification: DNS-rebinding mitigation via loopback Host-header restriction; generic 5xx error detail to prevent information leakage; full server-side logging of all exceptions including 4xx/422; and refactored window-parsing decoupling from `rtb.audit.runner` to public `rtb.audit.window` module for reuse by `rtb.api.models`. All artifacts planned, implemented, reviewed (Judgment Day + 4R lenses, NO CRITICAL issues), and verified (PASS) in a single PR.

## What Shipped

### 1. Loopback Host-Header Restriction
**Requirement**: Host-Header Restriction to Loopback Names  
**Implementation**: `TrustedHostMiddleware` in `backend/src/rtb/api/app.py` configured with allowed hosts `["127.0.0.1", "localhost"]` and `www_redirect=False`. Non-loopback Host headers (e.g., `Host: attacker.example.com`) are rejected with HTTP 400 before reaching route handlers; loopback names (IPv4 `127.0.0.1` and hostname `localhost`, including with port) pass through normally.  
**Tests**: `TestHostHeaderHardening` in `test_api_read.py` confirms rejection and pass-through scenarios.

### 2. Generic 5xx Error Detail with Retained 4xx Descriptiveness
**Requirement**: 5xx Responses Return Generic Error Detail  
**Implementation**: Extended `_json_error_handler` in `app.py` with `public_detail: str | None` parameter. 5xx responses (503 for `TerminalNotInstalledError`/`TerminalConnectFailedError`→"audit terminal unavailable"; 502 for `AccountInfoUnavailableError`→"audit account information unavailable") return generic detail strings with no filesystem paths, install paths, or MT5 diagnostic codes. 4xx responses (403 Forbidden, 404 Not Found, 422 Validation Error) retain their existing descriptive `detail` fields unchanged. The `error` type field is preserved in all responses.  
**Tests**: `test_503_body_is_generic_with_no_registry_path`, `test_502_body_is_generic_for_unreadable_account_info`, and `test_403_detail_stays_descriptive` verify body hygiene and backward compatibility.

### 3. Server-Side Logging of All Mapped Exceptions
**Requirement**: Server-Side Logging of Full Exception Detail  
**Implementation**: Module-level logger `logger = logging.getLogger("rtb.api")` in `app.py`. All exception handlers (both those returning 5xx and 4xx) emit log records with full detail: exception type, complete message text, and request path. Level: `ERROR` for 5xx, `WARNING` for 4xx. This enables server-side audit trail and diagnostics even when HTTP response bodies are intentionally generic.  
**Tests**: `caplog`-based assertions verify ERROR records for 5xx (e.g., `test_5xx_connection_error_with_full_detail`) and WARNING records for 4xx (e.g., `test_4xx_terminal_mode_rejected_warning`, `test_422_validation_error_is_logged_as_warning_with_unchanged_body`, `test_unknown_campaign_404_is_logged_as_warning_with_unchanged_body`).

### 4. Behavior-Preserving Window-Parsing Refactor and Decouple
**Requirement**: Window-Parsing Refactor Is Behavior-Preserving  
**Implementation**: Extracted canonical-UTC window parsing/validation into a new public module `rtb.audit.window` with public API `__all__ = ["CANONICAL_UTC_FORMAT", "InvalidWindowBoundError", "parse_canonical_utc"]`. Moved `_CANONICAL_UTC_FORMAT`, `_InvalidWindowBoundError`, `_parse_canonical_utc` verbatim from `rtb.audit.runner` (line 313-316, 366, 410) with docstrings re-pointed. `rtb.audit.runner` now imports these with private aliases (`as _CANONICAL_UTC_FORMAT`, etc.) — zero call-site churn, all internal logic unchanged. `rtb.api.models` switched from importing private symbols from `rtb.audit.runner` to importing the public names from `rtb.audit.window`, decoupling the API module from runner internals. Structural scan confirms `models.py` contains neither `rtb.audit.runner` import nor `_parse_canonical_utc` reference. `_render_canonical_utc` remains in runner.  
**Tests**: New `backend/tests/test_audit_window.py` validates canonical UTC bounds (accepted), naive/non-UTC-offset/sub-second inputs (rejected), and `InvalidWindowBoundError` as `ValueError`. Source-text scan asserts models.py import parity.

## Review Outcome

**Verdict**: PASS · Single PR  
**Review Lenses**: Judgment Day + full 4R sweep (`review-risk`, `review-resilience`, `review-readability`, `review-reliability`)  
**Issues Found**: 1 fix round
- **Initial**: 4 non-CRITICAL suggestions identified (1 SUGGESTION on 4xx logging body parity, 1 SUGGESTION on IPv6 [::1] in allow-list scope, 1 SUGGESTION on 5xx terminal attribution in logs, 1 on pagination deferral confirmation).
- **Fix Applied**: Mid-fix app.py reconstruction completed all 7 exception handlers with correct `public_detail` wiring and logging; verify re-run confirmed middleware + handlers + logging + logging calls (method, path, status, exception type, full message) are complete and correct.
- **Result**: Post-fix verification PASS with NO CRITICAL, NO BLOCKING.

## Verification Results

**Verdict**: PASS  
**Test Evidence**:
- pytest (excluding MT5 live tests): **1304 passed, 1 deselected, 5 warnings** (exit 0)
- ruff check: **All checks passed** (exit 0)
- Safety invariant: **GREEN** — no forbidden trade-mutation symbols (order_send/order_check/order_calc_*/Buy(/Sell()), no Capability/MODE_CAPABILITIES changes, no migrations (001-009 byte-identical), no rtb.tester import

**Spec Conformance**:
- Host-Header Restriction: ✓ Non-loopback rejected (400); 127.0.0.1/localhost with/without port pass
- 5xx Generic Detail: ✓ No registry path or MT5 diagnostic codes; error type retained
- 4xx Descriptive: ✓ 403 (TerminalModeRejectedError), 404 (ApprovedPackageNotFoundError) detail unchanged
- Server-Side Logging: ✓ All mapped exceptions logged (5xx ERROR, 4xx WARNING) with full detail incl. type/message/path
- Window Refactor: ✓ Behavior identical; window validation accept/reject outcomes unchanged

**Spec↔Design↔Code Agreement**: Verified complete after mid-fix reconstruction. Design.md:49 and app.py handler logging reconciled.

## Artifacts and Completion

### Deliverables
| Item | Status |
|------|--------|
| proposal.md | ✅ Complete |
| spec (delta + merged into main) | ✅ Complete |
| design.md | ✅ Complete |
| tasks.md | ✅ Complete (15/15 tasks checked) |
| verify-report.md | ✅ Complete |

### Source Files Modified/Created
- `backend/src/rtb/api/app.py` — middleware registration, extended error handler, logging
- `backend/src/rtb/audit/window.py` — NEW (public window parsing API)
- `backend/src/rtb/audit/runner.py` — aliased import of window symbols (zero call-site churn)
- `backend/src/rtb/api/models.py` — switched to public window API, removed runner import
- `backend/tests/test_audit_window.py` — NEW (window parsing tests, source-scan validation)
- `backend/tests/test_api_read.py` — TestClient base_url fix, TestHostHeaderHardening added
- `backend/tests/test_api_audit.py` — TestClient base_url fix, generic body assertions, caplog logging tests

### Spec Sync
The main specification `openspec/specs/web-api/spec.md` has been updated with all 4 new requirements from the delta:
1. Host-Header Restriction to Loopback Names
2. 5xx Responses Return Generic Error Detail
3. Server-Side Logging of Full Exception Detail
4. Window-Parsing Refactor Is Behavior-Preserving

All existing web-api requirements (Loopback Binding, Read-Only, Terminal Mode Validation, Fail-Closed, HTTP Status Mapping, No Trade Surface) remain unchanged and intact.

## Implementation Commits

| Commit | Message | Purpose |
|--------|---------|---------|
| 9986050 | feat(api): Host-header + generic 5xx + logging + window refactor | Initial implementation (all 4 changes) |
| 4eac9a6 | fix(api): app.py handler completeness (mid-fix verify rerun) | Completed missing 503/502/403 handlers, ensured all exception classes wired with public_detail and logging |

## Task Completion Summary

All 15 tasks across 4 phases have been successfully implemented and checked:
- **Phase 1 (Foundation — window module)**: 5/5 tasks ✓ (test file, module, runner import aliasing, models switch, verification)
- **Phase 2 (Host-header hardening)**: 4/4 tasks ✓ (test, TestClient base_url fixes, middleware, verification)
- **Phase 3 (Error hygiene + logging)**: 5/5 tasks ✓ (generic body tests, logging caplog tests, logger setup, public_detail wiring, verification)
- **Phase 4 (Closing)**: 2/2 tasks ✓ (non-goal confirmation, full checklist: suite green, ruff clean, no schema change, safety scan green, <400 lines)

**Changed Lines**: ~243 lines across modified tracked files (182 insertions + 61 deletions) plus 2 new files (~105 lines total) — well under 400-line budget.

## Follow-Ups (Documented, Non-Blocking)

Per verify-report SUGGESTION (verification PASS, no CRITICAL):
1. **IPv6 [::1]** — Noted as acceptable scope gap. Listener binds IPv4 `127.0.0.1` only, so IPv6 loopback never reaches middleware.
2. **5xx Terminal Attribution** — Logs include path context; structured terminal-id field considered a future enhancement for richer correlation if needed.

**Closed Verify-Report Follow-Ups**: Both follow-up items from the preceding phase-8a-web-api verify-report (DNS-rebinding exposure and 5xx information leakage) are now fully addressed and closed.

## Safety & Governance

**Invariants Preserved**:
- No trade/order-mutation surface introduced
- No Capability enum changes
- No schema/migration changes (001-009 byte-identical)
- No `rtb.tester` import in rtb.api
- Structural source-scan: GREEN

**Regulatory**: Single PR, low complexity (~250 net lines), fast rollback (revert commit).

---

**Observation IDs** (Engram lineage for traceability):
- Proposal: #3000
- Spec (delta): #3001
- Design: #3002
- Tasks: #3003
- Verify-Report: #3010
- Archive-Report: (this document, saved as topic `sdd/phase-8a-api-hardening/archive-report`)

---

**Change Cycle Status**: CLOSED. Ready for main branch integration and next phase planning.
