# Delta for Causal Strategy Validation

## ADDED Requirements

### Requirement: Exact Dependency Authority

Before dispatch, the system MUST append domain/schema-tagged canonical authority over campaign/candidate/design/code, both profile hashes, IANA timezone, and ordered `(indicator,timeframe,required_warmup_bars)`. Its digest MUST hash those bytes; drift MUST NOT PASS.

#### Scenario: Partial or duplicate coverage
- GIVEN coverage is incomplete, duplicate, unexpected, or under-warmed
- WHEN validated
- THEN it is `INCONCLUSIVE` before OOS

#### Scenario: Synthetic future run
- GIVEN evidence is unordered, out-of-window, or future-dated
- WHEN checked
- THEN PASS is refused

#### Scenario: Complete coverage
- GIVEN exact ordered coverage has sufficient warm-up
- WHEN causality passes
- THEN PASS MAY be appended

#### Scenario: Authority is absent or changed
- GIVEN authority is absent or differs
- WHEN produced or verified
- THEN it is `INCONCLUSIVE` without rewrite

#### Scenario: Server time is ambiguous
- GIVEN IANA conversion is nonexistent or ambiguous
- WHEN UTC is derived
- THEN refusal occurs without guessing UTC

### Requirement: Correlated In-Band Attestation

One execution MUST emit canonical domain/schema-tagged MQL START/END frames bound to attempt/reservation. START MUST attest actual inputs and runtime/session facts; END MUST attest times, availability, warm-up, and delivered-stream count/digest. Invalid or substituted frames MUST be refused.

#### Scenario: Correlated diagnostic commits
- GIVEN frames, report, log, and receipt match
- WHEN the claim commits
- THEN observations MAY be signed and appended once

#### Scenario: Frame or time drifts
- GIVEN frames, facts, or DST conversion differ
- WHEN verified
- THEN it is `INCONCLUSIVE` without causal evidence

### Requirement: Exhaustive Authenticated Bindings

Reservation MUST bind attempt/reservation, campaign/candidate/design/code, both profile hashes, authority digest, parameters, period, and UTC window. Receipt MUST bind reservation/authority, terminal, dataset pins, delivered-stream count/digest, report digest, actual inputs/period/window, and frame digest. Signed outcome MUST bind attempt/reservation/receipt plus authority/report/log/frame identities. Signed envelope MUST bind all preceding identities/digests. Omission or substitution MUST be refused.

#### Scenario: Any binding is substituted
- GIVEN a binding is absent or foreign
- WHEN evidence is verified
- THEN authentication fails closed

### Requirement: Shared Decisive Precondition

Before OOS mutation and inside freeze, the identical precondition MUST canonical-rehash authority, receipt, outcome, frames, and envelope and exact-match every binding above. Any mismatch MUST be `INCONCLUSIVE`; legacy unprofiled behavior MUST remain unchanged.

#### Scenario: Writer or freeze is called directly
- GIVEN sequencing is bypassed
- WHEN OOS or freeze is attempted
- THEN incomplete or mismatched evidence is refused

#### Scenario: Evidence drifts after OOS
- GIVEN OOS exists but evidence differs
- WHEN freeze rechecks
- THEN approval is refused without replacing OOS or inventing PASS

## MODIFIED Requirements

### Requirement: Deterministic Causality Checks

Before OOS, the system MUST validate every identity, digest, observation, and warm-up above. `CausalRunIdentity` MUST encode them canonically. Manual results MUST NOT authorize OOS.

(Previously: observations lacked authenticated professional identity.)

#### Scenario: Evidence has no coordinator authority
- GIVEN causal JSON lacks authority
- WHEN evaluated
- THEN it is `INCONCLUSIVE` and OOS does not launch

#### Scenario: Identity is incomplete or mixed
- GIVEN identity is absent or foreign
- WHEN read
- THEN validation fails closed

#### Scenario: Future value influences a signal
- GIVEN evidence uses a future value
- WHEN validated
- THEN rejection names dependency and timestamp

#### Scenario: Evidence cannot be established
- GIVEN evidence cannot be established
- WHEN validation runs
- THEN it is `INCONCLUSIVE` and no decisive gate advances

### Requirement: Forward-Only Evidence

Selection MUST use authenticated training preceding validation. Parameters MUST freeze before validation; later results MUST NOT influence selection.

(Previously: training and freeze lacked shared causal identity.)

#### Scenario: Selection requests future metrics
- GIVEN selection references future data
- WHEN the plan is validated
- THEN execution is refused before trials

#### Scenario: Selection changes after validation begins
- GIVEN frozen selection exists
- WHEN replacement is attempted after dispatch
- THEN replacement is refused without contradictory evidence
