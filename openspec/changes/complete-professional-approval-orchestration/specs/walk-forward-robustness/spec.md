# Delta for Walk-Forward Robustness

## MODIFIED Requirements

### Requirement: True Rolling or Anchored Walk-Forward Optimization

The production driver MUST persist and freeze a campaign-pinned rolling or anchored plan before trials. Each fold MUST dispatch and persist every attested training trial, charge total search cost, select from training only, durably freeze parameters, and evaluate only its next validation window. Every attempt MUST bind plan/fold, source/code, attestation plan, both profile hashes, parameters, dataset, period, and window. Approval MUST stitch only independently validated forward returns. Resume MUST reuse verified committed attempts, MUST NOT redispatch claimed-uncommitted work without explicit recovery, and MUST NOT repeat validation.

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

#### Scenario: Fold evidence is echoed or foreign
- GIVEN a trial or validation relies on request/profile/snapshot echo or mismatched binding
- WHEN the fold is verified
- THEN it is `INCONCLUSIVE` and no OOS look is spent

#### Scenario: Crash leaves a claimed validation
- GIVEN validation is claimed but uncommitted after a crash
- WHEN the pipeline resumes
- THEN redispatch is refused until explicit ownership-safe recovery

### Requirement: Legacy Stability Evidence Is Explicit

Existing disjoint in-sample fold evidence MUST be labelled `temporal_stability` and MUST NOT satisfy true walk-forward approval or be merged into stitched forward metrics.

(Previously: legacy evidence was excluded from approval without explicitly prohibiting metric merging.)

#### Scenario: Legacy passing row
- GIVEN a candidate has only legacy disjoint-fold evidence
- WHEN professional approval is evaluated
- THEN true walk-forward is unavailable and approval is blocked
