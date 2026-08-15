# Delta for RTB Flow Authoring

## ADDED Requirements

### Requirement: Request-to-Design Attribution Is Atomic and Validated

Design registration MAY omit a request only for legacy callers. When a request is supplied, authoring MUST validate exact campaign identity, typed design validity, and request eligibility, then commit design registration and immutable attribution atomically.

#### Scenario: Attributed registration

- GIVEN an eligible request and valid design share the bound campaign
- WHEN registration commits
- THEN both design and immutable request attribution become visible together

#### Scenario: Invalid attribution

- GIVEN request, design, or bound campaign identities disagree
- WHEN registration is attempted
- THEN neither the design nor attribution commits

#### Scenario: Legacy registration

- GIVEN a legacy caller supplies a valid design without request identity
- WHEN registration runs
- THEN the design registers with absent request attribution

#### Scenario: Concurrent attribution

- GIVEN concurrent callers attempt incompatible designs for one request
- WHEN they race
- THEN at most one immutable attribution commits
