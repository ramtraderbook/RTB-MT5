# Delta for Monte-Carlo Robustness

## ADDED Requirements

### Requirement: Monte-Carlo Gate Verifies Aggregates Against a Deterministic Re-run

The Monte-Carlo gate MUST accept `series: PnLSeries` and `config: MonteCarloConfig` alongside the caller-supplied `MonteCarloResult`, and MUST obtain ground truth by re-running `run_monte_carlo(series, config)` with the SAME seed carried in `config` — so the re-run is byte-identical to an honest engine invocation, per the `monte-carlo-robustness` full-determinism-from-seed contract. This check is a pure guard that runs BEFORE any state mutation, alongside the existing evidence-binding/confinement guards. The gate MUST NOT gate on the supplied result's self-reported aggregate fields (`dd_p90`, `risk_of_ruin`, or any other statistic) alone; it MUST reject with a typed `CampaignError` on ANY mismatch between the supplied `MonteCarloResult` and the re-run result, using exact equality (no tolerance), since the recompute is deterministic and therefore byte-identical.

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

#### Scenario: Existing structural guards remain unaffected
- GIVEN the new `series`/`config`-driven re-run guard is added
- WHEN ownership, open-transaction, and other existing Monte-Carlo gate guards are exercised
- THEN they behave exactly as before — the new guard is additive, not a replacement
