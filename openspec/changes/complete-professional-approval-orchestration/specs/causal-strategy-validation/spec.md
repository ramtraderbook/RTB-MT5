# Delta for Causal Strategy Validation

## ADDED Requirements

### Requirement: Exact Dependency Authority

Generation MUST allocate append-only attempt/ordinals per repair. Source/plan share an input digest; their hashes form a non-circular seed. `SUCCEEDED`/selection are valid iff exactly one code authority binds the attempt, seed, and EX5 hash. `FAILED`/`ABORTED` MUST NOT be selected. Weaving/rewrite MUST NOT PASS.

#### Scenario: Partial or duplicate coverage
- GIVEN partial, duplicate, foreign, or under-warmed coverage
- WHEN validated
- THEN it is `INCONCLUSIVE` before OOS

#### Scenario: Synthetic future run
- GIVEN unordered, out-of-window, or future evidence
- WHEN checked
- THEN PASS is refused

#### Scenario: Complete coverage
- GIVEN ordered, warmed coverage
- WHEN causality passes
- THEN PASS MAY be appended

#### Scenario: Code/status cardinality is invalid
- GIVEN missing, duplicate, foreign-attempt/seed, or EX5-drifted authority
- WHEN success or selection is appended or replayed
- THEN it refuses; `FAILED`/`ABORTED` remain unselectable

#### Scenario: Crash separates code from status
- GIVEN exact code authority committed before terminal status
- WHEN the same attempt resumes
- THEN it rehashes EX5 and appends success without recompile; terminal failure advances ordinal

#### Scenario: Server time is ambiguous
- GIVEN nonexistent or ambiguous IANA conversion
- WHEN UTC is derived
- THEN refusal occurs without guessing UTC

#### Scenario: Lifecycle is absent or injected later
- GIVEN missing, duplicate, caller, or post-hash lifecycle
- WHEN compilation or minting is requested
- THEN refusal precedes executable authority

### Requirement: Correlated In-Band Attestation

One owned execution MUST emit attempt-bound START/Tick/END attesting runtime, stream, dependencies, warm-up, count, and digest. Only its journal MAY verify them.

#### Scenario: Correlated diagnostic commits
- GIVEN matching journal frames, report, log, and receipt
- WHEN the claim commits
- THEN observations MAY be signed and appended once

#### Scenario: Frame or time drifts
- GIVEN differing frames, ownership, facts, or UTC conversion
- WHEN verified
- THEN it is `INCONCLUSIVE` without causal evidence

### Requirement: Exhaustive Authenticated Bindings

Reservation, receipt, outcome, and envelope MUST bind attempt, candidate, source/plan/code, profiles, authority, runtime, observation, artifacts, and ownership. Omission/substitution MUST be refused.

#### Scenario: Any binding is substituted
- GIVEN an absent or foreign binding
- WHEN evidence is verified
- THEN authentication fails closed

### Requirement: Shared Decisive Precondition

Before OOS/freeze, one precondition MUST rehash authority/evidence. Request/profile/snapshot echoes MUST NOT supply observations. Legacy behavior remains.

#### Scenario: Writer or freeze is called directly
- GIVEN bypassed sequencing
- WHEN OOS or freeze is attempted
- THEN mismatched evidence is refused

#### Scenario: Evidence drifts after OOS
- GIVEN existing OOS and differing evidence
- WHEN freeze rechecks
- THEN approval is refused without replacing OOS or inventing PASS

## MODIFIED Requirements

### Requirement: Deterministic Causality Checks

Before OOS, the system MUST validate identities, digests, boundaries, decision time, availability, and warm-up. `CausalRunIdentity` MUST encode them. Echoes MUST NOT authorize OOS.

(Previously: observations lacked authenticated professional identity.)

#### Scenario: Evidence has no coordinator authority
- GIVEN authority-free causal JSON
- WHEN evaluated
- THEN it is `INCONCLUSIVE` and OOS does not launch

#### Scenario: Identity is incomplete or mixed
- GIVEN absent or foreign identity
- WHEN read
- THEN validation fails closed

#### Scenario: Future value influences a signal
- GIVEN future-dependent evidence
- WHEN validated
- THEN rejection names dependency and timestamp

#### Scenario: Evidence cannot be established
- GIVEN unavailable independent evidence
- WHEN validation runs
- THEN it is `INCONCLUSIVE` and no decisive gate advances

### Requirement: Forward-Only Evidence

Selection MUST use preceding authenticated training. Parameters MUST freeze before validation; later results MUST NOT influence selection.

(Previously: training and freeze lacked shared causal identity.)

#### Scenario: Selection requests future metrics
- GIVEN future-referencing selection
- WHEN the plan is validated
- THEN execution is refused before trials

#### Scenario: Selection changes after validation begins
- GIVEN frozen selection exists
- WHEN replacement is attempted after dispatch
- THEN replacement is refused without contradictory evidence
