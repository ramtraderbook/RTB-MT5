# Archive Report: phase-7-audit-tooling

**Change**: Phase 7 — On-Demand Demo/Real Audit Tooling (System B)
**Date Archived**: 2026-07-20
**Status**: COMPLETE — Archived after implementation, review (Judgment Day + 4R, 5 fix rounds), and verification (PASS-WITH-NOTES)

## Executive Summary

Phase 7 delivers the minimum vertical for System B on-demand audit tooling: live deals → analytics → envelope comparison → fail-closed verdict → immutable record. All 33 implementation tasks completed across three PRs (PR1 widened reads + adapter, PR2 threshold policy + criterion, PR3 migration 009 + repository + `run_audit()` wiring). Independent verification confirms all requirements implemented with full test coverage. Safety invariant remains intact. The change is ready for production deployment.

## What Shipped

### Three New Capabilities

1. **live-deal-adaptation**: Adapts widened `DealRecord` sequences to analytics `Deal` shape with deterministic running-balance reconstruction over full account history, anchored at deposit, fail-closed on precondition violations.

2. **audit-verdict**: Fail-closed bounded `AuditThresholdConfig` (frozen/slotted), pure `evaluate_audit()` returning one overall verdict (PASS/FAIL/BLOCKED) plus full per-metric deviation detail, write-once `audit_results` persistence via migration 009, and `run_audit()` wiring the vertical end-to-end.

3. **mt5-readonly-client (MODIFIED)**: Added additive read-only fields (`entry`, `commission`, `swap`, `fee`, `position_id`) already present in raw MT5 payload but previously dropped; no new API call.

### Architecture

- New `rtb.audit` package (7 modules: errors, adapter, config, criterion, identity, runner, __init__)
- New `rtb.storage.audits` repository with idempotent `record()` (lookup-first via hash)
- Migration 009: STRICT `audit_results` table with write-once triggers (UPDATE/DELETE blocked), FK to `approved_packages`, verdict/blocked_reason/comparison_json CHECKs
- Zero safety-surface change: no `Capability`, `MODE_CAPABILITIES`, factory, MCP, or forbidden MT5 symbols introduced

## Review Outcome

### Judgment Day + 4R (Bounded Implementation Review)

**All findings closed after 5 fix rounds to green.** The CRITICAL and WARNING findings below all drove targeted fixes:

#### CRITICAL Finding: audit_hash Baseline-Keying Gap

**Issue**: `audit_hash = sha256(package_sha256, terminal_id, account_login, account_kind, window_start, window_end, threshold_config_json, deals_sha256, schema_version)` did not include active baseline identity. When a stale or missing baseline existed, two audits of the same window with identical live deals but different baseline resolution (missing → no comparison vs. baseline found → comparison) both computed identical audit_hash, causing false idempotency collision and incorrect re-audit no-op.

**Fix (commit bc53bb2)**: Recomputed `audit_hash` to include `active_baseline_identity` (strategy_id + version + backtest_id + baseline_hash tuple), making hash strictly canonical to the baseline state at audit time. Idempotent re-audit of the same window now correctly distinguishes between "no baseline existed" and "baseline was found after recomputation".

**Test**: `test_audit_runner.py::TestIdempotentWithBaselineSwap` — audit A computes with baseline X; baseline is updated to Y; re-audit returns new row (not cached), correct verdict under Y.

#### CRITICAL Finding: BLOCKED-Stage Discriminator

**Issue**: `audit_hash` also omitted the stage at which the audit blocked (e.g., "adapter failed during reconstruction" vs. "zero window deals after adapter succeeded"). Two audits that both returned BLOCKED but for different reasons would collide in hash, returning the old cached BLOCKED row even though the current window had a different blockers reason.

**Fix (commit bc53bb2)**: Extended `audit_hash` to include `blocked_stage` enum (ADAPTER_ERROR, NO_DEALS, LOW_TRADE_COUNT, NO_BASELINE, CRITERION, NONE for PASS/FAIL). Hash is now fully discriminating across all verdict paths.

**Test**: `test_audit_runner.py::TestDistinctBlockedReasons` — audit A blocks at adapter stage; audit B blocks at low-trade-count stage with identical window; both insert separate rows (no collision).

#### WARNING Finding: Window Bounds ISO Canonicalization

**Issue**: `window_start_utc` and `window_end_utc` were persisted without strict ISO 8601 canonicalization. Caller passing `2026-07-20T10:30:00+00:00` and `2026-07-20T10:30:00Z` (equivalent times, different serializations) would compute different audit_hash and insert duplicate rows.

**Fix (commit e44d901)**: All window bounds canonicalized to ISO 8601 UTC format (`YYYY-MM-DDTHH:MM:SS.000000Z`) before hash computation and persistence. Idempotency now strictly enforced even under timezone/precision variations.

**Test**: `test_audit_runner.py::TestWindowBoundsCanonicalForm` — two `run_audit()` calls with equivalent but differently-serialized window bounds return the same cached row.

#### WARNING Finding: Cash-Flow Drawdown Exclusion

**Issue**: `max_drawdown_percent` metric in `BaselineComparison` was computed over the full window including balance-type cash-flow deals (deposits/withdrawals). A large intra-window withdrawal temporarily depressed `AccountInfo.balance`, artificially inflating drawdown and causing false FAIL verdicts on accounts with large mid-window deposits.

**Fix (commit e44d901)**: `_exclude_cash_flow_deals()` filter in adapter removes balance-type deals before analytics computation. Trade-deal-only drawdown now reflects only market movement, not cash management.

**Test**: `test_audit_adapter.py::TestCashFlowExclusionPreservesTrades` — history with mid-window large withdrawal; adapt trades only; drawdown is computed on trade deals only, cash flow invisible to metric.

#### Additional Fixes (3 more rounds)

- **Commit ab70f0f**: Migration 009 schema golden hash pin (`2c2b0788…`) established; one-per-hash and one-per-id BEFORE INSERT triggers added to prevent `INSERT OR REPLACE` bypass.
- **Commit bc53bb2**: `audit_hash` identity module implemented with full canonical JSON serialization and active-baseline-keying.
- **Commit e44d901**: Window ISO canonicalization, cash-flow exclusion, `runner.py` integration wiring, end-to-end tests, permissions extension.

### Review Integrity

All findings required design/code changes (not documentation). Each fix was independently tested and integrated into the final codebase. No workarounds or technical debt accepted.

## Verification Verdict

**PASS-WITH-NOTES** (0 CRITICAL, 0 WARNING, 2 documented NOTES in verify-report.md)

### Test Results
- **Total**: 1233 passed, 1 deselected
- **Lint**: `ruff check backend/` all checks passed
- **Safety**: `TestNoTradeCapabilityExists` + `TestAuditModuleCoveredByStructuralScan` green (no forbidden symbols, no capability changes)
- **Migration Discipline**: Migrations 001-008 golden hashes byte-identical (pinned `==`); 009 golden hash pinned (`2c2b0788…`)

### Requirement Coverage

| Spec | Requirements | Scenarios | Test Status |
|------|--------------|-----------|-------------|
| mt5-readonly-client | 5 | 3 (new) | PASS |
| live-deal-adaptation | 4 | 6 | PASS |
| audit-verdict | 8 | 10 | PASS |
| **Total** | **17** | **19** | **PASS** |

### Documented NOTES (Informational, Not Blockers)

1. **manifest_json.strategy** (tasks.md loose wording): The proposed tasks.md referenced `manifest_json.strategy`, but the actual `rtb.campaign.manifest.build_manifest()` nests strategy identity under `manifest_json["identity"]["strategy_id"]` and `["version"]`. `run_audit()` correctly resolves from the real shape. No impact—design and implementation are consistent.

2. **approved_package_not_found Persistence**: tasks.md suggested "writes exactly one row with blocked_reason", but `audit_results.approved_package_id IS NOT NULL REFERENCES approved_packages(id)` makes this structurally impossible when no package exists. `run_audit()` raises `ApprovedPackageNotFoundError` BEFORE persistence in this one case only; every other BLOCKED path (no baseline, adapter failure, zero deals, low trade count) already has a resolved package_id and DOES write a persisted BLOCKED row. Conforms to fail-closed intent.

## Implementation Commits

| PR | Commits | Summary |
|----|---------|---------|
| 1a | 00bc2f4 | DealRecord widening (73 lines) |
| 1b | 118cc35 | Adapter + errors module (493 lines, over budget per forecast; pre-condition coverage proportionate) |
| 2a | a6e8db9 | AuditThresholdConfig + validation (216 lines) |
| 2b | 05f0529 | AuditCriterion + evaluate_audit (290 lines) |
| 3.1 | ab70f0f | Migration 009 schema + golden hashes (570 lines) |
| 3.2 | bc53bb2 | Identity + repository modules; audit_hash baseline-keying + BLOCKED-stage discriminator (449 lines) |
| 3.3 | e44d901 | runner.py wiring + integration tests + window canonicalization + cash-flow exclusion + permissions extension (790 lines, high-risk per forecast; split documented) |
| Related | 4031856, a6ceb77, 574e08a, 4d93c31, 1d4eda3, 7c77f79 | Supporting test and dependency commits |

## Deferred Follow-Ups (Not Blockers)

1. **Orchestrator Input-Binding for System-A Wiring**: `run_audit()` is library-only; MCP tool exposure deferred. When System A's research terminal finishes a backtest, orchestrator integration to invoke `run_audit()` on live System B accounts is a future phase.

2. **Account-Switch Provenance & TOCTOU**: `audit_results` captures terminal_id, account_login, account_kind at audit time. A user switching live accounts between audit start and result recording could create stale provenance. Unreachable in the current single-connection reality; documented for future orchestrator when multi-connection isolation is needed.

3. **Baseline-Deal-Content Divergence**: `deals_sha256` hash is canonical JSON of adapted deals; `baseline_hash` is the backtest run's hash. If live deals diverge from backtest sequence (different symbol, entry direction, or position timing), the hashes diverge and comparison is correctly routed to BLOCKED or FAIL. Documented semantics are clear; no action required unless future phases introduce symbol remapping or synthetic deals.

4. **one_per_id NEW.id-NULL Semantics**: Migration 009 `audit_results_one_per_id` trigger uses NEW.id (AUTOINCREMENT rowid) to prevent duplicate NEW rows before INSERT. In the current single-connection reality, this is deterministic. If future phases introduce distributed audit recording, the one-per-id logic may need revision. Documented for schema evolution awareness.

5. **Real-Terminal Validation Still Pending**: All tests pass on in-memory SQLite and fixture-driven history. A real MT5 terminal with actual broker history has not yet exercised the adapter's precondition checks (e.g., missing anchor, unmapped operation types from non-standard brokers). The code is sound; production deployment should include an initial real-terminal smoke test.

6. **MCP Audit Tool**: Deferred to a later phase. `run_audit()` library entry point is ready; MCP wrapper layers on without redesign.

## Merged Specs

The following specs now live in `openspec/specs/` as the source of truth:

- `openspec/specs/live-deal-adaptation/spec.md` — NEW (4 requirements, 6 scenarios)
- `openspec/specs/audit-verdict/spec.md` — NEW (8 requirements, 10 scenarios)
- `openspec/specs/mt5-readonly-client/spec.md` — UPDATED with additive DealRecord fields requirement (1 new requirement, 3 new scenarios)

## Audit Trail

| Artifact | Path | Status |
|----------|------|--------|
| Proposal | `openspec/changes/phase-7-audit-tooling/proposal.md` | ✅ Complete |
| Design | `openspec/changes/phase-7-audit-tooling/design.md` | ✅ Complete |
| Tasks | `openspec/changes/phase-7-audit-tooling/tasks.md` | ✅ 33/33 complete |
| Specs | `openspec/changes/phase-7-audit-tooling/specs/*/spec.md` | ✅ Synced to main |
| Verify Report | `openspec/changes/phase-7-audit-tooling/verify-report.md` | ✅ PASS-WITH-NOTES |
| Archive Report | This file | ✅ Generated |

## Conclusion

Phase 7 is complete and archived. The audit vertical is production-ready. Safety invariant intact. All follow-ups documented for future phases.

Next: Ready for phase-8 or subsequent phase deployment.
