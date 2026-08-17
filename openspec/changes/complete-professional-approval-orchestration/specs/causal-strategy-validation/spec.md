# Delta for Causal Strategy Validation

## ADDED Requirements

### Requirement: Exact Dependency Coverage

The coordinator MUST pin a canonical manifest of every expected indicator and timeframe dependency. Decisive evidence MUST contain exactly the complete manifest coverage in canonical order within the attested run window. Missing, duplicate, mixed, out-of-order, out-of-window, future-dated, or unexpected observations MUST NOT produce PASS.

#### Scenario: Partial or duplicate coverage
- GIVEN one dependency is absent or another appears more than once
- WHEN the evidence is validated
- THEN the result is `INCONCLUSIVE` and no OOS process launches

#### Scenario: Synthetic future run
- GIVEN observations claim a run or timestamps outside its attested window, including year 2099
- WHEN coverage and ordering are checked
- THEN PASS is refused

#### Scenario: Complete canonical coverage
- GIVEN every manifested dependency appears once, ordered canonically, inside the authenticated run window
- WHEN deterministic checks find no causal violation
- THEN the coordinator MAY persist an authenticated PASS

### Requirement: Shared Decisive Precondition

The OOS writer and approval freeze MUST invoke the same authenticated causal precondition. It MUST revalidate canonical bytes, `CausalRunIdentity`, dependency coverage, verdict, and `EvidenceAuthority` signature. A profile-bound campaign without coordinator-issued authority MUST remain `INCONCLUSIVE`; legacy unprofiled campaigns MUST remain unchanged.

#### Scenario: Writer or freeze is called directly
- GIVEN a caller bypasses the ordinary driver
- WHEN it attempts OOS persistence or approval freeze
- THEN the shared precondition refuses unauthenticated, incomplete, or mismatched evidence

## MODIFIED Requirements

### Requirement: Deterministic Causality Checks

Before the first OOS dispatch, the system MUST validate authenticated runtime evidence for the exact campaign, execution profile, candidate, compiled code, professional attempt, tester receipt, diagnostic run, and evaluated window. `CausalRunIdentity` MUST carry those identities canonically. A self-consistent or manually appended `CausalityResult` MUST NOT authorize OOS.

(Previously: runtime observations were required, but their complete professional identity and authenticated origin were not explicit.)

#### Scenario: Evidence has no coordinator authority
- GIVEN causal JSON is manually appended or internally self-consistent
- WHEN decisive causality is evaluated
- THEN it is `INCONCLUSIVE` and launches no OOS process

#### Scenario: Identity is incomplete or mixed
- GIVEN campaign, profile, candidate, code, attempt, receipt, run, or window is missing or belongs to different work
- WHEN causal evidence is read
- THEN authentication or identity validation fails closed

#### Scenario: Future value influences a signal
- GIVEN authenticated evidence shows a value unavailable at the decision timestamp
- WHEN causality validation runs
- THEN the candidate is rejected with the violated dependency and timestamp

#### Scenario: Evidence cannot be established
- GIVEN required runtime observations or identity fields are unavailable
- WHEN validation runs
- THEN the result is `INCONCLUSIVE` and no decisive gate advances

### Requirement: Forward-Only Evidence

Parameter selection MUST use only authenticated training evidence preceding its validation window. Selected parameters MUST be frozen before validation dispatch; later validation or OOS results MUST NOT influence earlier selection.

(Previously: attested training evidence and a persisted freeze boundary were required without the shared causal identity.)

#### Scenario: Selection requests future metrics
- GIVEN a selection references its validation window or later data
- WHEN the plan is validated
- THEN execution is refused before any trial starts

#### Scenario: Selection changes after validation begins
- GIVEN a fold selection was frozen
- WHEN replacement is attempted after dispatch
- THEN replacement is refused and no contradictory evidence is written
