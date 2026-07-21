# Tasks: Phase 7 — On-Demand Demo/Real Audit Tooling

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~350-450, PR2 ~280-380, PR3 ~550-750 |
| 400-line budget risk | Medium (PR1/PR2), High (PR3) |
| Chained PRs recommended | Yes |
| Suggested split | PR1 → PR2 → PR3 (per design/proposal) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

PR3 bundles migration 009 SQL, repository, `run_audit()` wiring, and a
migration-008-sized golden-hash test file — if the diff lands near or
above ~750 lines, split further into 3a (schema + repository + golden
hashes) and 3b (`runner.py` + end-to-end integration tests) before
opening the PR; the golden-hash pins and trigger tests must land before
`runner.py` regardless.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Widen `DealRecord`/`AccountInfo`, adapter + reconstruction | PR 1 | `pytest backend/tests/test_client.py backend/tests/test_audit_adapter.py -q` | N/A — pure adapter, fixture-driven, no live terminal needed | Revert PR1: adapter/errors modules deleted, `types.py`/`history.py`/`account.py` mapping reverted |
| 2 | `AuditThresholdConfig` + `evaluate_audit()` | PR 2 | `pytest backend/tests/test_audit_config.py backend/tests/test_audit_criterion.py -q` | N/A — pure function, no I/O | Revert PR2: `config.py`/`criterion.py` deleted, PR1 adapter untouched |
| 3 | Migration 009 + repository + `run_audit()` | PR 3 | `pytest backend/tests/test_storage_schema_migration_009.py backend/tests/test_audit_runner.py -q` | N/A — in-memory SQLite + fake connection, no live terminal | Revert PR3: migration 009 additive, DB at version 9 harmless to older readers |

## PR1: Widened reads + adapter + balance reconstruction

- [x] 1.1 `backend/src/rtb/mt5client/types.py`: add `entry, commission, swap, fee, position_id` (no defaults) to `DealRecord`; add `trade_mode: int` to `AccountInfo`.
- [x] 1.2 `backend/tests/conftest.py`: add matching fields to `_RawDeal`/`_RawAccount` fixtures (mechanical; unblocks 1.3-1.4 tests).
- [x] 1.3 `backend/src/rtb/mt5client/history.py`: map new fields in `get_deals()` from the existing `history_deals_get()` payload; no new API call.
- [x] 1.4 `backend/src/rtb/mt5client/account.py`: map `trade_mode` in `get_account_info()`.
- [x] 1.5 Test (RED): `backend/tests/test_client.py` — assert widened fields present on `get_deals()`/`get_account_info()` output and exactly one `history_deals_get()` call (spec `mt5-readonly-client`, all 3 scenarios).
- [x] 1.6 `backend/src/rtb/audit/errors.py`: `AuditError`, `BalanceReconstructionError`.
- [x] 1.7 `backend/src/rtb/audit/adapter.py`: type/entry code maps (`buy|sell|balance`, `in|out`), `adapt_live_deals()` — full-history running-balance reconstruction, in-memory only (`id=seq`, `backtest_id=-1`, `fee` folded into `commission`).
- [x] 1.8 Test (RED, before 1.7 logic finalized): `backend/tests/test_audit_adapter.py::TestFullSequenceAdapts` — full sequence adapts without loss (spec scenario).
- [x] 1.9 Test: `test_audit_adapter.py::TestDeterministicReconstruction` — double-run byte-identical balances; balance-type deal folded before next trade deal (2 spec scenarios).
- [x] 1.10 Test: `test_audit_adapter.py::TestPreconditionsFailClosed` — one case per precondition: empty history, missing/wrong-type anchor, duplicate ticket, unmapped `type`/`entry` code (credit/correction/INOUT/OUT_BY), terminal cross-check outside `balance_tolerance` → each raises `BalanceReconstructionError`, no partial output.
- [x] 1.11 Test: `test_audit_adapter.py::TestNoNewApiSurface` — module-inspection scan finds zero MT5 API calls in `adapter.py` (spec scenario).
- [x] 1.12 PR1 close: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` green; `ruff check` clean; confirm diff ≤400 lines (split 1a/1b if not). DONE — split into 1a (73 lines, commit `00bc2f4`) and 1b (493 lines, commit `118cc35`, over budget — documented as risk, precondition test coverage is proportionate for a safety-critical routine).

## PR2: Threshold config + pure verdict

- [x] 2.1 `backend/src/rtb/audit/config.py`: `MetricTolerance` + `AuditThresholdConfig` (frozen/slotted, default 4 tolerances, `min_trades=30`, `balance_tolerance=0.01`), `__post_init__` → `_validate()` raising `AuditError`.
- [x] 2.2 Test (RED): `backend/tests/test_audit_config.py::TestFailClosedBounds` — one case per bound: empty tolerances, duplicate/unknown metric, bad `adverse`, `max_adverse_pct<=0`, `min_trades<1`, `balance_tolerance<0` → each raises at construction.
- [x] 2.3 Test: `test_audit_config.py::TestSerialization` — `to_dict()`/`to_json()` deterministic; same config/criterion applies with no account-kind branch (spec scenario).
- [x] 2.4 `backend/src/rtb/audit/criterion.py`: verdict constants, `AuditEvaluation`, default `AuditCriterion` callable, `evaluate_audit(comparison, config) -> AuditEvaluation` (pure).
- [x] 2.5 Test (RED): `backend/tests/test_audit_criterion.py::TestDefaultCriterionDeterministic` — same inputs twice → identical bool (spec scenario).
- [x] 2.6 Test: `test_audit_criterion.py::TestEvaluateAuditTaxonomy` — PASS (all gated metrics within tolerance, full detail attached, no per-metric flag); FAIL (≥1 breach, informational, no mutation); BLOCKED when any gated metric's `delta_raw`/`delta_pct` is `None` (incl. zero baseline); `trade_count < min_trades` → BLOCKED (spec scenarios).
- [x] 2.7 PR2 close: full suite green; `ruff check` clean; confirm diff ≤400 lines. DONE — split into 2a (config, 216 lines, commit `a6e8db9`) and 2b (criterion, 290 lines, commit `05f0529`), both under budget.

## PR3: Migration 009 + repository + run_audit() wiring

- [x] 3.1 `backend/src/rtb/storage/schema.py`: append `_MIGRATION_009_AUDIT_RESULTS` (STRICT `audit_results`, FK to `approved_packages`, verdict/blocked_reason/comparison_json CHECKs, `audit_hash UNIQUE`) + `audit_results_no_update`/`audit_results_no_delete` triggers; append `(9, _MIGRATION_009_AUDIT_RESULTS)` to `MIGRATIONS`.
- [x] 3.2 Test (RED, mirrors `test_storage_schema_migration_008.py`): `backend/tests/test_storage_schema_migration_009.py` — golden-hash migrations 001-008 unchanged (reuse 008's pinned hashes) + new `_MIGRATION_009_AUDIT_RESULTS` golden pin; `current_version(conn) == 9`; `MIGRATIONS` has 9 ordered entries; upgrade-from-version-8 path; downgrade below 9 rejected.
- [x] 3.3 Test: `test_storage_schema_migration_009.py::TestWriteOnce` — first INSERT succeeds; direct UPDATE/DELETE raises `sqlite3.IntegrityError`, row unchanged (spec scenario).
- [x] 3.4 Test: `test_storage_schema_migration_009.py::TestInsertOrReplaceGuardResists` — `INSERT OR REPLACE` under `PRAGMA recursive_triggers = OFF` still refused (mirrors migration 008's `*_one_per_candidate` BEFORE INSERT lesson: a BEFORE INSERT one-per-hash/one-per-row guard, not only BEFORE DELETE).
- [x] 3.5 `backend/src/rtb/audit/identity.py`: `compute_audit_hash()` (canonical JSON of package_sha256/terminal_id/account_login/account_kind/window bounds/threshold_config_json/deals_sha256/schema_version, sha256), `compute_deals_sha256()`.
- [x] 3.6 `backend/src/rtb/storage/audits.py`: `AuditResult` dataclass + `AuditResultRepository` (`record()` idempotent via `get_by_hash()` lookup-first, `get_by_hash()`, `list_for_package()`) — no ad hoc SQL outside this module.
- [x] 3.7 Test (RED): `backend/tests/test_storage_audits.py` — first `record()` inserts one row; second `record()` with identical hash returns the existing row (no second insert); changed history (different `deals_sha256`) yields a new row.
- [x] 3.8 `backend/src/rtb/audit/runner.py`: `run_audit()` — resolve strategy id/version from `manifest_json.identity.strategy_id`/`.version` (see DEVIATION note below re: `manifest_json.strategy`), fetch full history via `mt5client.history.get_deals()`, `adapter.adapt_live_deals()`, `compare_run_to_active_baseline()`, `evaluate_audit()`, persist via `AuditResultRepository.record()`; any typed failure at any stage after account provenance is resolved → persisted `BLOCKED` row, no partial write.
- [x] 3.9 Test (RED): `backend/tests/test_audit_runner.py::TestHappyPath` — valid window + sound adaptation + passing comparison → `PASS` returned and exactly one row written (spec scenario).
- [x] 3.10 Test: `test_audit_runner.py::TestBlockedPaths` — one case each: approved package not found (DEVIATION: raises `ApprovedPackageNotFoundError` before persistence — see note below); `NoActiveBaselineError` (missing/stale baseline for exact strategy version); adapter `BalanceReconstructionError`; zero window deals; `trade_count < config.min_trades` → each of the latter four returns `BLOCKED`, writes exactly one row with `blocked_reason`, never `PASS` (spec scenarios "no active baseline blocks" / "adapter failure blocks").
- [x] 3.11 Test: `test_audit_runner.py::TestIdempotentReRun` — identical re-audit is a no-op (same row returned, no duplicate insert).
- [x] 3.12 Test: `backend/tests/test_permissions.py::TestAuditModuleCoveredByStructuralScan` — proves the existing `_scan_target_py_files(_REPO_RTB_SRC)` recursive scan already covers `backend/src/rtb/audit/`; asserts zero forbidden MT5 symbols, no `Capability`/`MODE_CAPABILITIES` diff, and no `rtb.permissions`/`rtb.mcp` import from `rtb.audit`.
- [x] 3.13 `backend/src/rtb/audit/__init__.py`: public exports (`run_audit`, `AuditThresholdConfig`, `evaluate_audit`, `AuditError`, `BalanceReconstructionError`, verdict constants).
- [x] 3.14 PR3 close: full suite green (1214 passed, 1 deselected; migrations 001-008's golden-hash tests pass unmodified — non-hash version-exactness assertions in `test_storage_schema_migration_008.py` relaxed to forward-compatible checks, mirroring this same file's own precedent when migration 008 landed on top of 007); `ruff check backend/` clean. Diff exceeded 400 lines per PR3 forecast (High risk) — split into 4 work-unit commits: `ab70f0f` (migration 009 schema + golden hashes, 570 lines), `bc53bb2` (identity + repository, 449 lines), `e44d901` (runner wiring + integration tests + permissions extension, 790 lines) — each documented as a risk/deviation, consistent with the forecast's own ~550-750-line expectation for this PR.

  **DEVIATIONS from tasks.md's literal wording (both forced by the authoritative design/schema, documented per SDD rules):**
  1. `manifest_json.strategy` (tasks.md) does not exist — the actual manifest shape (`rtb.campaign.manifest.build_manifest()`) nests strategy identity under `manifest_json["identity"]["strategy_id"]`/`["version"]`. `run_audit()` resolves from the real shape.
  2. "approved package not found ... writes exactly one row" (tasks.md) is structurally impossible: `audit_results.approved_package_id` is `NOT NULL REFERENCES approved_packages(id)` (migration 009, per design) — there is no valid FK target to write against when no `approved_packages` row exists for the candidate. `run_audit()` raises `ApprovedPackageNotFoundError` BEFORE any persistence attempt in this one case only; every other BLOCKED path (no active baseline, adapter failure, zero window deals, low trade_count) already has a resolved `approved_package_id`/`account_login`/`account_kind` and DOES write a persisted `BLOCKED` row, per spec.

## Implementation Order

PR1 → PR2 → PR3, strictly sequential: PR2's `evaluate_audit()` consumes
`BaselineComparison` only (no PR1 dependency), but PR3's `run_audit()`
wires both PR1's adapter and PR2's criterion, so it must land last.
Within each PR, RED tests precede their GREEN implementation task.
