# Tasks: Phase 3 — Persistence & Analytics

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1600-2000 (9 src files + 6 test files + pyproject.toml) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 schema+repos -> PR2 ingestion -> PR3 analytics -> PR4 baseline+comparison |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Schema + migrations + repositories | PR 1 | `pytest backend/tests/test_storage_schema.py backend/tests/test_storage_repositories.py -v` | N/A — sqlite3 stdlib only, no MT5 terminal | delete `storage/{db,schema,repositories}.py` + 2 tests, revert pyproject deps |
| 2 | Idempotent report ingestion | PR 2 | `pytest backend/tests/test_storage_ingest.py -v` | N/A — sqlite3 only | delete `storage/ingest.py` + test |
| 3 | Deterministic deal analytics | PR 3 | `pytest backend/tests/test_analytics_pairing.py backend/tests/test_analytics_deals.py -v` | N/A — pandas/numpy pure functions | delete `analytics/` dir + 2 tests |
| 4 | Baseline + comparison | PR 4 | `pytest backend/tests/test_analytics_baseline.py -v` | N/A — sqlite3+pandas only | delete `analytics/baseline.py`, `BaselineRepository.approve`, test |

## Correction — Strategy Identity Model (applied after PR1, before PR2)

**Foundational correction** (see Engram `rtb-mt5/strategy-identity-model` #2860): the original strategy-persistence spec/design/schema/repos inverted the identity model (`magic_number` as shared lineage key, new `strategy_id` per version). Corrected: `strategy_id` = STABLE lineage key shared across versions; `(strategy_id, version)` = UNIQUE; `magic_number` = UNIQUE PER VERSION, globally unique, never shared (it is the per-running-EA account-isolation key). Fixed in the same PR1 slice, before PR2 (ingestion) builds on it — nothing was released/merged yet.

- [x] C.1 Fix spec `strategy-persistence`: "A New Strategy Version" requirement now says new row shares SAME `strategy_id`, new `version`, NEW `magic_number`; duplicate scenarios split into `(strategy_id, version)` duplicate + `magic_number` duplicate; lineage read is by `strategy_id`.
- [x] C.2 Fix spec `baseline-comparison`: "new version...sharing the same magic-number lineage" corrected to "sharing the same strategy_id lineage (with its own new magic_number)".
- [x] C.3 Fix design.md DDL: `strategies` table now `UNIQUE(strategy_id, version)` + `UNIQUE(magic_number)` (was a stray `UNIQUE` on `strategy_id` alone); baselines partial unique index confirmed keyed on `strategy_id` lineage (unchanged, already correct).
- [x] C.4 Fix `backend/src/rtb/storage/schema.py` migration 001 DDL in place (no migration 002 — Phase 3 unreleased): removed `strategy_id TEXT NOT NULL UNIQUE`, added `UNIQUE (magic_number)`.
- [x] C.5 Fix `backend/src/rtb/storage/repositories.py`: `StrategyRepository.register()` now checks `(strategy_id, version)` duplicate and `magic_number` duplicate separately; `get(strategy_id, version)` now takes both keys; `lineage(strategy_id)` now queries by `strategy_id` (was `magic_number`).
- [x] C.6 Fix `backend/src/rtb/storage/errors.py`: `DuplicateStrategyError` renamed/split into `DuplicateStrategyVersionError` + `DuplicateMagicNumberError`.
- [x] C.7 Update `backend/tests/test_storage_repositories.py`: corrected all existing scenarios to the new model + added tests proving a new version with a new magic_number succeeds, duplicate `(strategy_id, version)` rejected, duplicate `magic_number` rejected (same lineage and cross-lineage), and lineage read by `strategy_id` returns all versions.
- [x] C.8 Full suite green (212 passed, 2 deselected) + `ruff check backend/` clean.

## Phase 1: Schema Foundation — PR1 COMPLETE (6/7; 1.1 deferred to PR3)

- [x] 1.1 Add `pandas>=2.3`, `numpy>=2.3` to root `pyproject.toml` `[project] dependencies` — DEFERRED to PR3 per explicit apply-time scope instruction ("Do NOT add pandas/numpy yet"). Not needed by schema/repositories (stdlib sqlite3 only).
- [x] 1.2 RED `backend/tests/test_storage_schema.py`: fresh init creates `strategies`/`backtests`/`deals`/`baselines` tables + `schema_version` set (PRAGMA user_version) — written before `db.py`/`schema.py` existed, failed collection (`ModuleNotFoundError`); now 3/3 pass.
- [x] 1.3 RED: repeated init at current version is a no-op, existing data unchanged — now 2/2 pass.
- [x] 1.4 RED: downgrade attempt raises explicit error, no mutation — now 2/2 pass.
- [x] 1.5 GREEN `backend/src/rtb/storage/db.py`: `connect(path|":memory:")` — WAL, `foreign_keys=ON`, auto-applies migrations.
- [x] 1.6 GREEN `backend/src/rtb/storage/schema.py`: append-only `MIGRATIONS` tuple (001 initial STRICT schema), `apply_migrations(conn, target_version=None)` via `PRAGMA user_version`.
- [x] 1.7 Verify 1.2-1.4 pass — 7/7 in `test_storage_schema.py` green.

## Phase 2: Repositories — PR1 COMPLETE (6/6)

- [x] 2.1 RED `backend/tests/test_storage_repositories.py`: register strategy -> row created, readable by strategy_id — written before `repositories.py` existed, failed collection; now passes.
- [x] 2.2 RED: duplicate `(strategy_id, version)` rejected with explicit error — `DuplicateStrategyVersionError`, checked in-transaction before insert. (Corrected post-hoc: see Correction C.5-C.7 — originally checked `strategy_id` alone.)
- [x] 2.3 RED: new version = new row sharing the SAME `strategy_id` (stable lineage key) with a NEW `magic_number`, v1 row unchanged, lineage query by `strategy_id` returns all versions — `StrategyRepository.lineage(strategy_id)`. (Corrected post-hoc: see Correction C.1-C.7 — originally had `magic_number` as the shared lineage key.)
- [x] 2.4 RED: second approved-baseline insert for same strategy_id violates partial unique index `ON baselines(strategy_id) WHERE approved=1` — enforced by `sqlite3.IntegrityError` from `idx_baselines_one_active_per_strategy`. (Unaffected by the correction — already keyed on the lineage key `strategy_id`.)
- [x] 2.5 GREEN `backend/src/rtb/storage/repositories.py`: `StrategyRepository`, `BacktestRepository`, `DealRepository`, `BaselineRepository` (skeleton — create/get/get_active only, no `approve()` demote-promote transaction; deferred to PR4/Phase 5).
- [x] 2.6 Verify 2.1-2.4 pass — 14/14 in `test_storage_repositories.py` green (incl. the mandatory round-trip test below).

**PR1 additional mandatory RED (not itemized above)**: round-trip persist strategy+backtest+deals, load back intact preserving per-deal granularity — `TestRoundTripPersistAndLoad` in `test_storage_repositories.py`, written failing-first, now passes.

## Phase 3: Report Ingestion (idempotent) — PR2 COMPLETE (5/5)

- [x] 3.1-3.5 all complete. 4/4 in test_storage_ingest.py green.

## Phase 4: Deal Analytics (deterministic) — PR3 COMPLETE (8/8)

- [x] 4.1-4.8 all complete. 9/9 in test_analytics_pairing.py (5) + test_analytics_deals.py (4) green.

## Phase 5: Baseline & Comparison — PR4 COMPLETE (8/8)

- [x] 5.1-5.8 all complete. 12/12 in test_analytics_baseline.py green.

## Phase 6: Integration & Cleanup — COMPLETE (4/4)

- [x] 6.1 Integration test backend/tests/test_integration_phase3.py: BacktestReport -> ingest_report() -> DealRepository.list_for_backtest() -> compute_deal_analytics() -> BaselineRepository.approve() -> compare_run_to_active_baseline(), full pipeline through PR1-PR4's real public API, in one in-memory SQLite connection. Also proves idempotent re-ingest still holds after a baseline has been approved on top of the same backtest row. 1/1 passes.
- [x] 6.2 ruff check backend/ -> All checks passed, 0 errors (verified after every file addition/edit in this PR4 batch).
- [x] 6.3 pytest backend/tests full suite green -> 238 passed, 2 deselected (mt5live/real_terminal), 0 failed (was 225 pre-PR4; net +13 new tests: 12 in test_analytics_baseline.py + 1 in test_integration_phase3.py, no regressions).
- [x] 6.4 Confirmed 1e-6 float tolerance for net-profit reconciliation, design open question CLOSED: test_integration_phase3.py asserts compute_deal_analytics().net_profit == pytest.approx(stored_backtest.total_net_profit, abs=1e-6) and it holds — the design's proposed tolerance is sufficient for this pipeline's float arithmetic. Documented in docs/ROADMAP.md's new Phase 9 section.

Total: 38 tasks across 6 phases (7+6+5+8+8+4), plus 8 correction tasks (C.1-C.8) applied post-PR1/pre-PR2. ALL 38 TASKS COMPLETE. PHASE 3 (phase-3-persistence-analytics) IS COMPLETE — PR1, PR2, PR3, PR4 all done, stacked-to-main.
