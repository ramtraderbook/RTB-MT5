# Design: Phase 9b — Candidate Optimization (System A)

## Technical Approach

Mirror `rtb.sensitivity` (config/grid/runner) and `rtb.campaign.sensitivity_gate` end-to-end, changing only: grid shape (cross-product, not OAT), selection (objective picks a best point), persistence (multi-pass `optimization_results`, migration 010), and driver wiring (`_step_backtested` runs the engine; per-iteration `effective_params` fixes the `driver.py:500` capture-once bug). Per-point metrics come from `BacktestReport.metrics` (`BacktestMetrics.total_net_profit/max_drawdown/total_trades/profit_factor`, `tester/report.py:198-219`) — NOT `compute_deal_analytics` (deal-level analytics, never in the runner loop).

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Module layout | `rtb/optimization/{errors,config,models,grid,objective,runner}.py` | reuse `rtb.sensitivity` | OAT vs cross-product algorithms must not share a generator; distinct error types keep driver retry classification unambiguous |
| Grid | full cross-product of axis offsets, `MAX_GRID_POINTS = 100`, formula-checked BEFORE generation | staged/random search | deterministic, matches proposal; ceiling `prod(2*n_steps_i + 1)` fail-closed |
| Objective | `score = total_net_profit / max_drawdown`, guards return non-selectable (`None`) | raw net profit | risk-adjusted (confirmed); guards make divide-by-zero impossible |
| Zero selectable | runner raises `NoSelectablePointError` (NONRETRYABLE_INCONCLUSIVE) → candidate stays BACKTESTED, retryable | auto-reject | proposal residual #3; gate never sees degenerate results |
| Gate trust | gate REGENERATES the grid from `candidate.params_json` + trusted `OptimizationConfig` and requires equality, then recomputes scores/best with the trusted objective | sensitivity-style per-point diff checks | stronger and simpler than OAT binding for a joint grid (≤100 points, cheap); closes fabricated-best and foreign-grid attacks in one check |
| Multi-pass rows | `UNIQUE (candidate_id, pass_number)`, NO one-per-candidate trigger; per-(candidate,pass) BEFORE INSERT REPLACE-guard | one-per-candidate (008 shape) | `OPTIMIZED → OPTIMIZED` self-loop is by design, bounded by `max_optimization_passes`; the REPLACE-guard preserves the migration-008 `INSERT OR REPLACE` lesson without forbidding passes |
| Limit accounting | gate computes `pass_number = candidate.optimization_passes + 1`, enforces via `enforce_campaign_limits` with `usage.optimization_passes = pass_number` | caller-computed | single place; `first_violated_limit` (`limits.py:136`) rejects the CAMPAIGN on `> max_optimization_passes` (settled Phase-4 behavior); candidate untouched |

## `rtb.optimization` contracts (PR1)

- `errors.py`: `OptimizationError(Exception)` base; `OptimizationGridError` (spec/ceiling/bounds — INCONCLUSIVE, non-retryable), `OptimizationPointExecutionError` (per-point backtest/parse failure — RETRYABLE), `NoSelectablePointError` (INCONCLUSIVE, non-retryable). Names deliberately distinct from sensitivity's so `orchestrator/models.py` RETRYABLE/NONRETRYABLE tuples import both without aliasing.
- `config.py`: `OptimizationAxis` — frozen/slots, fields `name, step, n_steps=2, min_value=None, max_value=None`, `__post_init__` mirroring `_validate_perturbation` (`sensitivity/config.py:69-86`). `MAX_GRID_POINTS = 100`. `OptimizationConfig(axes: tuple[OptimizationAxis, ...], max_grid_points=MAX_GRID_POINTS, min_trades_per_point=10)` — fail-closed `__post_init__`: non-empty unique-named axes, `2 <= max_grid_points <= MAX_GRID_POINTS`, `min_trades_per_point >= 1`, NO seed field.
- `grid.py`: `generate_optimization_grid(base_params, config) -> tuple[OptimizationGridPoint, ...]`. Order: (1) ceiling `prod(2*n_steps+1) > config.max_grid_points → OptimizationGridError` (pure function of config, checked first); (2) per-axis pre-flight mirroring `sensitivity/grid.py:59-102` (name present, numeric non-bool base, int-base/float-step refusal, extreme-offset bounds check — monotonic, no clamping); (3) `itertools.product` over per-axis offsets ascending `-n..+n` (0 included), axes in declared order, `index` = enumeration order. `OptimizationGridPoint(index, offsets: Mapping[str, int], params: Mapping[str, object])` in `models.py`, `to_dict()` fixed key order.
- `objective.py`: `Objective = Callable[[OptimizationPointResult], float | None]` (`None` = non-selectable, never comparable). `mar_objective(min_trades_per_point: int) -> Objective`: returns `None` if any of `total_trades < min_trades_per_point`, `net_profit <= 0`, `max_drawdown <= 0`, or any metric non-finite (`math.isfinite`); else `net_profit / max_drawdown`. `objective_from_config(config)` = `mar_objective(config.min_trades_per_point)`. `DEFAULT_OBJECTIVE_NAME = "net_profit_over_max_drawdown"` (single source of truth, persisted).
- `runner.py`: `run_optimization(approved: ApprovedTarget, ex5_path, grid, config, *, symbol, period, from_date, to_date, objective=None, objective_name=DEFAULT_OBJECTIVE_NAME, run_backtest_fn=run_backtest, parse_report_fn=parse_report, **backtest_kwargs) -> OptimizationResult`. `from_date`/`to_date` REQUIRED keyword-only, no defaults; `rtb.optimization` never references any OOS field (structural in-sample confinement). Mirrors `run_sensitivity` (`sensitivity/runner.py:61-168`): empty-grid + oversize dispatch-time re-checks; per-point `cwd = <cwd>/point_<index>`; per-point failure → `OptimizationPointExecutionError`; NO insufficient-trades exception — under-traded points are simply non-selectable. Aggregation via pure `build_optimization_result(base_params, grid_points, point_results, *, objective, objective_name)` (models.py): scores every point, best = max score with tie → LOWEST index (deterministic), zero selectable → `NoSelectablePointError`. `OptimizationResult(n_points, base_params, grid_points, point_results, scores: tuple[float | None, ...], best_index, best_params, best_score, objective_name)`.

## Migration 010 + gate (PR2)

`_MIGRATION_010_OPTIMIZATION_RESULTS` (single-literal RAISE messages; 001-009 byte-identical):

```sql
CREATE TABLE optimization_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates (id),  -- NOT UNIQUE: one row per pass
    pass_number INTEGER NOT NULL CHECK (pass_number >= 1),
    base_params_json TEXT NOT NULL, grid_points_json TEXT NOT NULL,
    grid_metrics_json TEXT NOT NULL, scores_json TEXT NOT NULL,
    objective_name TEXT NOT NULL, best_index INTEGER NOT NULL,
    best_params_json TEXT NOT NULL, best_score REAL NOT NULL,
    evaluation_from_utc TEXT NOT NULL, evaluation_to_utc TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL,
    UNIQUE (candidate_id, pass_number)
) STRICT;
```

Triggers: `optimization_results_no_update` / `_no_delete` (mirror `sensitivity_results_no_update`, schema.py:666-670); `optimization_results_insert_requires_backtested_or_optimized_candidate` BEFORE INSERT `WHEN NOT EXISTS (SELECT 1 FROM candidates WHERE id = NEW.candidate_id AND state IN ('BACKTESTED','OPTIMIZED'))` (mirror 008 insert-origin, schema.py:745-751); `optimization_results_one_per_pass` BEFORE INSERT `WHEN EXISTS (... candidate_id = NEW.candidate_id AND pass_number = NEW.pass_number)` — fires on REPLACE's insert half regardless of `recursive_triggers` (008 lesson, schema.py:779-810) while permitting new passes; `candidates_optimized_requires_passed_result` BEFORE UPDATE ON candidates `WHEN NEW.state = 'OPTIMIZED' AND NOT EXISTS (... passed = 1)` (mirror 002/008 evidence-required).

`rtb/campaign/optimization_gate.py::evaluate_optimization_gate(conn, *, campaign, candidate, result: OptimizationResult, config: OptimizationConfig, evaluation_from_utc, evaluation_to_utc, usage, now_utc, objective=None, objective_name=DEFAULT_OBJECTIVE_NAME, reason="") -> Candidate` — structural mirror of `evaluate_sensitivity_gate` (`sensitivity_gate.py:453-639`):

0. ownership guard (`CandidateOwnershipError`); 0.5 evidence guard `_validate_optimization_evidence`: parse `candidate.params_json`, require `result.base_params ==` it; REGENERATE `generate_optimization_grid(candidate_params, config)` and require exact equality with `result.grid_points`; grid/point_results one-to-one; window non-inverted and within `[campaign.train_start_utc, campaign.oos_start_utc)` (reuse `parse_utc_date`); launder JSON/`OptimizationError` into `OptimizationEvidenceError`; 0.6 aggregate guard `_validate_optimization_aggregates`: recompute `build_optimization_result(...)` with TRUSTED objective (`objective or mar_objective(config.min_trades_per_point)`) and NaN-aware compare via `_raise_if_aggregate_mismatch`; 1. `conn.in_transaction → RuntimeError`; 2. `passed = True` always (INCONCLUSIVE never reaches this gate — no reject edge here; limit violations reject the campaign, degenerate runs stop upstream); 3. STANDALONE `enforce_campaign_limits` with `usage` replaced by `optimization_passes = candidate.optimization_passes + 1`; 4. ONE `with transaction(conn):` — (a) fresh campaign ACTIVE, (b) fresh candidate state in {BACKTESTED, OPTIMIZED} AND fresh `optimization_passes == candidate.optimization_passes` (stale-snapshot/concurrent-pass guard), (c) `CANDIDATE_TRANSITIONS` lookup for `(current, OPTIMIZED)`, (d) `OptimizationResultRepository.insert(...)` (nesting-aware, `pass_number = candidate.optimization_passes + 1`) BEFORE (e) `UPDATE candidates SET state = 'OPTIMIZED', optimization_passes = ? WHERE id = ?`, (f) `TransitionLogRepository.append` (`reason or "optimize:passed"`). Returns updated `Candidate` (new state + incremented passes).

`machine.py` guard 2.9: refuse `target is CandidateState.OPTIMIZED` with `RobustnessGateWriteOnceViolationError` ("OPTIMIZED may only be entered via rtb.campaign.optimization_gate.evaluate_optimization_gate()"), inserted after guard 2.8 (`machine.py:135-140`); `states.py` untouched (self-loop stays, table shape correct).

## Driver wiring + stale-params fix (PR2)

- `orchestrator/models.py`: `PipelineConfigs` gains `optimization: OptimizationConfig` (before defaulted `oos_criterion`); RETRYABLE += `OptimizationPointExecutionError`; NONRETRYABLE_INCONCLUSIVE += `OptimizationGridError`, `NoSelectablePointError`.
- `_step_backtested` (driver.py:239-256) replaced: generate grid from `effective_params`, `run_optimization(approved, artifacts.ex5_path, grid, configs.optimization, symbol=..., period=..., from_date=_parse_date(campaign.train_start_utc), to_date=_parse_date(campaign.train_end_utc), cwd=jobs_cwd/"optimization", run_backtest_fn=deps.run_backtest_fn, parse_report_fn=deps.parse_report_fn, **artifacts.backtest_kwargs)`, then `evaluate_optimization_gate(...)` with `evaluation_from/to = train window`. No per-point ingest (mirror sensitivity — evidence is self-contained JSON).
- Stale-params fix: delete the L500 capture-once `params = json.loads(candidate.params_json)`; each loop iteration resolves `effective_params = _resolve_effective_params(conn, current)` = latest `passed=1` `optimization_results` row (max `pass_number`, via new `OptimizationResultRepository.latest_passed(candidate_id)`) → `best_params_json`, else `params_json`. All `params=` step kwargs use it — OOS (`_step_optimized`), walk-forward, sensitivity now consume optimized params.

## Data Flow

    BACKTESTED ── generate_optimization_grid ──> run_optimization (train window ONLY, guarded run_backtest per point)
        └─ OptimizationResult ──> evaluate_optimization_gate ── [regen-grid + recompute-best + limits]
             └─ txn: INSERT optimization_results → UPDATE candidate OPTIMIZED (+passes) → transition_log
    OPTIMIZED ── driver re-reads effective_params (latest passed best_params_json) ──> OOS backtest

## File Changes

| File | Action |
|---|---|
| `backend/src/rtb/optimization/{__init__,errors,config,models,grid,objective,runner}.py` | Create (PR1) |
| `backend/tests/test_optimization_{config,grid,objective,runner}.py`, `test_permissions.py` (+`TestOptimizationModuleCoveredByStructuralScan`) | Create/Modify (PR1) |
| `backend/src/rtb/storage/schema.py` (append `_MIGRATION_010_OPTIMIZATION_RESULTS`), `storage/campaigns.py` (`OptimizationResultRepository`, `OptimizationResultRecord`) | Modify (PR2) |
| `backend/src/rtb/campaign/{optimization_gate.py new, machine.py, errors.py (+OptimizationEvidenceError), __init__.py}` | Create/Modify (PR2) |
| `backend/src/rtb/orchestrator/{driver.py,models.py}` | Modify (PR2) |
| `backend/tests/{test_storage_schema_migration_010.py, test_optimization_gate.py, test_campaign_integration.py, test_orchestrator_driver*.py}` | Create/Modify (PR2) |

## Testing Strategy

| Layer | What | How |
|---|---|---|
| Unit (PR1) | grid cross-product arithmetic/order/index, ceiling-before-generation, bounds/type refusals; objective guards (dd<=0, profit<=0, trades<min, non-finite) never divide/select; runner best-selection, lowest-index tie-break, per-point cwd isolation, `NoSelectablePointError`, determinism (two identical runs byte-identical) | pure + fake `run_backtest_fn`/`parse_report_fn` (sensitivity-test pattern) |
| Gate (PR2) | atomicity/rollback, evidence-before-UPDATE, ownership, window confinement (OOS-touching window refused), regen-grid mismatch, aggregate-recompute mismatch (fabricated best refused), max-passes → campaign rejected, stale-passes refusal, OPTIMIZED unreachable via `transition()` (guard 2.9), self-loop second pass inserts pass_number=2 | in-memory DB, fake results (`test_sensitivity_gate.py` pattern) |
| Migration | 010 golden-hash + 001-009 byte-identical pins; trigger tests: no UPDATE/DELETE, insert-origin state, REPLACE-guard, evidence-required UPDATE, raw-UPDATE-to-OPTIMIZED refused | `test_storage_schema_migration_009.py` pattern |
| Driver | stale-params regression (gate writes best≠base; assert OOS `run_backtest_fn` receives best), OOS-leakage (optimizer `from_date/to_date` == train window on every point), INCONCLUSIVE classification | fake-tester DI (`test_campaign_integration.py`) |
| Live | one `@pytest.mark.mt5live` end-to-end pass | gated, excluded by default |

## Threat Matrix

N/A — no new routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. `rtb.optimization` only forwards the caller-minted `ApprovedTarget` to the injected `run_backtest_fn` (existing guarded tester choke-point); no `subprocess` import; structural source-scan covers the package by `rglob`.

## Migration / Rollout

Migration 010 additive (`user_version` 9→10); pre-010 DBs unaffected. Rollback: revert PR2 then PR1 (restores bare-stamp edge and removes guard 2.9 together).

## Open Questions

None — residual assumptions from the proposal are resolved as designed (MAX_GRID_POINTS=100, min_trades_per_point=10, zero-selectable stays BACKTESTED).
