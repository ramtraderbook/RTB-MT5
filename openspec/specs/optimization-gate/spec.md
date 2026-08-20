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

For staged professional optimization, screening, shortlist promotion, and exact Model 4 reevaluation MUST constitute one logical optimization pass. The gate MUST refuse a second successful logical pass when `usage.optimization_passes >= limits.max_optimization_passes`, increment the counter exactly once only after the complete staged result passes, and MUST NOT count its internal stages separately. Legacy pass counting MUST remain unchanged.

(Previously: each accepted grid result incremented the pass counter without staged internal phases.)

#### Scenario: Pass limit reached refuses the write
- GIVEN logical optimization passes equal the configured maximum
- WHEN another staged result is evaluated
- THEN no stage dispatches, no evidence row is written, and the candidate is unchanged

#### Scenario: Passing write increments the counter
- GIVEN screening, promotion, and Model 4 reevaluation are complete
- WHEN the gate commits the winner
- THEN `optimization_passes` increments by exactly one

### Requirement: Gate Recomputes Ground Truth From Raw Per-Point Results

For a staged plan, the gate MUST recompute screening completeness, the frozen shortlist, and exact shortlist membership before accepting every Model 4 reevaluation. It MUST select the winner solely from complete authenticated Model 4 metrics using the frozen decisive objective and tie-breaks; Model 1 score or order MUST NOT decide the winner. Legacy results MUST retain their trusted-config full-grid recomputation.

(Previously: the gate recomputed one full-grid winner without separate screening and decisive stages.)

#### Scenario: Model 1 leader loses under ticks
- GIVEN another shortlisted point has the best Model 4 objective
- WHEN the gate recomputes selection
- THEN that Model 4 winner becomes canonical

#### Scenario: Inflated self-reported best is rejected
- GIVEN supplied selection differs from recomputed Model 4 ground truth
- WHEN the gate evaluates
- THEN it refuses without transition or evidence write

#### Scenario: Shortlist reevaluation is incomplete
- GIVEN any frozen shortlist member lacks a resolved Model 4 outcome
- WHEN the gate evaluates
- THEN the result is `INCONCLUSIVE` and no winner is accepted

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

Every screening and decisive parameter attempt MUST persist canonical stage, parameters, window, metrics/status, receipt, ordinal, retry lineage, and search-cost charge before promotion or selection. Validation-only executions MUST persist separately and MUST NOT be misclassified as selection trials. The gate MUST fail closed on missing, duplicate, non-finite, foreign-profile, or ambiguous evidence.

(Previously: every evaluated point required one decisive-style record without staged fidelity or separate validation reporting.)

#### Scenario: Complete search evidence
- GIVEN all planned screening and shortlisted decisive attempts are resolved
- WHEN the gate selects
- THEN shortlist and winner reproduce from write-once evidence

#### Scenario: Trial evidence is incomplete
- GIVEN a dispatch is missing, duplicated, ambiguous, or unauthenticated
- WHEN the gate evaluates
- THEN no winner is accepted and every known dispatch remains visible
