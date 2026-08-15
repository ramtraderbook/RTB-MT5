# Delta for OOS Write-Once Lock

## ADDED Requirements

### Requirement: Statistical OOS Promotion Is Fail-Closed

An OOS pass MUST require campaign-pinned thresholds for minimum trades, cost-stressed net expectancy, drawdown, profit concentration, subperiod/regime stability, in-sample degradation, and deflated Sharpe using total search cost. An uncomputable or insufficient metric MUST produce `INCONCLUSIVE`, not pass or economic failure.

#### Scenario: Marginal positive profit

- GIVEN OOS net profit is positive but trade count or stressed expectancy is insufficient
- WHEN the promotion rule runs
- THEN the candidate does not pass and the insufficiency is persisted

#### Scenario: Metric cannot be computed

- GIVEN required search cost or subperiod evidence is unavailable
- WHEN the promotion rule runs
- THEN the result is `INCONCLUSIVE` without fabricating a threshold pass

### Requirement: OOS Is Spent Only After Preconditions

Causality, profile conformance, dataset readiness, and all non-OOS gates that do not require OOS MUST complete before the single OOS look begins.

#### Scenario: Failed causal preflight

- GIVEN causal validation is not conclusively passing
- WHEN OOS dispatch is requested
- THEN no OOS process launches and the campaign remains open to a valid first look

