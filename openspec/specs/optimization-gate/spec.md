# Optimization Gate Specification

## Purpose

`rtb.campaign.optimization_gate.evaluate_optimization_gate(...)` is the SOLE sanctioned writer of `OPTIMIZED`. It recomputes ground truth from the raw per-point results (never trusting a caller-supplied best point), persists evidence atomically before the candidate UPDATE, enforces ownership/window-confinement/pass-count guards, and supports the `OPTIMIZED -> OPTIMIZED` self-loop for bounded multi-pass optimization.

## Requirements

### Requirement: Sole Path to OPTIMIZED

`machine.transition()` MUST refuse `target_state=OPTIMIZED` unconditionally, before any table lookup (see `campaign-state-machine` guard 2.9). Only `evaluate_optimization_gate()` may write `OPTIMIZED`, including the `OPTIMIZED -> OPTIMIZED` self-loop for a second/later pass.

#### Scenario: Bare transition() refused
- GIVEN a candidate in `BACKTESTED` or `OPTIMIZED`
- WHEN `machine.transition(..., target_state=OPTIMIZED)` is called directly
- THEN it raises a typed error before any table lookup, and the candidate is unchanged

### Requirement: Single-Transaction Atomicity, Evidence Before UPDATE

The gate MUST perform, inside exactly ONE `with transaction(conn):` block: the `optimization_results` insert FIRST, then the candidate-state UPDATE to `OPTIMIZED` (a plain `UPDATE` so the migration-010 evidence-required trigger fires) — this SAME UPDATE also sets `candidates.params_json` to the selected `result.best_params`, NORMATIVE and load-bearing (Judgment Day FIX-2), not merely a side-effect: once a candidate is `OPTIMIZED`, its canonical declared parameters ARE the selected best in-sample point, and the downstream `sensitivity` gate's own evidence-binding guard validates a later result's `base_params` against THIS SAME column (walk-forward binds by fold-window confinement, not params; the driver dispatches the optimized params to OOS / walk-forward / Monte-Carlo) — then a `transition_log` append. A mid-write failure MUST roll back all of it; a retried call MUST be safe. The full pass history, including the original pre-optimization params (`pass_number=1`'s own `base_params_json`), remains queryable via `optimization_results` and is never lost; pre-optimization `BACKTESTED`/smoke-test evidence rows already persisted under the original params are not retroactively rewritten. `params_json` becomes DB-frozen (immutable) only after the campaign's single OOS look is consumed.

#### Scenario: Mid-write failure rolls back completely
- GIVEN the `optimization_results` insert succeeded but the UPDATE or log append fails before commit
- WHEN the transaction rolls back
- THEN no `optimization_results` row exists, the candidate remains at its prior state, and re-invoking the gate succeeds

#### Scenario: A passed run reaches OPTIMIZED with exactly one new evidence row
- GIVEN a candidate in `BACKTESTED` with a selectable-best optimization result
- WHEN the gate completes its transaction
- THEN exactly one new `optimization_results` row exists (inserted before the UPDATE), the candidate is `OPTIMIZED`, and `candidates.params_json` equals `result.best_params` (Judgment Day FIX-2 — the params write is normative, not a side-effect)

### Requirement: Ownership and In-Sample-Window Confinement Guards

The gate MUST validate `candidate.campaign_id == campaign.id` before any write, raising a typed ownership error otherwise. It MUST validate the optimization's evaluation window lies within `[train_start_utc, oos_start_utc)`, never the locked OOS window, mutating nothing on failure.

#### Scenario: Ownership mismatch rejected before any write
- GIVEN a candidate whose `campaign_id` does not match the target campaign
- WHEN the gate is evaluated
- THEN a typed ownership error is raised and no row is written

#### Scenario: Window crossing OOS boundary rejected
- GIVEN an optimization result whose window end is at or beyond `oos_start_utc`
- WHEN the gate is evaluated
- THEN it fails closed with a typed error and no mutation occurs

### Requirement: Pass-Count Enforcement

The gate MUST refuse to write `OPTIMIZED` if `usage.optimization_passes >= limits.max_optimization_passes`, and MUST increment `optimization_passes` as part of the same atomic transaction on a passing write.

#### Scenario: Pass limit reached refuses the write
- GIVEN a candidate whose `optimization_passes` already equals `max_optimization_passes`
- WHEN the gate is evaluated for another pass
- THEN it raises a typed limit error, no evidence row is written, and the candidate is unchanged

#### Scenario: Passing write increments the counter
- GIVEN a candidate under its pass limit with a selectable-best result
- WHEN the gate commits
- THEN `optimization_passes` is incremented by exactly 1 within the same transaction

### Requirement: Gate Recomputes Ground Truth From Raw Per-Point Results

The gate MUST NOT trust a caller-supplied "best point"; it MUST recompute the objective and best-point selection from the raw per-point results using the campaign's trusted configuration, and reject with a typed error if the recomputed best differs from the supplied one.

#### Scenario: Inflated self-reported best is rejected
- GIVEN a result whose genuine per-point data would select point A, but the caller supplies point B as "best"
- WHEN the gate recomputes ground truth
- THEN it raises a typed error, the candidate is not transitioned, and no row is written

### Requirement: optimization_results Persistence Contract (Migration 010)

`optimization_results` MUST be a STRICT SQLite table (migration 010, additive; 001-009 byte-identical/golden-hash-pinned) mirroring `sensitivity_results`' shape — referencing `candidates(id)`, storing the grid/axes spec, per-point metrics (JSON), the chosen best params, objective score, `passed`, `recorded_at_utc`. Unlike `sensitivity_results`, it MUST NOT have a `UNIQUE(candidate_id)`/one-per-candidate constraint — multiple rows per candidate are permitted (one per pass), bounded only by the pass-count guard above. An INSERT-origin trigger MUST require the referenced candidate be in `BACKTESTED` or `OPTIMIZED` at insert time. A `BEFORE UPDATE` trigger on `candidates` MUST require an existing `passed=1` `optimization_results` row before allowing a state UPDATE to `OPTIMIZED`. Every `RAISE(...)` message in these triggers MUST be a single string literal (no `||`).

#### Scenario: Multiple passes recorded for one candidate
- GIVEN a candidate that has already completed one optimization pass
- WHEN a second pass runs through the gate
- THEN a second `optimization_results` row is inserted successfully — no unique-per-candidate constraint blocks it

#### Scenario: Raw UPDATE to OPTIMIZED without evidence is refused
- GIVEN a candidate in `BACKTESTED` with no `optimization_results` row
- WHEN a raw `UPDATE candidates SET state = 'OPTIMIZED'` is issued directly
- THEN the migration-010 trigger raises and the candidate remains `BACKTESTED`

#### Scenario: Migration 010 is additive
- GIVEN the migration-009 schema is present
- WHEN migration 010 runs
- THEN `user_version` becomes 10, `optimization_results` exists, and all prior tables/rows and the golden hash of migrations 001-009 are unchanged

### Requirement: Write-Once Per-Trial Evidence

Every evaluated parameter point MUST be persisted with canonical parameters, window, metrics, tester receipt, ordinal, and verdict before best-point selection is accepted. The gate MUST recompute total search cost from these rows and MUST fail closed on missing, duplicate, non-finite, or profile-mismatched trials.

#### Scenario: Complete search evidence

- GIVEN all dispatched trials have valid write-once records
- WHEN the gate selects the best point
- THEN selection and total trial count are reproducible from persisted evidence

#### Scenario: Trial evidence is incomplete

- GIVEN a dispatched trial lacks a valid record or receipt
- WHEN the gate evaluates
- THEN no best point is accepted and the candidate remains unpromoted
