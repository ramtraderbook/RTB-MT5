# Verification Report: phase-7-audit-tooling

**Change**: phase-7-audit-tooling (Phase 7 — On-Demand Demo/Real Audit Tooling, System B)
**Mode**: hybrid (Engram + OpenSpec) · **Date**: 2026-07-20
**Verdict**: PASS-WITH-NOTES (0 CRITICAL, 0 WARNING, 2 documented NOTES)

## Executive Summary
Independent SDD verification of phase-7-audit-tooling against its proposal, design, three
spec files, and 33-task plan. All 33 tasks implemented and match real code. Every SHALL /
scenario across `live-deal-adaptation`, `audit-verdict`, and `mt5-readonly-client` has both
implementation and passing test coverage, including every fail-closed path. Safety invariant
intact. Migrations 001–008 byte-identical (golden hashes unchanged); 009 additive + pinned.
Full suite green: **1233 passed, 1 deselected**; `ruff check backend/` clean.

## Build / Test / Lint Evidence
| Gate | Command | Result |
|------|---------|--------|
| Tests | `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` | **1233 passed, 1 deselected**, 4 collection warnings (pre-existing `TesterDeal` dataclass, unrelated) |
| Lint | `./.venv/Scripts/python.exe -m ruff check backend/` | **All checks passed!** |

(apply-progress cited 1214 passed; count grew to 1233 as more tests landed — no regressions, all green.)

## Task Completeness — 33/33 [x], spot-checked against code
- PR1 (1.1–1.12): `DealRecord` += `entry, commission, swap, fee, position_id` and `AccountInfo` += `trade_mode` present in `types.py`; mapped in `history.py`/`account.py` from existing payload (no new API call). Adapter with ordering, anchor, precondition fail-closed, cross-check present in `adapter.py`. VERIFIED.
- PR2 (2.1–2.7): `AuditThresholdConfig`/`MetricTolerance` frozen/slotted + `_validate()` fail-closed; `evaluate_audit()` pure taxonomy in `criterion.py`. VERIFIED.
- PR3 (3.1–3.14): migration 009, `AuditResultRepository`, `compute_audit_hash`/`compute_deals_sha256`, `run_audit()` wiring, public exports, permissions scan extension. VERIFIED.

## Spec Conformance
### mt5-readonly-client (1 req, 3 scenarios) — PASS
Widened fields present + mapped; single `history_deals_get()` call; existing callers unaffected. Tests in `test_client.py`.

### live-deal-adaptation (4 reqs, 6 scenarios) — PASS
Adapter maps widened sequences to `Deal` shape (`fee` folded into `commission` per design — documented); deterministic running-balance reconstruction over full history incl. balance-type deals; fail-closed on all preconditions (empty, non-anchored, duplicate ticket, unmapped type/entry, cross-check outside tolerance) raising `BalanceReconstructionError` with no partial output; no MT5 API surface in adapter. Tests: `test_audit_adapter.py`.

### audit-verdict (8 reqs, 10 scenarios) — PASS
- Config fail-closed & bounded; same policy demo/real (no account-kind branch). `test_audit_config.py`.
- `AuditCriterion` pure with default; deterministic. `test_audit_criterion.py`.
- `evaluate_audit()` one overall verdict + full comparison payload, no per-metric flag. Taxonomy tests present (PASS/FAIL/None→BLOCKED/low-trade→BLOCKED + negative-baseline adverse direction).
- Missing/stale baseline → BLOCKED never PASS; adapter failure → BLOCKED. `test_audit_runner.py::TestBlockedPaths`.
- `audit_results` write-once; first insert; UPDATE/DELETE blocked; INSERT-OR-REPLACE resisted. `test_storage_schema_migration_009.py`.
- `run_audit()` wires vertical fail-closed end-to-end (happy PASS + every BLOCKED path). VERIFIED.
- No trade/order-mutation capability introduced; structural scan green.
- Migration 009 strictly additive; golden hashes 001–008 unchanged.

### Fail-closed paths explicitly verified (never a silent PASS)
missing/stale baseline (`test_no_active_baseline_blocks`), each reconstruction precondition (`test_audit_adapter.py::TestPreconditionsFailClosed`), invalid window bounds (`test_invalid_window_bound_yields_blocked_not_a_crash`), all-cash-flow window (`test_all_cash_flow_window_blocks_fail_closed`), zero window deals, trade_count<min_trades. All BLOCKED, each persists exactly one row with `blocked_reason`.

### Product decisions confirmed
Overall verdict + per-metric `comparison_json` persisted (both); FAIL informational (no mutation path); baseline metrics + `approved_package_id` FK envelope; same demo/real policy; library-only `run_audit()` trigger (no MCP/Capability change).

## Safety Invariant — PASS
No forbidden MT5 trade symbol anywhere under `backend/src/rtb/`; no `Capability`/`MODE_CAPABILITIES` change; `rtb.audit` imports only read/compute surfaces (no `rtb.permissions`/`rtb.mcp`). `test_permissions.py::TestNoTradeCapabilityExists` + `TestAuditModuleCoveredByStructuralScan` prove `rtb/audit/` is inside `_scan_target_py_files(_REPO_RTB_SRC)`. Green.

## Migration Discipline — PASS
Migrations 001–008 golden hashes byte-identical (pinned `==` in both `test_storage_schema_migration_008.py` and `_009`; only version-count assertions relaxed to forward-compatible `>=`/prefix, hashes untouched). Migration 009 golden hash pinned (`2c2b0788…`). Write-once triggers present: `audit_results_no_update`, `audit_results_no_delete`, `audit_results_one_per_hash` (BEFORE INSERT), `audit_results_one_per_id` (BEFORE INSERT). All RAISE messages single string literals (no `||`). STRICT table, FK to `approved_packages`, verdict/blocked_reason/comparison_json CHECKs.

## Determinism & Idempotency — PASS
`audit_hash` keyed on package_sha256, terminal_id, account_login, account_kind, window bounds, threshold_config_json, deals_sha256, schema_version, **active_baseline_identity**, and **blocked_stage** — the last two closing the stale-baseline and same-empty-deals BLOCKED-collision gaps. `record()` looks up `get_by_hash()` first; re-audit is a no-op. Idempotency + baseline-swap + distinct-blocked-reason tests all present and green.

## Documented NOTES (not blockers)
1. `manifest_json.strategy` (tasks.md loose wording) does not exist; `run_audit()` resolves the real shape `manifest_json["identity"]["strategy_id"]/["version"]` from `build_manifest()`. Forced by authoritative manifest schema; documented in tasks.md deviation note.
2. "approved package not found … writes one row" is structurally impossible under `approved_package_id NOT NULL REFERENCES approved_packages(id)`. `run_audit()` raises `ApprovedPackageNotFoundError` BEFORE persistence in that one case (never returns PASS). Every other BLOCKED path persists a row. Documented; conforms to fail-closed intent.

## Deferred follow-ups (documented, not blockers)
Reduced-metric fallback; manifest-evidence reconciliation with baselines; MCP audit tool; windowed-audit blindness to drawdown peaks strictly before `window_start` (noted in `_exclude_cash_flow_deals` docstring).

## Verdict: PASS-WITH-NOTES → next: sdd-archive
