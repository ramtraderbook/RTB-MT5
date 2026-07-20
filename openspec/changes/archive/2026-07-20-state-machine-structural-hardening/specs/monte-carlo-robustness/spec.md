# Delta for Monte-Carlo Robustness

## MODIFIED Requirements

### Requirement: Monte-Carlo Gate Verifies Aggregates Against a Deterministic Re-run

The Monte-Carlo gate MUST accept `series: PnLSeries` and `config: MonteCarloConfig` alongside the caller-supplied `MonteCarloResult`, and MUST obtain ground truth by re-running `run_monte_carlo(series, config)` with the SAME seed carried in `config` — so the re-run is byte-identical to an honest engine invocation, per the `monte-carlo-robustness` full-determinism-from-seed contract. This check is a pure guard that runs BEFORE any state mutation, alongside the existing evidence-binding/confinement guards. The gate MUST NOT gate on the supplied result's self-reported aggregate fields (`dd_p90`, `risk_of_ruin`, or any other statistic) alone; it MUST reject with a typed `CampaignError` on ANY mismatch between the supplied `MonteCarloResult` and the re-run result, using exact equality (no tolerance), since the recompute is deterministic and therefore byte-identical. The gate MUST then perform, inside exactly ONE `with transaction(conn):` block and in this order, the `monte_carlo_results` insert FIRST, then the candidate-state UPDATE (a plain `UPDATE` so the migration-002 OOS-lock trigger and the migration-008 evidence-required trigger both still fire), then `transition_log` append(s); a mid-write failure MUST roll back all of it, leaving the candidate at its prior state with no orphaned rows, and a retried call MUST be safe.
(Previously: the candidate-state UPDATE and `transition_log` append preceded the `monte_carlo_results` insert within the same transaction.)

#### Scenario: Honest result matches the re-run and proceeds
- GIVEN a `MonteCarloResult` produced by `run_monte_carlo(series, config)` with the campaign's stored `series` and `config`
- WHEN the Monte-Carlo gate evaluates the candidate
- THEN the re-run result equals the supplied result exactly, and the gate proceeds to normal pass/fail evaluation with no false-reject

#### Scenario: Tampered dd_p90 is rejected before any mutation
- GIVEN a `MonteCarloResult` whose `dd_p90` has been hand-set to a value the honest re-run of `series`/`config` does not produce
- WHEN the Monte-Carlo gate evaluates the candidate
- THEN it raises a typed `CampaignError`, the candidate is NOT transitioned, no evidence row is written, and no other field is mutated

#### Scenario: Aggregate-consistency check runs before the transaction
- GIVEN a candidate that would otherwise pass evidence-binding and confinement guards
- WHEN the aggregate-consistency guard runs
- THEN it executes and completes (pass or raise) entirely outside and before the gate's `with transaction(conn):` block, so a rejection touches no database state

#### Scenario: Mid-write failure rolls back completely and retry succeeds
- GIVEN the `monte_carlo_results` insert succeeded but the candidate-state UPDATE or `transition_log` append fails before commit
- WHEN the transaction rolls back
- THEN the candidate remains `SENSITIVITY_PASSED`, no `monte_carlo_results` row exists (the earlier insert is rolled back with the rest), and re-invoking the gate with the same inputs succeeds and produces exactly one evidence row

#### Scenario: A passed evaluation reaches MONTE_CARLO_PASSED with exactly one evidence row
- GIVEN a candidate in `SENSITIVITY_PASSED` whose real max-drawdown satisfies the configured criterion against the re-run result
- WHEN the gate completes its transaction
- THEN exactly one `monte_carlo_results` row exists (inserted before the UPDATE) and the candidate is `MONTE_CARLO_PASSED`

#### Scenario: A failed evaluation reaches CANDIDATE_REJECTED with its evidence row
- GIVEN a candidate in `SENSITIVITY_PASSED` whose real max-drawdown fails the configured criterion against the re-run result
- WHEN the gate completes its transaction
- THEN exactly one `monte_carlo_results` row exists with `passed=0` (inserted before the UPDATE), the candidate is `CANDIDATE_REJECTED`, and the campaign is `CAMPAIGN_REJECTED`

#### Scenario: Migration-002 OOS-lock trigger still fires on the candidate UPDATE
- GIVEN the gate's plain `UPDATE candidates SET state = 'MONTE_CARLO_PASSED'` (or `CANDIDATE_REJECTED`)
- WHEN that statement executes inside the gate's transaction, after the evidence insert
- THEN the existing migration-002 OOS-lock trigger evaluates exactly as it does for any other candidate state UPDATE

#### Scenario: Existing structural guards remain unaffected
- GIVEN the reordered insert-before-update transaction
- WHEN ownership, open-transaction, and other existing Monte-Carlo gate guards are exercised
- THEN they behave exactly as before — the reordering is additive, not a replacement

## ADDED Requirements

### Requirement: MONTE_CARLO_PASSED Is Structurally Locked to Passing Evidence

Reaching `MONTE_CARLO_PASSED` MUST be structurally impossible without a corresponding `passed=1` `monte_carlo_results` row — enforced by a migration-008 `BEFORE UPDATE` trigger on `candidates` (mirroring the migration-002 OOS lock and the migration-007 approved-package lock), NOT merely by `transition()`'s refusal and the gate's own insert-before-update ordering. Conversely, inserting a `monte_carlo_results` row MUST be structurally impossible unless the candidate is in `SENSITIVITY_PASSED` at insert time — enforced by a migration-008 `BEFORE INSERT` trigger on `monte_carlo_results` (mirroring migration-003's `oos_results` INSERT-origin guard). Together the two triggers close both forge directions.

#### Scenario: Raw UPDATE to MONTE_CARLO_PASSED without evidence is refused
- GIVEN a candidate in `SENSITIVITY_PASSED` with no `monte_carlo_results` row
- WHEN a raw `UPDATE candidates SET state = 'MONTE_CARLO_PASSED'` is issued directly, bypassing the gate
- THEN the migration-008 trigger raises, the statement fails, and the candidate remains `SENSITIVITY_PASSED`

#### Scenario: Raw INSERT of evidence for a candidate not in the prior state is refused
- GIVEN a candidate NOT in `SENSITIVITY_PASSED`
- WHEN a raw `INSERT INTO monte_carlo_results` references that candidate
- THEN the migration-008 INSERT trigger raises, the statement fails, and no row is written

#### Scenario: The legitimate gate path satisfies both triggers
- GIVEN a candidate in `SENSITIVITY_PASSED` evaluated through the Monte-Carlo gate
- WHEN the gate's transaction runs (evidence insert, then candidate UPDATE)
- THEN the INSERT trigger finds the candidate in the correct prior state, the UPDATE trigger finds the required passed evidence row, and the candidate reaches `MONTE_CARLO_PASSED`
