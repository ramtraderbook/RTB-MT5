# Delta for Campaign State Machine

## MODIFIED Requirements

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
