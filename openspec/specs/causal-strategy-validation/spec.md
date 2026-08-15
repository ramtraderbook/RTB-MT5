# Causal Strategy Validation Specification

## Purpose

Prove that decisive strategy evidence uses only information available at each simulated decision.

## Requirements

### Requirement: Deterministic Causality Checks

Before decisive evaluation, the system MUST validate indicator warm-up, lookahead, multi-timeframe alignment, and timestamp availability using deterministic rules. A violation MUST reject the candidate; insufficient evidence or validator failure MUST remain `INCONCLUSIVE` without spending OOS.

#### Scenario: Future value influences a signal

- GIVEN a strategy reads a value unavailable at the decision timestamp
- WHEN causality validation runs
- THEN the candidate is rejected with the violated rule and timestamp

#### Scenario: Evidence cannot be established

- GIVEN required warm-up or timeframe metadata is unavailable
- WHEN causality validation runs
- THEN the result is `INCONCLUSIVE` and no decisive gate advances

### Requirement: Forward-Only Evidence

Parameter selection MUST use only training data preceding its validation window. Later validation or OOS results MUST NOT influence earlier selection.

#### Scenario: Selection requests future metrics

- GIVEN a selection step references its validation window or later data
- WHEN the evaluation plan is validated
- THEN execution is refused before any trial starts

