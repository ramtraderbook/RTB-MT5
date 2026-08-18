# Delta for Tester Execution Profile

## ADDED Requirements

### Requirement: Deterministic Runtime Projection

For decisive execution, the system MUST validate the complete canonical schema-v2 envelope and deterministically project every `value` into a schema-version-1 runtime profile. Distinct envelope/runtime hashes MUST appear in reservation and signed envelope; receipt MUST attest the runtime hash and authority digest; signed outcome MUST bind receipt identity and authority digest. Neither profile hash MAY replace the other.

#### Scenario: Valid profile is projected
- GIVEN a complete immutable schema-v2 profile is bound to the campaign
- WHEN decisive runtime inputs are prepared
- THEN all values are projected and both hashes plus authority digest are bound at their specified stages

#### Scenario: Projection or provenance drifts
- GIVEN a field, provenance envelope, projected value, or either expected hash differs
- WHEN diagnostic, OOS, or freeze validation runs
- THEN it is `INCONCLUSIVE` before a decisive mutation

## MODIFIED Requirements

### Requirement: Write-Once Execution Profile

Each campaign MUST reference one canonical, versioned profile containing tester model, deposit/currency/leverage, broker and data server, terminal build, account mode, exact symbol contract, costs, sessions/timezone, and tick-dataset identity. Every field MUST preserve immutable observed or declared provenance. A correction MUST create a new profile and append-only supersession record; update or deletion after first use MUST be rejected.

(Previously: profiles were immutable but field provenance and superseding corrections were not required.)

#### Scenario: Reuse unchanged profile
- GIVEN a campaign already bound to a profile
- WHEN the identical canonical profile and provenance are supplied again
- THEN the persisted profile is returned without mutation

#### Scenario: Execution assumptions drift
- GIVEN a campaign already bound to a profile
- WHEN any canonical value or required provenance differs
- THEN the run is refused before MT5 launches

#### Scenario: Manual correction
- GIVEN a used profile needs a declared correction
- WHEN the correction is accepted
- THEN a new identity supersedes it and existing bindings remain unchanged

### Requirement: Decisive Evaluation Fidelity

OOS, causal validation, true walk-forward, and approval evidence MUST use MT5 Model 4 with real ticks and MUST attest an effective environment matching the campaign profile and field provenance. Missing, unverifiable, or mismatched attestation MUST be `INCONCLUSIVE`, never passing.

(Previously: decisive fidelity required profile matching without field-provenance conformance.)

#### Scenario: Fast exploratory model
- GIVEN an exploratory run uses a cheaper model
- WHEN its evidence is classified
- THEN it MAY inform exploration but MUST NOT satisfy a decisive gate

#### Scenario: Declared assumption lacks attestation
- GIVEN a decisive run cannot establish an effective declared assumption
- WHEN profile conformance is evaluated
- THEN the result is `INCONCLUSIVE` and approval is blocked
