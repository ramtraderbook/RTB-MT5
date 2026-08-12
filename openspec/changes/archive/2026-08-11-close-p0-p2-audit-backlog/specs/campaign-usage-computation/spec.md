# Delta for Campaign Usage Computation

## RENAMED Requirements

### Requirement: Four Fields Are Derived, Two Are Echoed -> Six Fields Are Derived Authoritatively

(Reason: Caller declarations cannot enforce ceilings.)
(Migration: Compatibility fields are non-authoritative.)

## MODIFIED Requirements

### Requirement: Six Fields Are Derived Authoritatively

The computation MUST derive all six usage fields deterministically from persisted campaign/design evidence and the clock. Caller values MUST NOT alter enforcement.
(Previously: Generation and complexity were echoed.)

#### Scenario: Caller cannot lower limits

- GIVEN understated caller values
- WHEN usage is computed
- THEN enforcement receives code-owned values

#### Scenario: Repeated computation is deterministic

- GIVEN unchanged evidence and clock
- WHEN computation repeats
- THEN generation and complexity are identical

## REMOVED Requirements

### Requirement: No Scoring Formula Is Introduced For `complexity_score`

(Reason: Complexity is now authoritative.)
(Migration: Use the code-owned derivation.)
