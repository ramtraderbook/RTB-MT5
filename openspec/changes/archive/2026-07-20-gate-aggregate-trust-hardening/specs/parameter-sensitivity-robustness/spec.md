# Delta for Parameter-Sensitivity Robustness

## ADDED Requirements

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
