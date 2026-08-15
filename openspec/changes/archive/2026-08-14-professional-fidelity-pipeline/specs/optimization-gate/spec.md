# Delta for Optimization Gate

## ADDED Requirements

### Requirement: Write-Once Per-Trial Evidence

Every evaluated parameter point MUST be persisted with canonical parameters, window, metrics, tester receipt, ordinal, and verdict before best-point selection is accepted. The gate MUST recompute total search cost from these rows and MUST fail closed on missing, duplicate, non-finite, or profile-mismatched trials.

#### Scenario: Complete search evidence

- GIVEN all dispatched trials have valid write-once records
- WHEN the gate selects the best point
- THEN selection and total trial count are reproducible from persisted evidence

#### Scenario: Trial evidence is incomplete

- GIVEN a dispatched trial lacks a valid record or receipt
- WHEN the gate evaluates
- THEN no best point is accepted and the candidate remains unpromoted

