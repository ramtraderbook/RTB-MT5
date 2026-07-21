# Campaign State Machine Specification

## Purpose

Deterministic state machine governing candidate-strategy progression inside a campaign, from idea to demo-approval or rejection. Transitions are table-driven and fail closed. Robustness-gate states (walk-forward, sensitivity, Monte Carlo) are modeled as occupiable states only — their evaluators are Phase 5 and out of scope here. Execution of any backtest/optimization step reuses Phase 2 `rtb.tester`; this capability never re-implements execution.

## State Definitions

**Candidate States** (12 total):
- `IDEA` → `GENERATED` → `COMPILED` → `SMOKE_TEST_PASSED` → `BACKTESTED` → `OPTIMIZED` → `OUT_OF_SAMPLE_PASSED` → `WALK_FORWARD_PASSED` → `SENSITIVITY_PASSED` → `MONTE_CARLO_PASSED` → `APPROVED_FOR_DEMO` (terminal success)
- `CANDIDATE_REJECTED` (terminal, per-candidate, non-campaign-ending)

**Campaign States** (3 total, persisted):
- `ACTIVE` (candidate generation permitted)
- `CAMPAIGN_REJECTED` (terminal, generation permanently closed)
- `COMPLETED` (terminal success, one candidate approved)

**OOS Closure Indicator** (derived, not persisted as a state):
- A campaign is considered "OOS-closed" when an `oos_results` row exists for that campaign, regardless of campaign state (ACTIVE or CAMPAIGN_REJECTED). This derivation is more robust than a mutable flag — the row's existence is the source of truth, unambiguous, and restart-proof.

## Requirements

### Requirement: Candidate States Are Fixed and Enumerable
The system MUST recognize exactly the 12 candidate states listed above. No state outside this set may be assigned.

#### Scenario: Query returns a defined state
- GIVEN any persisted candidate
- WHEN its state is queried
- THEN the value is one of the 12 defined states, never an undefined value

### Requirement: Campaign States Mirror Aggregate Progress
Campaign state transitions reflect the aggregate progression of candidate generation and evaluation.

#### Scenario: Campaign created
- GIVEN valid campaign creation input (spec, limits, OOS window)
- WHEN the campaign is created
- THEN its state is `ACTIVE`

#### Scenario: OOS touch marks campaign as OOS-closed
- GIVEN a campaign in `ACTIVE` state
- WHEN any candidate's `OUT_OF_SAMPLE_PASSED` transition is attempted (pass or fail)
- THEN an `oos_results` row is inserted before the candidate state transition is evaluated, marking the campaign as "OOS-closed" via row existence

### Requirement: State Transitions Persist Atomically

A candidate or campaign state transition — including any associated row writes such as the OOS-closure `oos_results` insert — MUST be persisted within a single transaction (see `storage-transactions`). A failure mid-sequence MUST roll back the entire transition, leaving the prior, last-legal state intact rather than a torn/partial transition.

#### Scenario: transition failure rolls back to the prior legal state

- GIVEN a candidate in `COMPILED`
- WHEN the `SMOKE_TEST_PASSED` transition is being persisted and a failure occurs mid-sequence
- THEN the transaction rolls back and the candidate remains in `COMPILED`, not left in an undefined or partially-written state

#### Scenario: OOS-touch transition failure leaves no orphaned oos_results row

- GIVEN a campaign in `ACTIVE` with no `oos_results` row
- WHEN the `OUT_OF_SAMPLE_PASSED` transition's row writes fail partway
- THEN the transaction rolls back — no `oos_results` row exists and the campaign remains OOS-open, consistent with `oos-write-once-lock`

### Requirement: Only Table-Defined Transitions Succeed

A single transition table is the sole source of truth for legality for every edge except the write-once-locked edges below. Any transition (candidate or campaign) absent from the table, or attempted from a terminal state, MUST be rejected with an explicit error and MUST NOT mutate state. Six targets are refused by `machine.transition()` unconditionally, before any table lookup: `OUT_OF_SAMPLE_PASSED` (writable only via `record_oos_result()`), `OPTIMIZED` (writable only via the optimization gate, `optimization-gate` — including its own `OPTIMIZED -> OPTIMIZED` self-loop for multi-pass), `WALK_FORWARD_PASSED` (writable only via the walk-forward gate, `walk-forward-robustness`), `SENSITIVITY_PASSED` (writable only via the sensitivity gate, `parameter-sensitivity-robustness`), `MONTE_CARLO_PASSED` (writable only via the Monte Carlo gate, `monte-carlo-robustness`), and `APPROVED_FOR_DEMO` (writable only via the approved-package freeze gate, `approved-package-freezing`). A `target_state` of any of these six MUST raise a typed error and MUST NOT mutate state, regardless of what the transition table would otherwise permit. `OPTIMIZED` shares the same `RobustnessGateWriteOnceViolationError` family as the three robustness targets, since it is likewise gate-guarded, evidence-first, write-once-per-pass.
(Previously: `OPTIMIZED` was table-permitted and reachable via a bare `transition()` call with zero optimizer evidence — the 9b bare-stamp edge.)

#### Scenario: Legal transition succeeds
- GIVEN a candidate in `COMPILED`
- WHEN its smoke test executes and passes
- THEN it moves to `SMOKE_TEST_PASSED`

#### Scenario: Illegal skip transition rejected
- GIVEN a candidate in `GENERATED`
- WHEN a direct transition to `BACKTESTED` is requested (skipping COMPILED/SMOKE_TEST_PASSED)
- THEN the request is rejected with an explicit error and the candidate remains `GENERATED`

#### Scenario: Transition from a terminal state rejected
- GIVEN a candidate in `APPROVED_FOR_DEMO`
- WHEN any further transition is requested
- THEN it is rejected and the state is unchanged

#### Scenario: APPROVED_FOR_DEMO refused via bare transition()
- GIVEN a candidate in `MONTE_CARLO_PASSED`
- WHEN `machine.transition()` is called directly with `target_state=APPROVED_FOR_DEMO`, bypassing the freeze gate
- THEN it raises a typed error before any table lookup, no state or `transition_log` row is written, and the candidate remains `MONTE_CARLO_PASSED`

#### Scenario: Robustness PASSED targets refused via bare transition()
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED`, `WALK_FORWARD_PASSED`, or `SENSITIVITY_PASSED` respectively
- WHEN `machine.transition()` is called directly with `target_state` set to `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`, or `MONTE_CARLO_PASSED` (matching each prior state), bypassing the corresponding gate
- THEN it raises `RobustnessGateWriteOnceViolationError` before any table lookup, no state or `transition_log` row is written, and the candidate remains at its prior state

#### Scenario: OPTIMIZED refused via bare transition(), including the self-loop
- GIVEN a candidate in `BACKTESTED`, or already in `OPTIMIZED` seeking a second pass
- WHEN `machine.transition()` is called directly with `target_state=OPTIMIZED`, bypassing `evaluate_optimization_gate()`
- THEN it raises `RobustnessGateWriteOnceViolationError` before any table lookup, no state or `transition_log` row is written, and the candidate remains at its prior state

### Requirement: Pre-OOS Failures Are Per-Candidate; Post-OOS-Touch Failures Reject the Campaign
Failure at `GENERATED`/`COMPILED`/`SMOKE_TEST_PASSED`/`BACKTESTED`/`OPTIMIZED` moves only the candidate to `CANDIDATE_REJECTED`; the campaign stays `ACTIVE` and MAY generate further candidates within limits. Failure at `OUT_OF_SAMPLE_PASSED` or any later state moves the candidate to `CANDIDATE_REJECTED` AND the campaign to `CAMPAIGN_REJECTED`, because generation is closed once the OOS is touched (see `oos-write-once-lock`).

#### Scenario: Pre-OOS failure keeps campaign active
- GIVEN a candidate fails its smoke test
- WHEN the failure is recorded
- THEN the candidate moves to `CANDIDATE_REJECTED`, the campaign stays `ACTIVE`, and a new candidate may be generated (limits permitting)

#### Scenario: OOS failure rejects candidate and campaign together
- GIVEN the selected candidate fails the locked-OOS evaluation
- WHEN the failure is recorded
- THEN an `oos_results` row is written, the candidate moves to `CANDIDATE_REJECTED`, the campaign moves to `CAMPAIGN_REJECTED`, and no further transitions succeed for that campaign

#### Scenario: Post-OOS robustness-gate failure rejects the campaign
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` fails walk-forward, sensitivity, or Monte Carlo evaluation
- WHEN the failure is recorded
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED` (no fallback candidate exists, since generation is closed)

### Requirement: Monte Carlo, Walk-Forward, and Sensitivity Gates Apply Configurable Pass Criteria

`WALK_FORWARD_PASSED` continues to require a computed fold-results object (produced by `walk-forward-robustness`) and a configurable per-campaign pass criterion, `(fold_results) -> passed`, with a documented default; a criterion failure routes through the existing post-OOS rejection rule (candidate `CANDIDATE_REJECTED` + campaign `CAMPAIGN_REJECTED`). `SENSITIVITY_PASSED` now also requires a computed grid-results object (produced by `parameter-sensitivity-robustness`: per-point backtest metrics over a deterministic OAT perturbation grid built from a config-declared perturbation spec around the candidate's optimum) and its own configurable per-campaign pass criterion, `(grid_results) -> passed`, with a documented default targeting the isolated-peak (overfit) failure mode; a criterion failure routes through the same existing post-OOS rejection rule. `MONTE_CARLO_PASSED` continues to require a `MonteCarloResult` (produced by `monte-carlo-robustness`) and its own configurable per-campaign pass criterion; DEFAULT: real observed max-drawdown ≤ the `MonteCarloResult` p90 drawdown envelope (optionally also a risk-of-ruin ceiling). All three robustness engines only compute their respective result objects; each capability's own gate adapter applies the criterion and drives its edge directly — `OUT_OF_SAMPLE_PASSED -> {WALK_FORWARD_PASSED, CANDIDATE_REJECTED}` for walk-forward, `WALK_FORWARD_PASSED -> {SENSITIVITY_PASSED, CANDIDATE_REJECTED}` for sensitivity, `SENSITIVITY_PASSED -> {MONTE_CARLO_PASSED, CANDIDATE_REJECTED}` for Monte Carlo — without introducing any new state or transition edge. The terminal `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` edge — the last occupiable-only edge in the state machine — now also has a required gate: the approved-package freeze gate (`approved-package-freezing`), which is evidence-completeness-gated (all four upstream evidence rows present and `passed=1`) rather than statistically-criterion-gated, and is the sole path onto `APPROVED_FOR_DEMO`; a missing-evidence failure raises a typed error and leaves the candidate at `MONTE_CARLO_PASSED` — unlike the three statistical gates above, it does NOT reject the campaign.
(Previously: Monte Carlo and walk-forward had evaluators; `SENSITIVITY_PASSED` remained occupiable-only with no evaluation logic.)
(Previously: the `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` edge was a bare, unevaluated state flip — reachable via `transition()` with zero freeze evidence.)

#### Scenario: Walk-forward gate passes under the default criterion
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` with computed fold results and no campaign-specific criterion override
- WHEN the `WALK_FORWARD_PASSED` transition is evaluated
- THEN the gate applies the documented default stability criterion, and the candidate moves to `WALK_FORWARD_PASSED` only if the fold results pass it

#### Scenario: Walk-forward gate fails and rejects the campaign
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` whose fold results fail the configured stability criterion
- WHEN the `WALK_FORWARD_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: Walk-forward criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured pass criteria evaluating equivalent fold results
- WHEN each gate evaluates its own candidate
- THEN each applies only its own campaign's configured criterion, and repeated evaluation of the same fold results yields the same pass/fail outcome

#### Scenario: Sensitivity gate passes under the default criterion
- GIVEN a candidate in `WALK_FORWARD_PASSED` with computed grid results and no campaign-specific criterion override
- WHEN the `SENSITIVITY_PASSED` transition is evaluated
- THEN the gate applies the documented default isolated-peak-targeting stability criterion, and the candidate moves to `SENSITIVITY_PASSED` only if the grid results pass it

#### Scenario: Sensitivity gate fails and rejects the campaign
- GIVEN a candidate in `WALK_FORWARD_PASSED` whose grid results fail the configured stability criterion (isolated-peak overfit detected)
- WHEN the `SENSITIVITY_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: Sensitivity criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured pass criteria evaluating equivalent grid results
- WHEN each gate evaluates its own candidate
- THEN each applies only its own campaign's configured criterion, and repeated evaluation of the same grid results yields the same pass/fail outcome

#### Scenario: Monte Carlo gate passes under the default criterion (unchanged)
- GIVEN a candidate in `SENSITIVITY_PASSED` with a computed `MonteCarloResult` and no campaign-specific criterion override
- WHEN the `MONTE_CARLO_PASSED` transition is evaluated
- THEN the gate compares the candidate's real observed max-drawdown to the `MonteCarloResult` p90 drawdown, and the candidate moves to `MONTE_CARLO_PASSED` only if real max-DD is less than or equal to p90 DD

#### Scenario: Monte Carlo gate fails and rejects the campaign (unchanged)
- GIVEN a candidate in `SENSITIVITY_PASSED` whose real max-drawdown exceeds the `MonteCarloResult` p90 drawdown envelope, or whose risk of ruin exceeds a configured ceiling
- WHEN the `MONTE_CARLO_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: APPROVED_FOR_DEMO gate requires evidence completeness, not a statistical criterion
- GIVEN a candidate in `MONTE_CARLO_PASSED` with all four gate-evidence rows present and `passed=1`
- WHEN the freeze gate evaluates the `APPROVED_FOR_DEMO` transition
- THEN it advances the candidate to `APPROVED_FOR_DEMO` and writes the approved package, without applying any numeric drawdown/stability criterion

#### Scenario: Missing freeze evidence fails closed without rejecting the campaign
- GIVEN a candidate in `MONTE_CARLO_PASSED` missing one of the four required evidence rows
- WHEN the freeze gate evaluates the `APPROVED_FOR_DEMO` transition
- THEN it raises a typed error, the candidate remains `MONTE_CARLO_PASSED`, the campaign is NOT rejected, and no `approved_packages` row is written

#### Scenario: OOS-lock and state-binding semantics preserved (updated)
- GIVEN OOS write-once lock/state-binding invariants, WHEN the walk-forward, sensitivity, Monte Carlo, or approved-package freeze gate is evaluated for a candidate, THEN no new states/edges are introduced, none of the four gates writes/re-writes an oos_results row, OOS-lock/state-binding enforcement is unaffected

### Requirement: Execution Reuses Phase 2 Tester
Any transition requiring a backtest or optimization run MUST invoke `rtb.tester` (Phase 2). This capability MUST NOT implement a second execution engine.

#### Scenario: Backtest transition uses rtb.tester
- GIVEN a candidate in `SMOKE_TEST_PASSED`
- WHEN the `BACKTESTED` transition is triggered
- THEN `rtb.tester.report.BacktestReport` is the sole execution/result source

### Requirement: RAISE Messages Are Single String Literals

A standing structural test MUST scan `backend/src/rtb/storage/schema.py` and assert that no `RAISE(` call contains a `||` string-concatenation operator, since SQLite versions below 3.47 do not accept a concatenation expression as `RAISE()`'s message argument. Every `RAISE(...)` message in the schema, including migration 008's new triggers, MUST be a single string literal.

#### Scenario: Lint scan passes with zero violations
- GIVEN the current `schema.py` source, including migration 008's new triggers
- WHEN the RAISE-lint test scans every `RAISE(` occurrence for `||`
- THEN it finds zero violations and the test passes

### Requirement: Migration 008 Is Additive and Forward-Only

Migration 008 (`user_version` 7→8) MUST add only new triggers — the robustness-chain UPDATE/INSERT guards — with no new tables or columns. Migrations 001-007 MUST remain byte-identical (007 golden-pinned).

#### Scenario: Migration applied on top of migration 007
- GIVEN the migration-007 schema is present
- WHEN migration 008 runs
- THEN `user_version` becomes 8, the new triggers exist, and all prior tables, columns, and rows are unchanged
