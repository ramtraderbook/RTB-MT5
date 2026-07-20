# Tasks: State-Machine Structural Hardening (airtight robustness chain)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~120-180 (errors+refusals+matrix), PR2 ~250-400 (3x gate reorder+tests), PR3 ~450-550 (migration 008+new test file+RAISE lint), PR4 ~450-600+ (fixture rewrites across 8 files + E2E rewrite) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 -> PR2 -> PR3 -> PR4 |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | (A) `transition()` refusals + shared error | PR 1 | `pytest backend/tests/test_campaign_machine.py -q` | N/A -- pure state machine | Revert guards 2.6/2.7/2.8 in `machine.py` + `RobustnessGateWriteOnceViolationError` + matrix branches |
| 2 | Gate reordering (load-bearing enabler), all 3 gates | PR 2 | `pytest backend/tests/test_walk_forward_gate.py backend/tests/test_sensitivity_gate.py backend/tests/test_montecarlo_gate.py -q` | N/A -- SQLite/fakes only | Revert insert/UPDATE ordering in the 3 gate files + their reorder-specific test assertions |
| 3 | (B)+(D) Migration 008 + (C) RAISE lint | PR 3 | `pytest backend/tests/test_storage_schema_migration_008.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_007.py -q` | N/A -- SQLite only | Revert migration 008 block + new test file; `user_version` returns to 7; RAISE-lint test removable independently |
| 4 | Fixture rewrites + E2E gate-driven rewrite + final recheck | PR 4 | `pytest -q` (full suite) | N/A -- SQLite/fakes only; real-terminal E2E stays behind `@mt5live` | Revert per-file staircase helpers + E2E rewrite; PR3's triggers still stand (would re-break old raw fixtures, expected) |

## Phase 1: (A) transition() refusals + shared error (PR1)
- [x] 1.1 Modify `backend/src/rtb/campaign/errors.py`: add `RobustnessGateWriteOnceViolationError(CampaignError)`, docstring mirrors `OOSWriteOnceViolationError`/`ApprovalFreezeViolationError`, naming all three sanctioned gates
- [x] 1.2 Export `RobustnessGateWriteOnceViolationError` in `errors.py` `__all__` (alphabetical) + module-docstring entry
- [x] 1.3 RED `backend/tests/test_campaign_machine.py`: 3 matrix branches (`target_state` = `WALK_FORWARD_PASSED` from `OUT_OF_SAMPLE_PASSED`, `SENSITIVITY_PASSED` from `WALK_FORWARD_PASSED`, `MONTE_CARLO_PASSED` from `SENSITIVITY_PASSED`), mirroring the existing `OUT_OF_SAMPLE_PASSED`/`APPROVED_FOR_DEMO` special cases -- spec "Robustness PASSED targets refused via bare transition()"
- [x] 1.4 GREEN Modify `backend/src/rtb/campaign/machine.py`: guards 2.6/2.7/2.8 directly after the guard-2.5 `APPROVED_FOR_DEMO` refusal (lines ~103-108), before `enforce_campaign_limits()`/table lookup -- each raises `RobustnessGateWriteOnceViolationError` naming its sole sanctioned gate -- satisfies 1.3
- [x] 1.5 Run `pytest backend/tests/test_campaign_machine.py -q` -- all green

## Phase 2: RED -- Gate Reordering (PR2)
- [x] 2.1 RED `backend/tests/test_walk_forward_gate.py`: mid-write rollback under new order (insert succeeds, UPDATE/`transition_log` fails) -> full rollback, candidate stays `OUT_OF_SAMPLE_PASSED`, no orphaned row, retry yields exactly one row -- spec "Mid-write failure rolls back completely and retry succeeds"
- [x] 2.2 RED same file: pass path reaches `WALK_FORWARD_PASSED` with exactly one evidence row inserted before the UPDATE; fail path reaches `CANDIDATE_REJECTED` with its `passed=0` row + campaign `CAMPAIGN_REJECTED`
- [x] 2.3 RED `backend/tests/test_sensitivity_gate.py`: same 2 assertions (prior state `WALK_FORWARD_PASSED`, target `SENSITIVITY_PASSED`)
- [x] 2.4 RED `backend/tests/test_montecarlo_gate.py`: same 2 assertions (prior state `SENSITIVITY_PASSED`, target `MONTE_CARLO_PASSED`)

## Phase 3: GREEN -- Gate Reordering (PR2)
- [x] 3.1 Modify `backend/src/rtb/campaign/walk_forward_gate.py`: inside the single `with transaction(conn):`, move `WalkForwardResultRepository.insert()` to directly after the table-legality check, before the candidate UPDATE; docstring step order updated -- satisfies 2.1-2.2
- [x] 3.2 Modify `backend/src/rtb/campaign/sensitivity_gate.py`: same reorder -- satisfies 2.3
- [x] 3.3 Modify `backend/src/rtb/campaign/montecarlo_gate.py`: same reorder -- satisfies 2.4
- [x] 3.4 Run `pytest backend/tests/test_walk_forward_gate.py backend/tests/test_sensitivity_gate.py backend/tests/test_montecarlo_gate.py backend/tests/test_campaign_integration.py -q` -- confirm atomicity/rollback/retry/ownership/evidence/aggregate guards and the migration-002 OOS trigger still fire; all green

## Phase 4: (B)+(D) Migration 008 (PR3)
- [x] 4.1 Modify `backend/src/rtb/storage/schema.py`: append `_MIGRATION_008_ROBUSTNESS_CHAIN_LOCK` to `MIGRATIONS` as `(8, ...)`, `user_version` 7->8, header comment restating single-string-literal RAISE rule; migrations 001-007 byte-identical (007 golden hash re-asserted)
- [x] 4.2 Same migration: 3 BEFORE INSERT insert-origin triggers (`walk_forward_results`/`sensitivity_results`/`monte_carlo_results` each requiring the candidate's exact PRIOR state, `candidate_id` only, per design Decision 2 SQL) -- all RAISE messages single string literals, no `||`
- [x] 4.3 Same migration: 3 BEFORE UPDATE evidence-required triggers on `candidates` (`WALK_FORWARD_PASSED`/`SENSITIVITY_PASSED`/`MONTE_CARLO_PASSED` each requiring a `passed=1` row in its evidence table, per design Decision 3 SQL); `CANDIDATE_REJECTED` deliberately unguarded
- [x] 4.4 Create `backend/tests/test_storage_schema_migration_008.py` mirroring 007's shape: golden pins for 001-007 (unchanged) + 008; additivity (upgrade from v7, prior tables/rows unchanged)
- [x] 4.5 RED/GREEN same file: per-trigger legit path (staircase to PRIOR state -> insert succeeds; passed=1 row first -> UPDATE succeeds, same-txn and cross-txn); forge vectors refused with exact message -- insert at wrong candidate state (`IDEA`/`OPTIMIZED`/own TARGET post-hoc/nonexistent `candidate_id`), raw UPDATE with no row/`passed=0` row/different-candidate row; negative control -- `CANDIDATE_REJECTED` succeeds with zero evidence
- [x] 4.6 Widen `backend/tests/test_storage_schema_migration_007.py`'s `latest_version() == 7` -> `>= 7` if needed (004/005/006 precedent); pin exact-tuple/fresh-connect assertions via `target_version=7`
- [x] 4.7 (C) RED/GREEN `backend/tests/test_storage_schema.py`: quote-aware paren-depth scanner over `inspect.getsource(schema)` asserting no `||` inside any `RAISE(...)` span, plus an occurrence-count floor (~40) so a broken scanner can't green-wash; add 008 golden hash
- [x] 4.8 Run `pytest backend/tests/test_storage_schema_migration_008.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_007.py -q` -- all green

## Phase 5: Fixture Rewrites -- "correctly-staged raw staircase" (PR4)
- [x] 5.1 `backend/tests/test_campaign_machine.py`: generalize `_make_candidate(state=...)`'s `APPROVED_FOR_DEMO` branch into a rung-loop staircase (insert evidence before each state UPDATE) up to the requested state
- [x] 5.2 `backend/tests/test_storage_schema_migration_004.py`: staircase to `SENSITIVITY_PASSED` (seed oos+WF+sensitivity before each rung)
- [x] 5.3 `backend/tests/test_storage_schema_migration_005.py`: staircase to `OUT_OF_SAMPLE_PASSED` (seed oos)
- [x] 5.4 `backend/tests/test_storage_schema_migration_006.py`: staircase to `WALK_FORWARD_PASSED` (seed oos+WF)
- [x] 5.5 `backend/tests/test_storage_schema_migration_007.py`: `_make_candidate_at_monte_carlo_passed` + `_seed_all_evidence` absorbed into the staircase
- [x] 5.6 `backend/tests/test_storage_campaigns.py`: staircase the `MONTE_CARLO_PASSED` raw jump (~line 988); `OUT_OF_SAMPLE_PASSED` forcings already correct, untouched
- [x] 5.7 `backend/tests/test_montecarlo_gate.py`: staircase the force-to-`SENSITIVITY_PASSED` helper; update raw-forge test (~line 515) expected error/message to the new migration-008 trigger
- [x] 5.8 `backend/tests/test_sensitivity_gate.py`: staircase the force-to-`WALK_FORWARD_PASSED` helper; update raw-forge expected error/message
- [x] 5.9 `backend/tests/test_approval_gate.py`: fold `_seed_walk_forward/_sensitivity/_monte_carlo` into `_make_candidate_at_monte_carlo_passed` at correct rungs; pin the missing-evidence classes (states unconstructible at v8) to `apply_migrations(conn, target_version=7)`, keeping old helpers verbatim inside those pinned classes
- [x] 5.10 `backend/tests/test_campaign_integration.py`: E2E rewrite -- drive the 3 robustness hops via the real `evaluate_walk_forward_gate`/`evaluate_sensitivity_gate`/`evaluate_monte_carlo_gate` with real builders (`build_walk_forward_result`, `build_sensitivity_result`, `run_monte_carlo` with explicit seed); OOS hop stays `record_oos_result()`, last hop stays `freeze_approved_package()`
- [x] 5.11 Confirm `test_walk_forward_gate.py` needs no change (its helper already seeds oos before forcing `OUT_OF_SAMPLE_PASSED`)

## Phase 6: Final Verify (PR4)
- [x] 6.1 Re-run structural source-scan test -- no forbidden trade/order-mutation symbols (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`) anywhere under `backend/src/rtb/`
- [x] 6.2 Confirm `RobustnessGateWriteOnceViolationError` is exported from `backend/src/rtb/campaign/__init__.py`
- [x] 6.3 Run full backend suite (`pytest -q`) -- all green, no regressions; golden hashes 001-008 unchanged/pinned
- [x] 6.4 Update `docs/ROADMAP.md`: mark this hardening change COMPLETE
