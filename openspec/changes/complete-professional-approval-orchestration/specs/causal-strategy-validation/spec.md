# Delta for Causal Strategy Validation

## ADDED Requirements

### Requirement: Exact Dependency Authority

Before dispatch, the system MUST append domain/schema-tagged canonical authority bytes over campaign/candidate/design/code, both profile hashes, IANA timezone, and ordered `(indicator,timeframe,required_warmup_bars)`. `causal_authority_sha256` MUST hash those bytes; drift MUST NOT PASS.

#### Scenario: Partial or duplicate coverage
- GIVEN a dependency is absent, repeated, unexpected, or under-warmed
- WHEN evidence is validated
- THEN it is `INCONCLUSIVE` and OOS does not launch

#### Scenario: Synthetic future run
- GIVEN an observation is unordered, out-of-window, or future-dated
- WHEN coverage is checked
- THEN PASS is refused

#### Scenario: Complete coverage
- GIVEN each entry appears once in order with sufficient warm-up
- WHEN no causal violation exists
- THEN authenticated PASS MAY be appended

#### Scenario: Authority is absent or changed
- GIVEN authority is absent or any bound value differs
- WHEN evidence is produced or verified
- THEN it is `INCONCLUSIVE` and no authority is rewritten

#### Scenario: Server time is ambiguous
- GIVEN the IANA zone cannot map server time uniquely to UTC
- WHEN its observation window is derived
- THEN production fails closed without guessing an offset

### Requirement: One Correlated Attested Diagnostic

One execution MUST bind:
- reservation: attempt/reservation, campaign/candidate/design/code, both profile hashes, authority digest, parameters, period, UTC window;
- receipt: reservation/authority digests, terminal, dataset, report digest, actual parameters/period/window;
- signed attempt outcome: attempt/reservation/receipt identities and authority/report/diagnostic-log digests;
- signed causal envelope: all preceding identities/digests.
Omission/substitution MUST be refused.

#### Scenario: Correlated diagnostic commits
- GIVEN owned execution yields matching report, log, and receipt
- WHEN attempt commits
- THEN observations MAY be signed and appended once

#### Scenario: Crash or replay
- GIVEN an attempt is committed identically, unclaimed, or claimed but uncommitted
- WHEN production resumes
- THEN it reuses, executes once, or refuses redispatch pending explicit recovery, respectively

### Requirement: Shared Decisive Precondition

Before OOS and in freeze, the identical precondition MUST canonical-rehash authority bytes and verify every binding listed above across receipt, signed outcome, and signed envelope. Any omission/substitution MUST be `INCONCLUSIVE`; legacy behavior MUST remain unchanged.

#### Scenario: Writer or freeze is called directly
- GIVEN ordinary driver sequencing is bypassed
- WHEN OOS persistence or freeze is attempted
- THEN unauthenticated, incomplete, or mismatched evidence is refused

#### Scenario: Evidence drifts after OOS
- GIVEN OOS exists but an authenticated causal input differs
- WHEN freeze rechecks
- THEN approval is refused without replacing OOS or inventing PASS

## MODIFIED Requirements

### Requirement: Deterministic Causality Checks

Before OOS, the system MUST validate every identity and digest listed above. `CausalRunIdentity` MUST encode them canonically. Manual results MUST NOT authorize OOS.

(Previously: observations lacked authenticated professional identity.)

#### Scenario: Evidence has no coordinator authority
- GIVEN causal JSON is manual or self-consistent
- WHEN decisive causality is evaluated
- THEN it is `INCONCLUSIVE` and OOS does not launch

#### Scenario: Identity is incomplete or mixed
- GIVEN an identity is absent or belongs elsewhere
- WHEN evidence is read
- THEN validation fails closed

#### Scenario: Future value influences a signal
- GIVEN authenticated evidence uses a value unavailable at decision time
- WHEN causality is validated
- THEN rejection names dependency and timestamp

#### Scenario: Evidence cannot be established
- GIVEN runtime evidence or identity cannot be established
- WHEN validation runs
- THEN it is `INCONCLUSIVE` and no decisive gate advances

### Requirement: Forward-Only Evidence

Selection MUST use authenticated training preceding validation. Parameters MUST freeze before validation; later results MUST NOT influence selection.

(Previously: training and freeze lacked shared causal identity.)

#### Scenario: Selection requests future metrics
- GIVEN selection references validation or later data
- WHEN the plan is validated
- THEN execution is refused before trials

#### Scenario: Selection changes after validation begins
- GIVEN selection is frozen
- WHEN replacement is attempted after dispatch
- THEN replacement is refused without contradictory evidence
