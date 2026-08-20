# In-Sample Optimization Specification

## Purpose

`rtb.optimization` deterministically searches a caller-declared parameter grid over the candidate's IN-SAMPLE window ONLY, scoring each point with an injectable risk-adjusted objective and selecting the best fail-closed-selectable point. It never touches the OOS window, never invokes the native MT5 optimizer, and produces a result object; persistence and state transition are the sole responsibility of `optimization-gate`.

## Requirements

### Requirement: Caller-Declared Axes Build a Full Cross-Product Grid

The axes to search MUST be declared explicitly by the caller, using the `ParameterPerturbation` shape (name/step/n_steps/min_value/max_value) reused from `parameter-sensitivity-robustness`. Grid generation MUST be a full cross-product over all declared axes (every combination), NOT the one-at-a-time shape used by sensitivity.

#### Scenario: Two axes produce the cross product
- GIVEN two declared axes with `n_a` and `n_b` candidate values respectively
- WHEN the grid is generated
- THEN it contains exactly `n_a × n_b` points, one per combination

### Requirement: Hard Grid-Point Ceiling Fails Closed Before Any Backtest

Total grid points MUST be bounded by the config's declared `max_grid_points`, itself bounded by a hard `MAX_GRID_POINTS` ceiling (2000, raised from 100 by change `grid-ceiling-and-honest-count`; a config that declares nothing gets `DEFAULT_GRID_POINTS`, 100). A declared axis set whose cross-product size exceeds the ceiling MUST fail closed with a typed error BEFORE any point is generated or any backtest dispatched.

#### Scenario: Within ceiling proceeds
- GIVEN axes whose cross-product size is at or below `MAX_GRID_POINTS`
- WHEN the grid is validated
- THEN generation proceeds and backtests are dispatched

#### Scenario: Exceeding ceiling fails closed pre-execution
- GIVEN axes whose cross-product size exceeds `MAX_GRID_POINTS`
- WHEN the grid is validated
- THEN it raises a typed error and zero backtests execute

### Requirement: In-Sample Window Confinement Is Structural

`run_optimization(...)` MUST take required keyword-only `from_date`/`to_date` with NO default value. The optimizer MUST NOT read, reference, or accept the campaign's `oos_start_utc`/`oos_end_utc` anywhere in its call graph. The driver MUST bind these kwargs only to the campaign's `train_start_utc`/`train_end_utc`.

#### Scenario: Missing window kwargs is a construction error
- GIVEN a caller invokes `run_optimization()` without `from_date`/`to_date`
- WHEN the call is evaluated
- THEN it fails with a missing-argument error before any grid point runs

#### Scenario: Optimizer never references the OOS window
- GIVEN a full `run_optimization()` call bound to the campaign's train window
- WHEN its source and call graph are inspected
- THEN no OOS window field (`oos_start_utc`/`oos_end_utc`) is read anywhere in `rtb.optimization`

### Requirement: Injectable Risk-Adjusted Objective With Fail-Closed Selection

The objective MUST be an injectable pure function `(BacktestMetrics) -> float`, defaulting to `total_net_profit / max_drawdown` (MAR-style). A point MUST NOT be selectable if `max_drawdown <= 0`, `total_net_profit <= 0`, `total_trades < min_trades_per_point` (default 10), or any input metric is non-finite. Selection MUST pick the highest-scoring point among only the selectable ones.

#### Scenario: Degenerate point excluded from selection
- GIVEN a grid point whose `max_drawdown` is 0
- WHEN objective scoring runs
- THEN that point is marked not-selectable and never divides by zero or wins selection

#### Scenario: Best selectable point wins
- GIVEN multiple selectable points with distinct objective scores
- WHEN selection runs
- THEN the point with the highest score is chosen

### Requirement: Zero Selectable Points Leaves the Candidate BACKTESTED

If no grid point is selectable, `run_optimization()` MUST return a result carrying no best point, and the driver/gate MUST NOT transition the candidate — it remains `BACKTESTED`, retryable.

#### Scenario: All points degenerate, no transition occurs
- GIVEN every grid point fails a fail-closed selectability guard
- WHEN optimization completes
- THEN no best point is returned, the candidate stays `BACKTESTED`, and no `optimization_results` row is written

### Requirement: Per-Point Backtest Failure Is INCONCLUSIVE, Zero Mutation

A per-point `run_backtest()` failure MUST raise a typed error, aborting the whole optimization run. It MUST NOT be treated as a low score; it MUST NOT mutate the candidate; the candidate remains `BACKTESTED` and a later retry is safe.

#### Scenario: A backtest failure aborts without partial aggregation
- GIVEN one grid point's `run_backtest()` raises
- WHEN orchestration processes the grid
- THEN the whole run fails closed with a typed error, no partial grid is aggregated, and the candidate stays `BACKTESTED`

### Requirement: Deterministic, No Native MT5 Optimizer

Grid generation, dispatch order, and objective scoring MUST be pure functions of `(base_params, config)` — no clock or random reads. `run_optimization()` MUST NOT invoke, depend on, or require the native MT5 optimizer; each point is one `run_backtest()` call.

#### Scenario: Identical inputs reproduce identical results
- GIVEN the same base params, axes, and objective
- WHEN optimization runs twice
- THEN both runs generate identical grid points in the same order and select the same best point

### Requirement: No Trade Surface; Guarded Entry Points Only

`rtb.optimization` MUST NOT define, import, or expose any order-mutation symbol, and MUST launch every grid-point backtest only through the existing guarded research-terminal entry point.

#### Scenario: Structural scan stays green
- GIVEN the whole-tree structural source scan
- WHEN it runs
- THEN `rtb.optimization` contains no forbidden trade/order-mutation symbols

### Requirement: Immutable Staged Search Plan

For a profile-bound professional candidate, the system MUST freeze before dispatch one canonical plan containing the Model 1 M1-OHLC screening grid/order/window, scoring and selectability policy, normalization bounds, plateau/stability policy and version, diversity distance and version, shortlist size `K`, tie-break order, and the exact Model 4 reevaluation stage. The plan identity MUST be immutable and recomputable. Legacy unprofiled optimization MUST retain existing behavior.

#### Scenario: Plan changes after dispatch
- GIVEN any screening attempt exists
- WHEN a caller changes a plan field or policy version
- THEN resume returns `INCONCLUSIVE` without dispatching another point

#### Scenario: Legacy optimization runs
- GIVEN an unprofiled legacy candidate
- WHEN optimization starts
- THEN the existing deterministic full-grid contract applies

### Requirement: Complete Reproducible Model 1 Screening

Screening MUST execute every planned point exactly once logically through Model 1 M1-OHLC, persist separate non-decisive receipt, metrics, ordinal, status, and attempt identity for every success, failure, and retry, and verify the complete ordered set before promotion. Missing, duplicate, ambiguous claimed-uncommitted, or unauthenticated outcomes MUST yield `INCONCLUSIVE`; they MUST NOT become low scores or a partial shortlist.

#### Scenario: Screening is complete
- GIVEN every planned point has one resolved outcome
- WHEN promotion begins
- THEN the ordered screening evidence reproduces the plan and ranking inputs

#### Scenario: Crash leaves an ambiguous claim
- GIVEN a point is claimed without a committed outcome or authenticated recovery
- WHEN the pipeline resumes
- THEN it refuses redispatch and returns `INCONCLUSIVE`

### Requirement: Deterministic Stable and Diverse Shortlist

Promotion MUST first identify predeclared plateaus/stability from screening metrics, then apply normalized parameter-space diversity using only frozen bounds. It MUST select exactly `K` points when at least `K` eligible points exist, otherwise all eligible points, using the frozen tie-break order. Fixed arithmetic/canonicalization and policy versions MUST make recomputation byte-identical. The single top Model 1 point MUST NOT be promoted alone unless `K=1` was predeclared.

#### Scenario: Scores tie
- GIVEN eligible points tie under stability and diversity criteria
- WHEN the shortlist is computed
- THEN the frozen tie-break order produces one reproducible ordered shortlist

#### Scenario: Too few eligible points
- GIVEN fewer than `K` points satisfy the frozen policy
- WHEN promotion is evaluated
- THEN all eligible points are frozen, or none yields `INCONCLUSIVE`
