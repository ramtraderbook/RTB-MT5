# Delta for Campaign State Machine

## MODIFIED Requirements

### Requirement: Monte Carlo, Walk-Forward, and Sensitivity Gates Apply Configurable Pass Criteria

`WALK_FORWARD_PASSED` continues to require a computed fold-results object (produced by `walk-forward-robustness`) and a configurable per-campaign pass criterion, `(fold_results) -> passed`, with a documented default; a criterion failure routes through the existing post-OOS rejection rule (candidate `CANDIDATE_REJECTED` + campaign `CAMPAIGN_REJECTED`). `SENSITIVITY_PASSED` now also requires a computed grid-results object (produced by `parameter-sensitivity-robustness`: per-point backtest metrics over a deterministic OAT perturbation grid built from a config-declared perturbation spec around the candidate's optimum) and its own configurable per-campaign pass criterion, `(grid_results) -> passed`, with a documented default targeting the isolated-peak (overfit) failure mode; a criterion failure routes through the same existing post-OOS rejection rule. `MONTE_CARLO_PASSED` continues to require a `MonteCarloResult` (produced by `monte-carlo-robustness`) and its own configurable per-campaign pass criterion; DEFAULT: real observed max-drawdown ≤ the `MonteCarloResult` p90 drawdown envelope (optionally also a risk-of-ruin ceiling). All three robustness engines only compute their respective result objects; each capability's own gate adapter applies the criterion and drives its edge directly — `OUT_OF_SAMPLE_PASSED -> {WALK_FORWARD_PASSED, CANDIDATE_REJECTED}` for walk-forward, `WALK_FORWARD_PASSED -> {SENSITIVITY_PASSED, CANDIDATE_REJECTED}` for sensitivity, `SENSITIVITY_PASSED -> {MONTE_CARLO_PASSED, CANDIDATE_REJECTED}` for Monte Carlo — without introducing any new state or transition edge. This is the last occupiable-only edge in the state machine to gain an evaluator; every post-OOS gate now enforces a pass criterion before advancing.
(Previously: Monte Carlo and walk-forward had evaluators; `SENSITIVITY_PASSED` remained occupiable-only with no evaluation logic.)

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

#### Scenario: OOS-lock and state-binding semantics preserved
- GIVEN the OOS write-once lock and state-binding invariants from Phase 4/4b
- WHEN the walk-forward gate, the sensitivity gate, or the Monte Carlo gate is evaluated for a candidate
- THEN no new states or transition edges are introduced, none of the three gates writes or re-writes an `oos_results` row, and OOS-lock/state-binding enforcement (write-once `oos_results`, immutability post-evaluation) is unaffected
