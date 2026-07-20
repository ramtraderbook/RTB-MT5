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
A single transition table is the sole source of truth for legality. Any transition (candidate or campaign) absent from the table, or attempted from a terminal state, MUST be rejected with an explicit error and MUST NOT mutate state.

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

### Requirement: Monte Carlo Gate Applies a Configurable Pass Criterion; Walk-Forward and Sensitivity Remain Occupiable-Only

`WALK_FORWARD_PASSED` and `SENSITIVITY_PASSED` remain legal occupiable states with no evaluator (deferred, out of scope). `MONTE_CARLO_PASSED` now requires a `MonteCarloResult` (produced by `monte-carlo-robustness`) and a configurable per-campaign pass criterion; DEFAULT: real observed max-drawdown ≤ the `MonteCarloResult` p90 drawdown envelope (optionally also a risk-of-ruin ceiling). The Monte-Carlo engine only computes the `MonteCarloResult`; this capability's gate adapter applies the criterion and calls the existing `transition()`. A criterion failure routes through the existing post-OOS rejection rule (candidate `CANDIDATE_REJECTED` + campaign `CAMPAIGN_REJECTED`). No new states or transition edges are introduced.
(Previously: all three robustness gates — walk-forward, sensitivity, Monte Carlo — were occupiable-only with evaluation logic entirely out of scope.)

#### Scenario: External evaluator reports a walk-forward pass (unchanged)
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED`
- WHEN a caller reports a walk-forward pass
- THEN the candidate moves to `WALK_FORWARD_PASSED`; no evaluation logic runs inside this capability

#### Scenario: Monte Carlo gate passes under the default criterion
- GIVEN a candidate in `SENSITIVITY_PASSED` with a computed `MonteCarloResult` and no campaign-specific criterion override
- WHEN the `MONTE_CARLO_PASSED` transition is evaluated
- THEN the gate compares the candidate's real observed max-drawdown to the `MonteCarloResult` p90 drawdown, and the candidate moves to `MONTE_CARLO_PASSED` only if real max-DD is less than or equal to p90 DD

#### Scenario: Monte Carlo gate fails and rejects the campaign
- GIVEN a candidate in `SENSITIVITY_PASSED` whose real max-drawdown exceeds the `MonteCarloResult` p90 drawdown envelope, or whose risk of ruin exceeds a configured ceiling
- WHEN the `MONTE_CARLO_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: Criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured pass criteria (default vs. a custom threshold) evaluating equivalent `MonteCarloResult` values
- WHEN each gate evaluates its own candidate
- THEN each applies only its own campaign's configured criterion, and repeated evaluation of the same inputs yields the same pass/fail outcome

#### Scenario: OOS-lock and state-binding semantics preserved
- GIVEN the OOS write-once lock and state-binding invariants from Phase 4/4b
- WHEN the Monte Carlo gate is evaluated for a candidate
- THEN no new states or transition edges are introduced, and OOS-lock/state-binding enforcement (write-once `oos_results`, immutability post-evaluation) is unaffected

### Requirement: Execution Reuses Phase 2 Tester
Any transition requiring a backtest or optimization run MUST invoke `rtb.tester` (Phase 2). This capability MUST NOT implement a second execution engine.

#### Scenario: Backtest transition uses rtb.tester
- GIVEN a candidate in `SMOKE_TEST_PASSED`
- WHEN the `BACKTESTED` transition is triggered
- THEN `rtb.tester.report.BacktestReport` is the sole execution/result source
