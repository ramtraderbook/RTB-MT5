# Delta for Walk-Forward Robustness

## MODIFIED Requirements

### Requirement: True Rolling or Anchored Walk-Forward Optimization

The production driver MUST support campaign-pinned rolling or anchored windows. For each fold it MUST dispatch and persist every training trial, account for total search cost, select using training evidence only, durably freeze parameters, and evaluate only the immediately following validation window. Approval metrics MUST stitch only attested forward-validation returns. A partial fold MUST be resumable by verified attempt identity without repeating completed trials or validation.

(Previously: true train-select-freeze-forward behavior was required without production adapters, complete trial accounting, or crash-resume semantics.)

#### Scenario: Anchored forward chain
- GIVEN an anchored configuration with sufficient windows
- WHEN walk-forward optimization runs
- THEN each training window expands, selection freezes, and only its next validation contributes to forward metrics

#### Scenario: Future-informed selection
- GIVEN a fold attempts to select parameters using validation or later evidence
- WHEN the plan is validated
- THEN execution fails closed before that fold runs

#### Scenario: Crash after selection freeze
- GIVEN training trials and frozen selection committed before a crash
- WHEN that fold resumes
- THEN the same selection is reused and only unfinished forward validation may run

#### Scenario: Trial history is incomplete
- GIVEN any dispatched fold trial lacks a durable outcome or search-cost charge
- WHEN professional walk-forward evidence is evaluated
- THEN it is `INCONCLUSIVE` and cannot satisfy approval

### Requirement: Legacy Stability Evidence Is Explicit

Existing disjoint in-sample fold evidence MUST be labelled `temporal_stability` and MUST NOT satisfy true walk-forward approval or be merged into stitched forward metrics.

(Previously: legacy evidence was excluded from approval without explicitly prohibiting metric merging.)

#### Scenario: Legacy passing row
- GIVEN a candidate has only legacy disjoint-fold evidence
- WHEN professional approval is evaluated
- THEN true walk-forward is unavailable and approval is blocked
