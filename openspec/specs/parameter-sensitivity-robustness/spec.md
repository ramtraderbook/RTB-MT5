# Parameter-Sensitivity Robustness Specification

## Purpose

Deterministic parameter-sensitivity gate over a candidate's optimized parameters. Generates a one-at-a-time (OAT) perturbation grid from a config-declared perturbation spec, runs each grid point as one independent deterministic Phase 2 `run_backtest()` call, aggregates per-point metrics into a configurable stability criterion targeting the isolated-peak (overfit) failure mode, and persists the outcome. Distinguishes candidates whose optimum sits on a robust plateau from knife-edge fits that only work at the exact optimized parameters, before a candidate may advance past `WALK_FORWARD_PASSED`. Never writes the locked OOS window — that remains `oos-write-once-lock` territory.

## Requirements

### Requirement: Deterministic Orchestration Over Independently Deterministic Per-Point Backtests

Grid generation, per-point dispatch order, and result aggregation MUST be pure functions of the candidate's optimized `params_json` and the campaign's perturbation spec — no clock or random reads. Each grid point MUST be evaluated by exactly one call to the existing Phase 2 `run_backtest()` (same generated `.ini`/`.set` -> same tester output); the orchestrator MUST NOT depend on, invoke, or require the native MT5 optimizer.

#### Scenario: Byte-identical orchestration replay
- GIVEN the same base params and perturbation spec
- WHEN the sensitivity orchestration runs twice
- THEN both runs generate identical grid points, dispatch in the same order, and produce byte-identical aggregated results

#### Scenario: Per-point backtest is a single deterministic run
- GIVEN a generated grid point and the candidate's `.set` file
- WHEN that point is evaluated
- THEN exactly one `run_backtest()` call executes for that point, and no native MT5 optimizer sweep is invoked anywhere in the path

### Requirement: Config-Declared Perturbation Spec Fails Closed on Unknown Parameters

The parameters to perturb, their step size, and step count MUST be declared explicitly in the campaign's sensitivity config — never discovered from the candidate's `params_json`. A perturbation targeting a parameter name absent from the candidate's `params_json` MUST fail closed with a typed error before any grid point is generated.

#### Scenario: Declared parameter present builds the grid
- GIVEN a sensitivity config declaring parameter `X` with a step size and step count, and a candidate `params_json` containing `X`
- WHEN the grid is generated
- THEN grid points perturb `X` per the declared step size and step count

#### Scenario: Declared parameter absent fails closed
- GIVEN a sensitivity config declaring parameter `Y` that is not present in the candidate's `params_json`
- WHEN grid generation runs
- THEN it fails closed with a typed error and no grid points or backtests are produced

### Requirement: One-at-a-Time Grid Shape Includes the Baseline Point

Each declared parameter MUST be perturbed independently around the optimum, holding all other parameters fixed at their optimized values (one-at-a-time), NOT a full cross-product. The grid MUST include the unperturbed optimum itself as the baseline point.

#### Scenario: Grid size is linear, not multiplicative
- GIVEN a perturbation spec declaring P parameters, each with `n_steps` perturbations applied in both directions (±)
- WHEN the grid is generated
- THEN the total point count equals `1 + Σ(2·n_steps_i)` over the P parameters (baseline plus one ±`n_steps` perturbation series per parameter) — linear in the parameters and steps, never the cross-product `S^P`

#### Scenario: Baseline point is included and unperturbed
- GIVEN any valid perturbation spec
- WHEN the grid is generated
- THEN exactly one point equals the candidate's optimized `params_json` unchanged

### Requirement: Hard Grid-Point Cap Fails Closed Before Any Backtest Runs

Total grid points (baseline plus all OAT perturbations) MUST be bounded by a hard configured cap, mirroring `WalkForwardConfig`'s `MAX_N_FOLDS` pattern. A perturbation spec whose resulting grid size exceeds the cap MUST fail closed with a typed error before any `run_backtest()` call is dispatched.

#### Scenario: Spec within the cap proceeds
- GIVEN a perturbation spec whose computed grid size is at or below the configured cap
- WHEN the spec is validated
- THEN grid generation proceeds and backtests are dispatched normally

#### Scenario: Spec exceeding the cap fails closed pre-execution
- GIVEN a perturbation spec whose computed grid size exceeds the configured cap
- WHEN the spec is validated
- THEN it fails closed with a typed error and zero backtests are executed

### Requirement: Configurable, Deterministic Stability Criterion Targets the Isolated-Peak Failure Mode

The pass criterion MUST be a pure function `(grid_results) -> passed` with no clock or random reads, campaign-configurable, with a documented default that targets the isolated-peak (overfit) failure mode: a robust optimum sits on a plateau where neighboring perturbed points remain acceptable; a fragile spike where only the exact optimum passes MUST fail.

#### Scenario: Plateau optimum passes
- GIVEN grid results where the baseline optimum and its neighboring perturbed points all meet the criterion's acceptability threshold
- WHEN the criterion is evaluated
- THEN it returns `passed=True`

#### Scenario: Isolated-peak optimum fails
- GIVEN grid results where only the unperturbed baseline point meets the acceptability threshold and every perturbed neighbor falls well below it
- WHEN the criterion is evaluated
- THEN it returns `passed=False`

#### Scenario: Criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured criteria evaluating equivalent grid results
- WHEN each is evaluated
- THEN each applies only its own campaign's criterion, and repeated evaluation of identical grid results yields the same outcome every time

### Requirement: Single-Transaction Gate Atomicity and Guards

The gate MUST validate `candidate.campaign_id == campaign.id` before any write, raising a typed ownership error otherwise. It MUST raise loudly, before touching `conn`, if called while `conn` is already inside an open transaction. It MUST call the standalone `enforce_campaign_limits()` before, and outside, its own atomic block. It MUST then perform, inside exactly ONE `with transaction(conn):` block and in this order, the `sensitivity_results` insert FIRST, then the candidate-state UPDATE (a plain `UPDATE` so the migration-002 OOS-lock trigger and the migration-008 evidence-required trigger both still fire), then `transition_log` append(s); a mid-write failure MUST roll back all of it, leaving the candidate at its prior state with no orphaned rows, and a retried call MUST be safe. The gate MUST NOT insert, update, or delete any `oos_results` row.

#### Scenario: Ownership mismatch rejected before any write
- GIVEN a candidate whose `campaign_id` does not match the target campaign
- WHEN the sensitivity gate is evaluated
- THEN a typed ownership error is raised and no row is written

#### Scenario: Called inside an open transaction fails loudly
- GIVEN `conn` already has an open transaction
- WHEN the sensitivity gate is invoked
- THEN it raises immediately, before any statement executes

#### Scenario: Mid-write failure rolls back completely and retry succeeds
- GIVEN the `sensitivity_results` insert succeeded but the candidate-state UPDATE or `transition_log` append fails before commit
- WHEN the transaction rolls back
- THEN the candidate remains `WALK_FORWARD_PASSED`, no `sensitivity_results` row exists (the earlier insert is rolled back with the rest), and re-invoking the gate with the same inputs succeeds and produces exactly one evidence row

#### Scenario: OOS write-once lock preserved
- GIVEN a candidate in `WALK_FORWARD_PASSED` with an existing same-campaign `passed=1` `oos_results` row
- WHEN the sensitivity gate is evaluated
- THEN it reads that row but never inserts, updates, or deletes any `oos_results` row

#### Scenario: A passed evaluation reaches SENSITIVITY_PASSED with exactly one evidence row
- GIVEN a candidate in `WALK_FORWARD_PASSED` whose grid results pass the configured criterion
- WHEN the gate completes its transaction
- THEN exactly one `sensitivity_results` row exists (inserted before the UPDATE) and the candidate is `SENSITIVITY_PASSED`

#### Scenario: A failed evaluation reaches CANDIDATE_REJECTED with its evidence row
- GIVEN a candidate in `WALK_FORWARD_PASSED` whose grid results fail the configured criterion
- WHEN the gate completes its transaction
- THEN exactly one `sensitivity_results` row exists with `passed=0` (inserted before the UPDATE), the candidate is `CANDIDATE_REJECTED`, and the campaign is `CAMPAIGN_REJECTED`

#### Scenario: Migration-002 OOS-lock trigger still fires on the candidate UPDATE
- GIVEN the gate's plain `UPDATE candidates SET state = 'SENSITIVITY_PASSED'` (or `CANDIDATE_REJECTED`)
- WHEN that statement executes inside the gate's transaction, after the evidence insert
- THEN the existing migration-002 OOS-lock trigger evaluates exactly as it does for any other candidate state UPDATE

### Requirement: Gate Cross-Validates Evidence Binding and Window Confinement

Before persisting, the gate MUST cross-validate the supplied `SensitivityResult` against the candidate and campaign it is being recorded for, as a pure defense-in-depth guard that runs before the atomic transaction and mutates nothing on failure (mirroring the walk-forward gate's confinement guard). Specifically: (a) **evidence binding** — the result's `base_params` MUST equal the candidate's own parsed `params_json`, and the baseline (unperturbed optimum) point MUST be present, so a grid computed around a *different* candidate's optimum can never drive this candidate to `SENSITIVITY_PASSED`; (b) **window confinement** — any persisted evaluation window MUST lie within `[train_start_utc, oos_start_utc)`, never the locked OOS window; (c) **structural consistency** — the perturbation-spec/per-point-results collections MUST correspond (no length mismatch). A violation MUST raise a campaign-typed error (never leaking a `rtb.sensitivity` error type) with no candidate mutation and no `sensitivity_results` row.

#### Scenario: Result whose base_params differ from the candidate is rejected
- GIVEN a `SensitivityResult` whose `base_params` do not equal the candidate's parsed `params_json`
- WHEN the sensitivity gate is evaluated
- THEN it raises a campaign-typed error, the candidate is not transitioned, and no `sensitivity_results` row is written

#### Scenario: Result missing the baseline point is rejected
- GIVEN a `SensitivityResult` whose grid does not contain the unperturbed optimum baseline point
- WHEN the sensitivity gate is evaluated
- THEN it fails closed with a campaign-typed error and no mutation occurs

#### Scenario: An evaluation window crossing the locked OOS range is rejected
- GIVEN a `SensitivityResult` carrying an evaluation window whose end is at or beyond the campaign's `oos_start_utc`
- WHEN the sensitivity gate is evaluated
- THEN it fails closed with a campaign-typed error and no mutation occurs

### Requirement: Fail-Closed on Per-Point Backtest Failure — Abort-and-Raise, No Mutation

A per-point `run_backtest()` failure or a degenerate grid point (e.g., zero trades) MUST fail closed by raising a typed error. Such a failure is INCONCLUSIVE (an infrastructure or insufficient-data condition), NOT a criterion FAIL: it MUST NOT transition the candidate, MUST NOT write a `sensitivity_results` row, and MUST leave the candidate at `WALK_FORWARD_PASSED` so a later retry (once the cause is resolved) is safe. Only a conclusive criterion evaluation may drive `CANDIDATE_REJECTED`.

#### Scenario: A per-point backtest failure raises without mutation and is retry-safe
- GIVEN one grid point's `run_backtest()` call raises or errors
- WHEN orchestration is running the grid-point sequence
- THEN the whole sensitivity evaluation fails closed with a typed error, no partial grid is silently aggregated into a pass, the candidate is NOT transitioned (stays `WALK_FORWARD_PASSED`), no `sensitivity_results` row is written, and re-invoking the gate after the cause is resolved is safe

#### Scenario: A degenerate grid point raises without mutation
- GIVEN a grid point's backtest produces zero trades
- WHEN aggregation is attempted
- THEN it fails closed with a typed error rather than computing a criterion over insufficient data, no evidence row is written, and the candidate remains `WALK_FORWARD_PASSED`

### Requirement: sensitivity_results Persistence Contract

`sensitivity_results` MUST be a STRICT SQLite table with `UNIQUE(candidate_id)` referencing `candidates(id)`, storing the perturbation spec, per-point metrics (JSON), the aggregate stability metric, `passed`, and `recorded_at_utc`. Migration 006 MUST be additive and forward-only.

#### Scenario: First evaluation insert succeeds
- GIVEN a candidate with no existing `sensitivity_results` row
- WHEN the gate records its evaluation
- THEN exactly one row is inserted with the perturbation spec, per-point metrics, aggregate metric, `passed`, and `recorded_at_utc`

#### Scenario: Second insert for the same candidate rejected
- GIVEN a candidate already has a `sensitivity_results` row
- WHEN a second insert is attempted for that `candidate_id`
- THEN it is rejected by the `UNIQUE(candidate_id)` constraint

#### Scenario: Migration is additive
- GIVEN the Phase 4/5-slice-2 schema is present
- WHEN migration 006 runs
- THEN `schema_version` increments, `sensitivity_results` exists, and all prior tables/rows are unchanged

### Requirement: No New MT5 Execution Path; Research-Terminal Isolation Unaffected

The orchestrator MUST NOT define, import, or expose any order-mutation symbol (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`), and MUST launch grid-point backtests only through the existing `research`-terminal guard/launch choke point (unchanged from Phase 2/4).

#### Scenario: Structural source-scan stays green
- GIVEN the sensitivity module tree
- WHEN the structural source-scan test runs
- THEN it finds no forbidden trade/order-mutation symbols anywhere under the new module(s)

#### Scenario: Grid-point backtests run only on research terminals
- GIVEN a grid point's `run_backtest()` dispatch
- WHEN it launches the MT5 tester
- THEN it goes through the existing `guard.approve()`/`process.launch()` choke point and only ever targets a `research`-mode terminal

### Requirement: Sensitivity Gate Verifies Aggregates Against a Recompute Using the Config-Trusted Threshold

The sensitivity gate MUST obtain ground truth by recomputing via the existing pure builder `build_sensitivity_result(base_params, grid_points, point_results, max_neighbor_profit_degradation=<config-trusted>)` and MUST reject with a typed `CampaignError` if the recomputed result does not equal (exact, no tolerance) the caller-supplied `SensitivityResult`. The `max_neighbor_profit_degradation` value used for the recompute MUST come from the campaign's trusted `SensitivityConfig` and MUST NEVER be read from the self-reported `result.neighbor_degradation_threshold` field. This check follows the shared aggregate-consistency contract defined under `walk-forward-robustness`'s "Gate Pass Criteria Gate on Recomputed Ground Truth, Not Self-Reported Aggregates": pure, pre-transaction, no mutation on failure.

#### Scenario: Honest result matches the recompute and proceeds
- GIVEN a `SensitivityResult` produced by `build_sensitivity_result(base_params, grid_points, point_results, max_neighbor_profit_degradation=<config value>)` from genuine grid data
- WHEN the sensitivity gate evaluates the candidate
- THEN the recomputed result equals the supplied result exactly, and the gate proceeds to normal pass/fail evaluation with no false-reject

#### Scenario: Inflated robust_point_fraction is rejected before any mutation
- GIVEN a `SensitivityResult` with genuine `point_results` but a hand-set `robust_point_fraction` that the builder does not produce from those points
- WHEN the sensitivity gate evaluates the candidate
- THEN it raises a typed `CampaignError`, the candidate is NOT transitioned, and no `sensitivity_results` row is written

#### Scenario: Inflated self-reported threshold cannot buy a pass
- GIVEN a `SensitivityResult` with genuine `point_results` but a self-reported `neighbor_degradation_threshold` of `1.0` intended to inflate `robust_point_fraction`, while the campaign's `SensitivityConfig` declares a stricter trusted `max_neighbor_profit_degradation`
- WHEN the sensitivity gate recomputes using the config-trusted threshold (never the self-reported one)
- THEN the recomputed result differs from the supplied result, and the gate rejects with a typed `CampaignError`, the candidate is NOT transitioned, and no `sensitivity_results` row is written

#### Scenario: Aggregate-consistency check runs before the transaction
- GIVEN a candidate that would otherwise pass evidence-binding and confinement guards
- WHEN the aggregate-consistency guard runs
- THEN it executes and completes (pass or raise) entirely outside and before the gate's `with transaction(conn):` block, mutating nothing on rejection

### Requirement: SENSITIVITY_PASSED Is Structurally Locked to Passing Evidence

Reaching `SENSITIVITY_PASSED` MUST be structurally impossible without a corresponding `passed=1` `sensitivity_results` row — enforced by a migration-008 `BEFORE UPDATE` trigger on `candidates` (mirroring the migration-002 OOS lock and the migration-007 approved-package lock), NOT merely by `transition()`'s refusal and the gate's own insert-before-update ordering. Conversely, inserting a `sensitivity_results` row MUST be structurally impossible unless the candidate is in `WALK_FORWARD_PASSED` at insert time — enforced by a migration-008 `BEFORE INSERT` trigger on `sensitivity_results` (mirroring migration-003's `oos_results` INSERT-origin guard). Together the two triggers close both forge directions.

#### Scenario: Raw UPDATE to SENSITIVITY_PASSED without evidence is refused
- GIVEN a candidate in `WALK_FORWARD_PASSED` with no `sensitivity_results` row
- WHEN a raw `UPDATE candidates SET state = 'SENSITIVITY_PASSED'` is issued directly, bypassing the gate
- THEN the migration-008 trigger raises, the statement fails, and the candidate remains `WALK_FORWARD_PASSED`

#### Scenario: Raw INSERT of evidence for a candidate not in the prior state is refused
- GIVEN a candidate NOT in `WALK_FORWARD_PASSED`
- WHEN a raw `INSERT INTO sensitivity_results` references that candidate
- THEN the migration-008 INSERT trigger raises, the statement fails, and no row is written

#### Scenario: The legitimate gate path satisfies both triggers
- GIVEN a candidate in `WALK_FORWARD_PASSED` evaluated through the sensitivity gate
- WHEN the gate's transaction runs (evidence insert, then candidate UPDATE)
- THEN the INSERT trigger finds the candidate in the correct prior state, the UPDATE trigger finds the required passed evidence row, and the candidate reaches `SENSITIVITY_PASSED`

### Requirement: Grid Points Have Canonical Evidence
Points MUST persist context, report, and stage binding. Gates MUST revalidate; retries MUST reuse them.
#### Scenario: Inconsistent
- GIVEN metrics disagree
- WHEN gating
- THEN mutation is refused
#### Scenario: Resume
- GIVEN persisted points
- WHEN resuming
- THEN only missing points run
