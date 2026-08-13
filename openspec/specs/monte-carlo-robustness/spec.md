# Monte-Carlo Robustness Specification

## Purpose

Deterministic Monte-Carlo simulation engine over a candidate's already-stored per-deal trade sequence (Phase 3 `rtb.analytics`/`rtb.storage`). Distinguishes robust from fragile candidates by resampling the produced trade sequence — never by launching new MT5 runs. Computes distributional statistics only; applying a pass/fail criterion is the consumer's responsibility (see `campaign-state-machine`).

## Requirements

### Requirement: Full Determinism From Seed, Deals, and Config
The engine MUST use a single seeded `numpy.random.Generator(PCG64(seed))` for all randomness, stable sort keys, and a fixed output key order. It MUST NOT use unseeded RNG or wall-clock-derived values anywhere in the computation path. Given the same per-deal trade sequence, seed, and config, the engine MUST produce a byte-identical `MonteCarloResult`.

#### Scenario: Byte-identical replay
- GIVEN a stored per-deal trade sequence, a seed, and a config
- WHEN the engine runs twice (same or different process) with identical inputs
- THEN both runs produce byte-identical serialized `MonteCarloResult` JSON

#### Scenario: Different seed changes the outcome
- GIVEN the same deals and config but two different seeds
- WHEN both runs execute
- THEN the resulting percentile statistics differ, confirming randomness is seed-driven and not degenerate/fixed

### Requirement: Fail-Closed on Degraded or Insufficient Deal Input
The engine MUST reject unusable input with a typed error instead of computing a result.

#### Scenario: Unpairable deals rejected
- GIVEN a per-deal sequence flagged `pairing_ok=False` by Phase 3 `deal-analytics`
- WHEN Monte-Carlo simulation is requested
- THEN the engine raises a typed error and produces no `MonteCarloResult`

#### Scenario: Empty or insufficient deals rejected
- GIVEN zero deals or fewer than the minimum required trade count
- WHEN simulation is requested
- THEN the engine fails closed with a typed error, never a partial or garbage result

### Requirement: Four Resampling Methods With Defined Semantics
The engine MUST implement random reorder (permutation preserving the exact multiset of trade P&L values), bootstrap resample-with-replacement (same simulated length, trades may repeat), random trade dropout (reduces simulated trade count per a configured dropout rate), and additive cost/slippage perturbation (configurable account-currency amount per trade, applied BEFORE reordering/resampling/dropout).

#### Scenario: Reorder preserves the trade multiset
- GIVEN N deals with known P&L values
- WHEN a reorder simulation runs
- THEN the simulated sequence contains exactly the same N P&L values in permuted order, sum unchanged

#### Scenario: Dropout reduces trade count
- GIVEN N deals and a configured dropout rate greater than zero
- WHEN a dropout simulation runs
- THEN the simulated trade count is strictly less than N, consistent with the configured rate

#### Scenario: Bootstrap allows repeated trades
- GIVEN N deals
- WHEN a bootstrap simulation runs
- THEN the simulated sequence has length N and may contain the same original trade more than once

#### Scenario: Cost perturbation applied before reordering
- GIVEN a configured additive cost per trade
- WHEN any simulation method runs
- THEN the cost is subtracted from each trade's P&L before permutation, resampling, or dropout is applied

### Requirement: MonteCarloResult Output Contract
The result MUST include max-drawdown percentiles (p50/p80/p90/p95), profit percentiles (p10/p50/p90), longest-losing-streak distribution, risk of ruin (probability of breaching the configured ruin threshold), expectancy confidence interval, and probability of ending negative. It MUST be JSON-serializable with a fixed key order.

#### Scenario: Full statistic set produced
- GIVEN a valid deal sequence, seed, and config with `n_simulations=1000`
- WHEN the engine runs
- THEN the returned `MonteCarloResult` contains all listed statistics and serializes to JSON without error

### Requirement: Configurable Ruin Threshold
The ruin threshold MUST be configurable per run; the DEFAULT is a percentage of starting balance. Risk of ruin is the fraction of simulations whose minimum equity breaches the threshold.

#### Scenario: Default ruin threshold applied
- GIVEN no explicit ruin threshold in config
- WHEN the engine runs
- THEN it uses the default percentage-of-starting-balance threshold to compute risk of ruin

#### Scenario: Explicit ruin threshold overrides default
- GIVEN a config with an explicit ruin threshold
- WHEN the engine runs
- THEN risk of ruin is computed against the explicit threshold, not the default

### Requirement: Input Limited to Stored Deals, No New MT5 Execution
The engine MUST NOT launch any MT5 process or run. It only consumes already-persisted per-deal sequences from Phase 3 storage/analytics.

#### Scenario: No MT5 launch
- GIVEN a Monte-Carlo simulation request
- WHEN the engine executes
- THEN no MT5 terminal or process is started; all input comes from stored deals

### Requirement: Monte-Carlo Gate Verifies Aggregates Against a Deterministic Re-run

The Monte-Carlo gate MUST accept `series: PnLSeries` and `config: MonteCarloConfig` alongside the caller-supplied `MonteCarloResult`, and MUST obtain ground truth by re-running `run_monte_carlo(series, config)` with the SAME seed carried in `config` — so the re-run is byte-identical to an honest engine invocation, per the `monte-carlo-robustness` full-determinism-from-seed contract. This check is a pure guard that runs BEFORE any state mutation, alongside the existing evidence-binding/confinement guards. The gate MUST NOT gate on the supplied result's self-reported aggregate fields (`dd_p90`, `risk_of_ruin`, or any other statistic) alone; it MUST reject with a typed `CampaignError` on ANY mismatch between the supplied `MonteCarloResult` and the re-run result, using exact equality (no tolerance), since the recompute is deterministic and therefore byte-identical. The gate MUST then perform, inside exactly ONE `with transaction(conn):` block and in this order, the `monte_carlo_results` insert FIRST, then the candidate-state UPDATE (a plain `UPDATE` so the migration-002 OOS-lock trigger and the migration-008 evidence-required trigger both still fire), then `transition_log` append(s); a mid-write failure MUST roll back all of it, leaving the candidate at its prior state with no orphaned rows, and a retried call MUST be safe.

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

### Requirement: Original simulation emits visualization evidence

The engine MUST derive bounded percentile and representative realized-balance curves from the same seeded matrix as aggregates, without changing resampling, gates, thresholds, or verdicts.

Visualization runs MUST persist 20–25 representative paths and MUST reject fewer than 20 configured simulations before allocating the simulation matrix. Aggregate-only runs remain compatible with smaller simulation counts.

#### Scenario: Aggregate behavior is preserved

- GIVEN a seeded evaluation with aggregate outputs
- WHEN visualization evidence is enabled
- THEN aggregates and verdict are unchanged and the artifact precedes matrix disposal
