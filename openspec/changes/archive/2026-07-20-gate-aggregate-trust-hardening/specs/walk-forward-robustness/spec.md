# Delta for Walk-Forward Robustness

## ADDED Requirements

### Requirement: Walk-Forward Gate Verifies Aggregates Against a Recompute

The walk-forward gate MUST obtain ground truth by recomputing via the existing pure builder `build_walk_forward_result(result.fold_windows, result.fold_results)` — no formula reimplementation — and MUST reject with a typed `CampaignError` if the recomputed result does not equal (frozen-dataclass `==`, exact, no tolerance) the caller-supplied `WalkForwardResult`. The gate MUST NOT gate on the supplied result's self-reported aggregate fields (`profitable_fold_fraction`, `total_net_profit`, `max_fold_profit_share`) alone. This check follows the shared aggregate-consistency contract (see "Gate Pass Criteria Gate on Recomputed Ground Truth, Not Self-Reported Aggregates" below): pure, pre-transaction, no mutation on failure.

#### Scenario: Honest result matches the recompute and proceeds
- GIVEN a `WalkForwardResult` produced by `build_walk_forward_result(fold_windows, fold_results)` from genuine fold data
- WHEN the walk-forward gate evaluates the candidate
- THEN the recomputed result equals the supplied result exactly, and the gate proceeds to normal pass/fail evaluation with no false-reject

#### Scenario: Hand-set total_net_profit is rejected before any mutation
- GIVEN a `WalkForwardResult` with genuine `fold_windows`/`fold_results` but a hand-set `total_net_profit` that the builder does not produce from those folds
- WHEN the walk-forward gate evaluates the candidate
- THEN it raises a typed `CampaignError`, the candidate is NOT transitioned, and no `walk_forward_results` row is written

#### Scenario: Aggregate-consistency check runs before the transaction
- GIVEN a candidate that would otherwise pass ownership and confinement guards
- WHEN the aggregate-consistency guard runs
- THEN it executes and completes (pass or raise) entirely outside and before the gate's `with transaction(conn):` block, mutating nothing on rejection

### Requirement: Gate Pass Criteria Gate on Recomputed Ground Truth, Not Self-Reported Aggregates

Across all three robustness gates (Monte-Carlo, walk-forward, parameter-sensitivity), the aggregate-consistency check MUST be a PURE guard — no clock, no random reads, no side effects — that runs BEFORE the gate's atomic transaction, alongside the existing evidence-binding/confinement guards (`_validate_fold_confinement`, `_validate_sensitivity_evidence`). On mismatch it MUST mutate no state (no candidate-status update, no `transition_log` append, no evidence-table insert) and MUST raise a campaign-typed error, never auto-correcting or silently proceeding. Equality between the supplied result and the recomputed/re-run ground truth MUST be exact (no tolerance), because the recompute is a deterministic, byte-identical operation per each domain's own determinism contract.

#### Scenario: A mismatch of any kind never partially mutates state
- GIVEN any of the three gates detects an aggregate mismatch between the supplied result and its recomputed ground truth
- WHEN the guard raises
- THEN no candidate-status change, no `transition_log` row, and no evidence-table row exist afterward, for that invocation

#### Scenario: Exact equality is used, never a tolerance
- GIVEN a recomputed ground-truth result and a supplied result that differ by any nonzero amount in any field
- WHEN the guard compares them
- THEN the comparison uses exact equality and treats the difference as a mismatch, never accepting it within an epsilon
