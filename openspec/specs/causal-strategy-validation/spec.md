# Causal Strategy Validation Specification

## Purpose

Prove that decisive strategy evidence uses only information available at each simulated decision.

## Requirements

### Requirement: Deterministic Causality Checks

Before OOS, the system MUST validate identities, digests, boundaries, decision time, availability, warm-up, and Model 4 decisive lineage. `CausalRunIdentity` MUST encode them. Echoed, unavailable, incomplete, mixed, or future-dependent evidence MUST be `INCONCLUSIVE` and MUST NOT authorize OOS.

(Previously: observations lacked authenticated professional and staged-fidelity identity.)

#### Scenario: Evidence has no coordinator authority
- GIVEN authority-free or mixed causal evidence
- WHEN evaluated
- THEN it is `INCONCLUSIVE` and OOS does not launch

#### Scenario: Future value influences a signal
- GIVEN a dependency is unavailable at decision time
- WHEN validated
- THEN refusal identifies the dependency and timestamp

#### Scenario: Evidence cannot be established
- GIVEN independent decisive evidence is unavailable
- WHEN causality runs
- THEN it is `INCONCLUSIVE` and no gate advances

### Requirement: Forward-Only Evidence

Screening promotion and Model 4 selection MUST use only preceding authenticated training. The plan and shortlist MUST freeze before decisive reevaluation; fold parameters MUST freeze before validation. Later validation or OOS MUST NOT influence selection.

(Previously: training and freeze lacked staged-plan, shortlist, and fidelity identity.)

#### Scenario: Selection requests future metrics
- GIVEN selection references validation or later evidence
- WHEN the plan is validated
- THEN execution is refused before trials

#### Scenario: Frozen selection changes
- GIVEN validation began
- WHEN replacement is attempted
- THEN replacement is refused without contradictory evidence

### Requirement: Exact Dependency Authority

Generation MUST allocate append-only attempt ordinals. Source/plan MUST share an input digest; their hashes form a non-circular seed. A selectable success MUST bind exactly one attempt, seed, code authority, and EX5 hash. Failed, aborted, partial, duplicate, foreign, future, under-warmed, ambiguous-time, woven, or post-hash lifecycle evidence MUST NOT PASS.

#### Scenario: Authority is incomplete
- GIVEN any required binding, coverage, lifecycle, or UTC derivation is absent or ambiguous
- WHEN success, selection, or replay validates
- THEN it is refused before decisive execution

#### Scenario: Crash separates code and status
- GIVEN exact code authority committed before status
- WHEN the same attempt resumes
- THEN EX5 is rehashed and success MAY append without recompilation

### Requirement: Correlated In-Band Attestation

One owned execution MUST emit attempt-bound START/Tick/END frames attesting runtime, stream, dependencies, warm-up, count, and digest. Only its attributed journal/report MAY verify them.

#### Scenario: Frames drift
- GIVEN frame, ownership, report, log, or UTC facts disagree
- WHEN verified
- THEN it is `INCONCLUSIVE` without causal evidence

### Requirement: Exhaustive Authenticated Bindings

Reservation, receipt, outcome, and envelope MUST bind attempt, candidate, source/plan/code, profiles, authority, runtime, observation, artifacts, and ownership. Omission or substitution MUST fail closed.

#### Scenario: A binding is substituted
- GIVEN an absent or foreign binding
- WHEN evidence is verified
- THEN authentication fails

### Requirement: Shared Decisive Precondition

Before OOS and freeze, one precondition MUST rehash authority and prove all post-screening selection/validation inputs belong to Model 4 lineage. Model 1 screening MAY influence only the frozen shortlist and MUST NOT satisfy causality. Request/profile/snapshot echoes MUST NOT supply observations. Legacy behavior remains compatible.

#### Scenario: Screening is offered as decisive evidence
- GIVEN causality references Model 1 beyond the frozen shortlist
- WHEN the precondition runs
- THEN it is `INCONCLUSIVE` before OOS

#### Scenario: Evidence drifts after OOS
- GIVEN existing OOS and changed evidence
- WHEN freeze rechecks
- THEN approval is refused without replacing OOS
