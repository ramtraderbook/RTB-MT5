# Tasks: Phase 5 (slice 3, FINAL) — Parameter-Sensitivity Robustness Gate

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~500-600 (pure engine+tests), PR2 ~200-300 (runner+tests), PR3 ~200-250 (storage+tests), PR4 ~400-500 (gate+wiring+tests) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 → PR2 → PR3 → PR4 (any PR may need further stacking if it exceeds 400) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | `rtb.sensitivity` pure package: config, grid generator, models, errors | PR 1 | `pytest backend/tests/test_sensitivity_config.py backend/tests/test_sensitivity_grid.py backend/tests/test_sensitivity_models.py -q` | N/A — pure functions over params, no MT5/DB | Revert `backend/src/rtb/sensitivity/{config,grid,models,errors}.py` — nothing else depends on it yet |
| 2 | Per-point runner (`run_sensitivity()`) looping existing `run_backtest()` | PR 2 | `pytest backend/tests/test_sensitivity_runner.py -q` | N/A — fake `run_backtest`/`parse_report` injection | Revert `sensitivity/runner.py` + its `__init__.py` export |
| 3 | Additive storage: migration 006 + `SensitivityResultRepository` | PR 3 | `pytest backend/tests/test_storage_schema_migration_006.py -q` | N/A — SQLite only, no MT5 | Revert migration 006 block + repository class; `user_version` returns to 5 |
| 4 | Gate (`sensitivity_gate.py`) + public API wiring + structural recheck | PR 4 | `pytest backend/tests/test_sensitivity_gate.py -q` | N/A — SQLite/fakes only | Revert `sensitivity_gate.py` + `__init__.py` exports; `SENSITIVITY_PASSED` edge returns to un-evaluated occupiable state |

## Phase 1: Foundation Types (PR1)
- [x] 1.1 Create `backend/src/rtb/sensitivity/errors.py`: `SensitivityError`, `GridSpecError`, `GridPointExecutionError`, `InsufficientPointTradesError`
- [x] 1.2 Create `backend/src/rtb/sensitivity/config.py`: frozen/slots `ParameterPerturbation` (`name`, `step`, `n_steps=2`, `min_value=None`, `max_value=None`), `MAX_GRID_POINTS=50`, `DEFAULT_MIN_ROBUST_POINT_FRACTION=0.7`, `DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION=0.5` as SINGLE-source module constants, frozen/slots `SensitivityConfig` (`perturbations: tuple[ParameterPerturbation,...]` non-empty unique names, `max_grid_points` default `MAX_GRID_POINTS` bounded `[2,50]`, `min_trades_per_point=10`, `min_robust_point_fraction=DEFAULT_MIN_ROBUST_POINT_FRACTION`, `max_neighbor_profit_degradation=DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION`; no seed field)
- [x] 1.3 Create `backend/src/rtb/sensitivity/models.py` skeleton: frozen/slots `GridPoint`, `GridPointResult`, `SensitivityResult` per design contract, `to_dict()` fixed-key-order + `to_json()` compact stubs

## Phase 2: RED Tests — Config, Grid Generator, Models (PR1)
- [x] 2.1 RED `test_sensitivity_config.py`: one rejection test per `__post_init__` branch (empty/duplicate-name `perturbations`, `max_grid_points` outside `[2,50]`, `min_trades_per_point<1`, `min_robust_point_fraction`/`max_neighbor_profit_degradation` outside `(0,1]`, `ParameterPerturbation.step<=0`/non-finite, `n_steps<1`)
- [x] 2.2 RED `test_sensitivity_grid.py`: baseline-included-exactly-once at index 0, equal to unperturbed `base_params` (spec: baseline point included and unperturbed)
- [x] 2.3 RED: exactly-one-param-differs-per-non-baseline-point property test, offsets `-n..-1,+1..+n` ascending in declared order (spec: OAT, not cross-product)
- [x] 2.4 RED: count formula `total == 1 + Σ 2·n_steps_i`, never `S^P` (spec: grid size is linear)
- [x] 2.5 RED: declared param absent from `base_params` → `GridSpecError`, zero points generated (spec: declared parameter absent fails closed)
- [x] 2.6 RED: bool-or-non-numeric base value → `GridSpecError`; int base with float step → `GridSpecError`; generated value outside declared `min_value`/`max_value` → `GridSpecError`, no clamping
- [x] 2.7 RED: cap check runs BEFORE any point is generated — spec whose formula total exceeds `max_grid_points` → `GridSpecError`, zero backtests dispatchable (spec: hard cap fails closed pre-execution)
- [x] 2.8 RED: determinism — same `(base_params, config)` called twice → identical grid tuples (byte-identical replay)
- [x] 2.9 RED `test_sensitivity_models.py`: `SensitivityResult.to_dict()` fixed key order + `to_json()` compact separators, byte-identical across two equal constructions; `build_sensitivity_result()` rejects `grid_points`/`point_results` length mismatch

## Phase 3: GREEN — Engine Pure Package (PR1)
- [x] 3.1 Implement `generate_perturbation_grid()` in `grid.py` per pinned arithmetic (single multiply `base[name] + offset*step`, no accumulation) — satisfies 2.2-2.8
- [x] 3.2 Implement `SensitivityConfig.__post_init__`/`ParameterPerturbation.__post_init__` fail-closed validation in `config.py` — satisfies 2.1
- [x] 3.3 Implement `GridPoint`/`GridPointResult`/`SensitivityResult` `to_dict()`/`to_json()` + `build_sensitivity_result()` aggregation (`baseline_net_profit`, `robust_point_fraction` computed with `max_neighbor_profit_degradation` threshold, `neighbor_degradation_threshold` recorded, `worst_point_net_profit`) in `models.py` — satisfies 2.9
- [x] 3.4 Create `backend/src/rtb/sensitivity/__init__.py`: export config/grid/models/errors symbols (runner export added in PR2)
- [x] 3.5 Note (test-pinned, not blocking): float perturbed values serialize via `str(value)` into the `.set` (e.g. `0.30000000000000004`) — deterministic but not quantized; pin this exact behavior in a grid/runner test per design's flagged risk, do not silently round

## Phase 4: Verify (PR1)
- [x] 4.1 Run `pytest backend/tests/test_sensitivity_config.py backend/tests/test_sensitivity_grid.py backend/tests/test_sensitivity_models.py -q` — all Phase 2 RED tests green
- [x] 4.2 Refactor for clarity only — no behavior/byte-output change; re-run 4.1

## Phase 5: Foundation — Per-Point Runner (PR2)
- [x] 5.1 Create `backend/src/rtb/sensitivity/runner.py` skeleton: `run_sensitivity(approved, ex5, grid, config, from_date, to_date, run_backtest_fn=run_backtest, parse_report_fn=parse_report)` — each point's `params` passed as `inputs=` to `run_backtest()`, job directory `<cwd>/point_<index>` per point (no shared-cwd overwrite)
- [x] 5.2 Add fake tester doubles (`_FakeTester`/`_FailingRunBacktest`) directly inside `backend/tests/test_sensitivity_runner.py`, mirroring the walk-forward runner test fixture pattern (flat test-file convention, no separate conftest)

## Phase 6: RED Tests — Runner Abort Semantics (PR2)
- [x] 6.1 RED `test_sensitivity_runner.py`: N grid points → N `run_backtest()` calls in grid order, one `GridPointResult` per point (spec: per-point backtest is a single deterministic run)
- [x] 6.2 RED: point trades `< min_trades_per_point` (default 10) → `InsufficientPointTradesError`, no partial `SensitivityResult`, zero mutation (spec: degenerate grid point raises without mutation)
- [x] 6.3 RED: mid-loop `run_backtest()` failure → `GridPointExecutionError`, no partial grid silently aggregated, retry-safe; also covers a `parse_report()` failure (`ReportParseError`) wrapped the same way (spec: per-point backtest failure raises without mutation)
- [x] 6.4 RED: byte-identical replay — same fake fixtures run twice → equal `SensitivityResult.to_json()`

## Phase 7: GREEN — Runner Implementation (PR2)
- [x] 7.1 Implement `run_sensitivity()` loop: `run_backtest(inputs=point.params)` → `parse_report()` → `GridPointResult`, enforce `min_trades_per_point` per point, wrap failures as `GridPointExecutionError`/`InsufficientPointTradesError` without partial mutation — satisfies 6.1-6.4
- [x] 7.2 Export `run_sensitivity` from `sensitivity/__init__.py`

## Phase 8: Verify (PR2)
- [x] 8.1 Run `pytest backend/tests/test_sensitivity_runner.py -q` (and full `test_sensitivity_*` set) — all green
- [x] 8.2 Confirm runner imports only existing `rtb.tester.backtest.run_backtest`/`rtb.tester.report.parse_report` — no new MT5 symbols (structural guard `test_tester_structural_guard.py` still green)

## Phase 9: Foundation — Storage (PR3)
- [x] 9.1 Modify `backend/src/rtb/storage/schema.py`: additive migration 006 — `sensitivity_results` STRICT table (`UNIQUE(candidate_id) REFERENCES candidates(id)`, `base_params_json`, `grid_points_json`, `grid_metrics_json`, `robust_point_fraction`, `baseline_net_profit`, `passed CHECK(0,1)`, `recorded_at_utc`), `user_version` 5→6, no edits to migrations 001-005 (SQL text byte-identical, golden-hash verified), no new `RAISE` triggers (migration-002's `candidates_oos_passed_requires_passed_result` already covers `SENSITIVITY_PASSED`)
- [x] 9.2 Modify `backend/src/rtb/storage/campaigns.py`: add `SensitivityResultRepository` (insert/get, nesting-aware — joins an already-open transaction), no changes to existing repos

## Phase 10: RED Tests — Storage (PR3)
- [x] 10.1 RED `test_storage_schema_migration_006.py`: `user_version` bumps 5→6, `sensitivity_results` exists, migrations 001-005 byte-identical/golden-hash-pinned, all prior tables/rows unchanged (spec: migration is additive)
- [x] 10.2 RED: second insert for same `candidate_id` → rejected by `UNIQUE(candidate_id)` (spec: second insert rejected)
- [x] 10.3 RED: `SensitivityResultRepository.insert()` then `.get()` round-trips all columns
- [x] 10.4 RED: widen `test_storage_schema_migration_005.py`'s hardcoded `==5`/latest-version assertions to `>=`/explicit `target_version=5` (same forward-compatible pattern used for migration 004 when migration 005 landed) — migration 005's own SQL text/behavior untouched

## Phase 11: Verify — Storage (PR3)
- [x] 11.1 Run `pytest backend/tests/test_storage_campaigns.py backend/tests/test_storage_schema_migration_004.py backend/tests/test_storage_schema_migration_005.py backend/tests/test_storage_schema_migration_006.py backend/tests/test_walk_forward_gate.py -q` — all green, golden migration hashes unchanged for 001-005

## Phase 12: RED Tests — Gate Criterion + Structure (PR4)
- [x] 12.1 RED `test_sensitivity_gate.py`: `default_sensitivity_criterion()` truth table — `baseline_net_profit>0` (fixed) AND `robust_point_fraction>=0.7`, INDEPENDENT hand-derived oracle cases (not golden-only) incl. baseline≤0, exactly-at-0.7-threshold, neighbor-exactly-at-50%-degradation edges (spec: plateau passes / isolated-peak fails)
- [x] 12.2 RED: `sensitivity_criterion(min_robust_fraction)` and `sensitivity_criterion_from_config(config)` factories apply only their own configured thresholds, both validate `(0,1]` fail-closed (spec: criterion deterministic and campaign-configurable)
- [x] 12.3 RED: `candidate.campaign_id != campaign.id` → `CandidateOwnershipError`, no row written (spec: ownership mismatch rejected before any write)
- [x] 12.4 RED: `conn` already `in_transaction` → raises immediately before any statement (spec: called inside open transaction fails loudly)
- [x] 12.5 RED `SensitivityEvidenceError` guard (pure, pre-transaction, laundering-wraps any `rtb.sensitivity` error incl. `json.JSONDecodeError`/`GridSpecError`): `result.base_params != candidate.params_json` → rejected, no mutation (spec: result whose base_params differ is rejected)
- [x] 12.6 RED: baseline point absent from `result.grid_points` → rejected, no mutation (spec: result missing the baseline point is rejected)
- [x] 12.7 RED: evaluation window end at/beyond `campaign.oos_start_utc`, or start before `train_start_utc` → rejected, no mutation (spec: window crossing locked OOS range is rejected)
- [x] 12.8 RED: `grid_points`/`point_results` length mismatch → rejected, no mutation (spec: structural consistency)
- [x] 12.9 RED: candidate in `WALK_FORWARD_PASSED`, passing grid results, no override → `SENSITIVITY_PASSED` + `sensitivity_results` row (spec: gate passes under default criterion)
- [x] 12.10 RED: failing grid results → `CANDIDATE_REJECTED` + `CAMPAIGN_REJECTED`, `sensitivity_results.passed=0` recorded (spec: gate fails and rejects campaign)
- [x] 12.11 RED: mid-write failure after candidate UPDATE + `transition_log` append → full rollback, candidate stays `WALK_FORWARD_PASSED`, retry succeeds with exactly one evidence row (spec: mid-write failure rolls back completely, atomicity); also covers a mid-write failure inside the `sensitivity_results` insert on the PASS path
- [x] 12.12 RED: OOS-lock/state-binding preserved — no new states/edges, gate never writes/re-writes `oos_results`; reads the existing same-campaign `passed=1` `oos_results` row (spec: OOS write-once lock preserved)

## Phase 13: GREEN — Gate Implementation (PR4)
- [x] 13.1 Create `backend/src/rtb/campaign/sensitivity_gate.py`: `default_sensitivity_criterion()` + `sensitivity_criterion()`/`sensitivity_criterion_from_config()` factories (pure, outside any transaction) — satisfies 12.1-12.2
- [x] 13.2 Add `SensitivityEvidenceError` to `backend/src/rtb/campaign/errors.py` (mirrors `FoldConfinementError`'s pattern), implement `_validate_sensitivity_evidence()` pure pre-transaction guard — satisfies 12.5-12.8
- [x] 13.3 Implement `evaluate_sensitivity_gate(conn, *, campaign, candidate, result, usage, now_utc, criterion=default_sensitivity_criterion, reason="")`: ownership guard → evidence guard → `in_transaction` fail-loud guard → standalone `enforce_campaign_limits()` before atomic block — satisfies 12.3-12.4
- [x] 13.4 Implement ONE `with transaction(conn):` block — fresh `ACTIVE`+`WALK_FORWARD_PASSED` guards, `CANDIDATE_TRANSITIONS` edge lookup, candidate UPDATE (migration-002 OOS trigger fires; lock untouched), `transition_log` append, `sensitivity_results` insert, fail path `CANDIDATE_REJECTED`+`CAMPAIGN_REJECTED`+audit row — satisfies 12.9-12.12

## Phase 14: Public API Wiring + Structural Recheck (PR4)
- [x] 14.1 Export `evaluate_sensitivity_gate`, `default_sensitivity_criterion`, `sensitivity_criterion`, `sensitivity_criterion_from_config`, `SensitivityCriterion` from `backend/src/rtb/campaign/__init__.py`
- [x] 14.2 Finalize `backend/src/rtb/sensitivity/__init__.py` public surface (config, grid, models, errors, runner all exported) — reconfirm unchanged from PR1/PR2
- [x] 14.3 Re-run structural source-scan tests — no forbidden trade/order-mutation symbols under `rtb/sensitivity` or `sensitivity_gate.py`: `test_permissions.py::TestNoTradeCapabilityExists`/`TestScanVacuousPassGuard` and `test_tester_structural_guard.py` both green (spec: structural source-scan stays green)

## Phase 15: Verify + Cleanup (PR4)
- [x] 15.1 Run `pytest backend/tests/test_sensitivity_gate.py backend/tests/test_sensitivity_config.py backend/tests/test_sensitivity_grid.py backend/tests/test_sensitivity_models.py backend/tests/test_sensitivity_runner.py backend/tests/test_storage_schema_migration_006.py -q` — all green
- [x] 15.2 Run full backend suite (`pytest --ignore=backend/tests/test_mcp_server.py -q`) — confirm no Phase 1-4/MC/WF regressions; real-terminal E2E stays behind `@mt5live`/`@real_terminal` (not exercised)
- [x] 15.3 Update `docs/ROADMAP.md`: mark Phase 5 COMPLETE (proposal success criterion)

### Deviation note (documented, not a blocker)

`SensitivityResult` (unlike `WalkForwardResult`) carries no
`from_date`/`to_date` field -- sensitivity dispatches every grid point
over ONE shared in-sample window (design: "All points run over the SAME
in-sample window"), and migration 006's column list (task 9.1) has no
window columns. `evaluate_sensitivity_gate()` therefore accepts
`evaluation_from_utc`/`evaluation_to_utc` as explicit keyword parameters
(the window the caller ran `run_sensitivity()` over) instead of reading
them off `result` the way `walk_forward_gate` reads
`result.fold_windows`. `_validate_sensitivity_evidence()` validates this
window against `campaign`'s own `[train_start_utc, oos_start_utc)`
bounds using the reused `rtb.walkforward.folds.parse_utc_date()` utility
(read-only import, no modification to `rtb.walkforward`).
