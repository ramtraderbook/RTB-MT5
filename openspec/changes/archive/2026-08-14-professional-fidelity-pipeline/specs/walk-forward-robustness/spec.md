# Delta for Walk-Forward Robustness

## ADDED Requirements

### Requirement: True Rolling or Anchored Walk-Forward Optimization

The system MUST support campaign-pinned rolling or anchored windows. For each fold it MUST optimize on training data, freeze the selected parameters, evaluate only the immediately following validation window, and advance without later evidence influencing earlier selection. Approval metrics MUST stitch only forward validation returns.

#### Scenario: Anchored forward chain

- GIVEN an anchored configuration with sufficient windows
- WHEN walk-forward optimization runs
- THEN each training window expands, each selection freezes, and only its next validation contributes to forward metrics

#### Scenario: Future-informed selection

- GIVEN a fold attempts to select parameters using its validation or a later window
- WHEN the plan is validated
- THEN execution fails closed before that fold runs

### Requirement: Legacy Stability Evidence Is Explicit

Existing disjoint in-sample fold evidence MUST be labelled `temporal_stability` and MUST NOT satisfy the true walk-forward approval requirement.

#### Scenario: Legacy passing row

- GIVEN a candidate has only legacy disjoint-fold evidence
- WHEN professional approval is evaluated
- THEN walk-forward evidence is reported unavailable and approval is blocked

