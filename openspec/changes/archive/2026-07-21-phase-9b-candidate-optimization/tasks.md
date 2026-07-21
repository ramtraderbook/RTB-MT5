# Tasks: Phase 9b — Candidate Optimization (System A)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~950-1150 total (PR1 ~350-420, PR2 ~600-730) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 → PR 2 |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | `rtb.optimization` engine (config/grid/objective/runner/models) + unit + structural-scan tests | PR 1 | `pytest backend/tests/test_optimization_config.py backend/tests/test_optimization_grid.py backend/tests/test_optimization_objective.py backend/tests/test_optimization_runner.py backend/tests/test_permissions.py -q` | N/A — pure/fake-backed unit tests, no live MT5 needed | delete `backend/src/rtb/optimization/` + its 5 test files; nothing else references it yet |
| 2 | Migration 010 + `optimization_gate` + `machine.py` guard 2.9 + driver wiring/effective-params fix | PR 2 | `pytest backend/tests/test_storage_schema_migration_010.py backend/tests/test_optimization_gate.py backend/tests/test_campaign_integration.py backend/tests/test_orchestrator_driver.py -q` | `pytest -m mt5live backend/tests/test_orchestrator_driver.py -k optimization` (gated, excluded by default) | revert PR2 commit set (schema.py append, optimization_gate.py, machine.py guard, driver.py/models.py edits) restores the pre-9b bare-stamp edge; PR1 stays intact and unused |

## Phase 1: PR1 — `rtb.optimization` Engine Foundation

- [x] 1.1 Create `backend/src/rtb/optimization/__init__.py` (empty/export surface, mirror `rtb/sensitivity/__init__.py`)
- [x] 1.2 Create `backend/src/rtb/optimization/errors.py`: `OptimizationError(Exception)` base, `OptimizationGridError`, `OptimizationPointExecutionError`, `NoSelectablePointError` — names distinct from `rtb.sensitivity`'s
- [x] 1.3 RED: `backend/tests/test_optimization_config.py` — `OptimizationAxis.__post_init__` rejects blank/duplicate names, non-numeric step, `n_steps < 1`; `OptimizationConfig.__post_init__` rejects empty axes, duplicate axis names, `max_grid_points` outside `[2, MAX_GRID_POINTS]`, `min_trades_per_point < 1`; asserts no seed field
- [x] 1.4 GREEN: `backend/src/rtb/optimization/config.py` — frozen/slots `OptimizationAxis(name, step, n_steps=2, min_value=None, max_value=None)` mirroring `sensitivity/config.py:69-86`; `MAX_GRID_POINTS = 100`; `OptimizationConfig(axes, max_grid_points=MAX_GRID_POINTS, min_trades_per_point=10)` fail-closed `__post_init__`
- [x] 1.5 RED: `backend/tests/test_optimization_grid.py::test_two_axes_cross_product` — two axes with `n_a`/`n_b` steps produce exactly `n_a x n_b` points (spec: "Two axes produce the cross product")
- [x] 1.6 RED: same file — ceiling check runs BEFORE generation: cross-product size `> config.max_grid_points` raises `OptimizationGridError` with zero points generated and zero backtests dispatchable; at-or-below ceiling proceeds
- [x] 1.7 RED: same file — per-axis pre-flight refusals mirroring `sensitivity/grid.py:59-102` (missing axis name, non-numeric/bool base value, int-base with float-step, extreme-offset bounds) all raise `OptimizationGridError`, no clamping
- [x] 1.8 RED: same file — offsets are ascending `-n..+n` (0 included) per axis, axes iterated in declared order, `index` equals cross-product enumeration order (determinism)
- [x] 1.9 GREEN: `backend/src/rtb/optimization/models.py` — `OptimizationGridPoint(index, offsets: Mapping[str, int], params: Mapping[str, object])` with `to_dict()` fixed key order
- [x] 1.10 GREEN: `backend/src/rtb/optimization/grid.py::generate_optimization_grid(base_params, config)` — ceiling formula check first (pure fn of config), then per-axis pre-flight, then `itertools.product` over ascending per-axis offsets, returns `tuple[OptimizationGridPoint, ...]`
- [x] 1.11 RED: `backend/tests/test_optimization_objective.py` — a point with `max_drawdown == 0` is marked non-selectable (`None`), never divides, never wins selection (spec: "Degenerate point excluded from selection")
- [x] 1.12 RED: same file — `net_profit <= 0`, `total_trades < min_trades_per_point`, and any non-finite metric (`math.isfinite`) each independently produce `None`
- [x] 1.13 RED: same file — among selectable points with distinct scores, the highest-scoring one wins (spec: "Best selectable point wins")
- [x] 1.14 GREEN: `backend/src/rtb/optimization/objective.py` — `Objective = Callable[[OptimizationPointResult], float | None]`; `mar_objective(min_trades_per_point) -> Objective` implementing `net_profit / max_drawdown` with all four fail-closed guards; `objective_from_config(config)`; `DEFAULT_OBJECTIVE_NAME = "net_profit_over_max_drawdown"`
- [x] 1.15 RED: `backend/tests/test_optimization_runner.py` — `run_optimization(...)` called without `from_date`/`to_date` fails with a missing-keyword-argument error before any grid point runs (spec: "Missing window kwargs is a construction error")
- [x] 1.16 RED: same file — a per-point `run_backtest_fn` failure raises `OptimizationPointExecutionError`, aborts the whole run, no partial aggregation, zero candidate mutation (fake DI, mirror `sensitivity/runner.py` pattern)
- [x] 1.17 RED: same file — zero-selectable-points grid raises `NoSelectablePointError`, no best point returned
- [x] 1.18 RED: same file — best-point selection picks max score; when two points tie, the LOWEST index wins (deterministic tie-break)
- [x] 1.19 RED: same file — two identical runs (same base params/axes/objective) produce byte-identical grid order and identical best point (determinism, no clock/random reads)
- [x] 1.20 RED: same file — per-point isolation uses `cwd = <cwd>/point_<index>` (mirror sensitivity per-point cwd)
- [x] 1.21 GREEN: `backend/src/rtb/optimization/runner.py::run_optimization(approved, ex5_path, grid, config, *, symbol, period, from_date, to_date, objective=None, objective_name=DEFAULT_OBJECTIVE_NAME, run_backtest_fn=run_backtest, parse_report_fn=parse_report, **backtest_kwargs) -> OptimizationResult`; empty-grid/oversize dispatch-time re-checks; per-point `OptimizationPointExecutionError` on failure; delegates aggregation to `build_optimization_result(...)`
- [x] 1.22 GREEN: `backend/src/rtb/optimization/models.py::build_optimization_result(base_params, grid_points, point_results, *, objective, objective_name) -> OptimizationResult` — pure aggregation: scores every point, best = max score with lowest-index tie-break, raises `NoSelectablePointError` if none selectable; `OptimizationResult(n_points, base_params, grid_points, point_results, scores, best_index, best_params, best_score, objective_name)`
- [x] 1.23 RED: `backend/tests/test_permissions.py::TestOptimizationModuleCoveredByStructuralScan` — mirrors `TestOrchestratorModuleCoveredByStructuralScan` (`rglob("*.py")` over `rtb/optimization/`): zero forbidden trade/order-mutation symbols, no `subprocess` import, only reaches backtests through the injected `run_backtest_fn` guarded entry point
- [x] 1.24 GREEN/verify: confirm 1.23 passes against the completed `rtb/optimization/` package with no source changes needed (structural scan is a consequence of 1.2-1.22, not new production code)
- [x] 1.25 Closing checklist PR1: `./.venv/Scripts/python.exe -m pytest backend/tests/test_optimization_config.py backend/tests/test_optimization_grid.py backend/tests/test_optimization_objective.py backend/tests/test_optimization_runner.py backend/tests/test_permissions.py -q` green; `ruff check backend/src/rtb/optimization backend/tests/test_optimization_*.py` clean; changed-line count recorded; no `mt5live` markers introduced in PR1

## Phase 2: PR2 — Migration 010, Gate, State-Machine Guard, Driver Wiring

- [x] 2.1 RED: `backend/tests/test_storage_schema_migration_010.py` — golden-hash test pinning migrations 001-009 byte-identical (mirror `test_storage_schema_migration_009.py` pattern) BEFORE migration 010 is added
- [x] 2.2 RED: same file — after migration 010, `user_version` becomes 10, `optimization_results` table exists (STRICT, columns per design), and the 001-009 golden hash is unchanged (spec: "Migration applied on top of migration 009", "Golden hash of 001-009 is unaffected")
- [x] 2.3 RED: same file — `optimization_results_no_update` / `_no_delete` triggers refuse UPDATE/DELETE on the table (mirror `sensitivity_results_no_update`)
- [x] 2.4 RED: same file — `optimization_results_insert_requires_backtested_or_optimized_candidate` refuses INSERT when the referenced candidate is not in `BACKTESTED`/`OPTIMIZED`
- [x] 2.5 RED: same file — `optimization_results_one_per_pass` REPLACE-guard: `INSERT OR REPLACE` targeting an existing `(candidate_id, pass_number)` fires the guard on REPLACE's insert half (008 lesson), while a genuinely new `pass_number` for the same candidate succeeds (spec: "Multiple passes recorded for one candidate")
- [x] 2.6 RED: same file — `candidates_optimized_requires_passed_result` refuses a raw `UPDATE candidates SET state = 'OPTIMIZED'` when no `passed=1` `optimization_results` row exists; candidate stays `BACKTESTED` (spec: "Raw UPDATE to OPTIMIZED without evidence is refused")
- [x] 2.7 RED: same file — RAISE-lint scan over migration 010's new trigger messages finds zero `||` concatenations (single string literal only)
- [x] 2.8 GREEN: `backend/src/rtb/storage/schema.py` — append `_MIGRATION_010_OPTIMIZATION_RESULTS` (table DDL + 4 triggers per design.md) without touching 001-009 DDL
- [x] 2.9 GREEN: `backend/src/rtb/storage/campaigns.py` — `OptimizationResultRecord` + `OptimizationResultRepository` (insert, `latest_passed(candidate_id)` returning max-`pass_number` `passed=1` row)
- [x] 2.10 RED: `backend/tests/test_campaign_state_machine.py` (or existing machine test file) — bare `machine.transition(..., target_state=OPTIMIZED)` from `BACKTESTED` OR from `OPTIMIZED` (self-loop attempt) raises `RobustnessGateWriteOnceViolationError` before any table lookup, no state/`transition_log` mutation (spec: "OPTIMIZED refused via bare transition(), including the self-loop")
- [x] 2.11 GREEN: `backend/src/rtb/campaign/machine.py` — guard 2.9 inserted after guard 2.8 (`machine.py:135-140`): refuse `target is CandidateState.OPTIMIZED` unconditionally
- [x] 2.12 RED: `backend/tests/test_optimization_gate.py` — ownership mismatch (`candidate.campaign_id != campaign.id`) raises typed ownership error before any write
- [x] 2.13 RED: same file — window crossing OOS boundary (`evaluation_to_utc >= campaign.oos_start_utc`) rejected with a typed error, zero mutation (OOS-leakage confinement test)
- [x] 2.14 RED: same file — evidence guard: regenerating `generate_optimization_grid(candidate_params, config)` and finding it does NOT equal `result.grid_points` raises `OptimizationEvidenceError`
- [x] 2.15 RED: same file — aggregate-recompute guard: caller-supplied "best point" differs from what `build_optimization_result(...)` recomputes with the trusted objective → typed error, no transition, no row written (spec: "Inflated self-reported best is rejected")
- [x] 2.16 RED: same file — evidence is inserted BEFORE the candidate UPDATE inside exactly one `with transaction(conn):` block; a forced mid-write failure (UPDATE or log-append fails) rolls back the insert too — no orphan `optimization_results` row, candidate unchanged, retry safe
- [x] 2.17 RED: same file — pass-limit guard: `usage.optimization_passes >= max_optimization_passes` raises a typed limit error, no evidence row, candidate unchanged; a passing write increments `optimization_passes` by exactly 1 in the same transaction
- [x] 2.18 RED: same file — fresh-snapshot concurrent-pass guard: stale `candidate.optimization_passes` (changed since read) is rejected inside the transaction, not just pre-checked
- [x] 2.19 RED: same file — second pass on an already-`OPTIMIZED` candidate succeeds via the gate and inserts `pass_number = 2` (self-loop, not via bare `transition()`)
- [x] 2.20 GREEN: `backend/src/rtb/campaign/errors.py` — add `OptimizationEvidenceError`
- [x] 2.21 GREEN: `backend/src/rtb/campaign/optimization_gate.py::evaluate_optimization_gate(...)` — full sequence per design.md (ownership → evidence regen-equality → aggregate recompute → `in_transaction` guard → `enforce_campaign_limits` with `usage.optimization_passes = candidate.optimization_passes + 1` → one `transaction(conn)` block: fresh-state checks, `CANDIDATE_TRANSITIONS` lookup, repository insert BEFORE UPDATE, transition-log append)
- [x] 2.22 GREEN: `backend/src/rtb/campaign/__init__.py` — export `evaluate_optimization_gate` alongside the other gates
- [x] 2.23 RED: `backend/tests/test_orchestrator_driver.py` (or targeted new file) — stale-params regression: gate writes a `best_params_json` different from `candidate.params_json`; assert the OOS-step `run_backtest_fn` receives the OPTIMIZED best params, not the pre-loop `params = json.loads(candidate.params_json)` capture (spec: "OOS step uses optimized params, not the stale pre-loop capture")
- [x] 2.24 RED: same file — no `optimization_results` row exists (zero-selectable / skipped) → effective params fall back to the original `params_json` unchanged (spec: "No optimization evidence falls back to original params")
- [x] 2.25 RED: same file — `_step_backtested` dispatches `run_optimization()` with `from_date=train_start_utc`, `to_date=train_end_utc` on every point — never `oos_start_utc`/`oos_end_utc` (OOS-window-never-referenced structural assertion at the driver-wiring boundary)
- [x] 2.26 RED: same file — per-point `run_backtest_fn` failure during the optimization step classifies as `OptimizationPointExecutionError` → INCONCLUSIVE pipeline outcome, candidate stays `BACKTESTED`
- [x] 2.27 GREEN: `backend/src/rtb/orchestrator/models.py` — `PipelineConfigs` gains required `optimization: OptimizationConfig` field (before defaulted `oos_criterion`); `RETRYABLE += OptimizationPointExecutionError`; `NONRETRYABLE_INCONCLUSIVE += OptimizationGridError, NoSelectablePointError`
- [x] 2.28 GREEN: mechanically update every existing test constructing `PipelineConfigs` (grep all call sites) to pass the new required `optimization` field
- [x] 2.29 GREEN: `backend/src/rtb/orchestrator/driver.py::_step_backtested` — replace the bare `transition()` stamp: generate grid from `effective_params`, call `run_optimization(...)` bound to the train window via `deps.run_backtest_fn`/`deps.parse_report_fn`, then `evaluate_optimization_gate(...)` with `evaluation_from/to = train window`
- [x] 2.30 GREEN: `backend/src/rtb/orchestrator/driver.py` — remove the L500 capture-once `params = json.loads(candidate.params_json)`; add `_resolve_effective_params(conn, current)` reading `OptimizationResultRepository.latest_passed(candidate_id)` → `best_params_json`, else `params_json`; call it fresh on every loop iteration for all `params=` step kwargs (`_step_optimized`/OOS, walk-forward, sensitivity)
- [x] 2.31 RED: `backend/tests/test_orchestrator_driver.py` — one `@pytest.mark.mt5live` end-to-end pass covering the optimization step against a real research terminal (gated, excluded by default)
- [x] 2.32 GREEN: implement/confirm the gated live path wiring so the marked test is collectible but skipped by default `pytest` invocation
- [x] 2.33 Closing checklist PR2: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` full suite green; `ruff` clean; changed-line count recorded; source-scan + ALL golden-hash tests (001-010) green; `@real_terminal`/`mt5live` deselected by default run

## Phase 3: Documentation

- [x] 3.1 Update `docs/ROADMAP.md` Phase 9b status to reflect the optimization engine + gate landing (both PRs merged)
