# Delta for Tester Execution Profile

## ADDED Requirements

### Requirement: Deterministic Runtime Projection

Decisive execution MUST validate the complete schema-v2 envelope and deterministically project every `value` into schema v1. Distinct envelope/runtime hashes MUST bind reservation/envelope; receipt MUST bind runtime hash/authority; outcome MUST bind receipt/authority. Neither hash MAY substitute for the other.

#### Scenario: Valid profile is projected
- GIVEN a complete immutable schema-v2 profile is campaign-bound
- WHEN decisive runtime inputs are prepared
- THEN every value, both hashes, and authority bind at specified stages

#### Scenario: Projection or provenance drifts
- GIVEN any field, provenance, projection, or expected hash differs
- WHEN diagnostic, OOS, or freeze validation runs
- THEN it is `INCONCLUSIVE` before decisive mutation

### Requirement: Independent Effective Observation

Decisive verification MUST read actual same-spawn inputs/runtime/session and effective dependency observations from owned START/Tick/END frames plus the attributed journal/report. It MUST independently reproduce the consumed stream from pinned `CopyTicksRange`. Request, profile, plan, INI, or snapshot values MAY define expectations but MUST NOT certify observations or consumption.

#### Scenario: Declared value is echoed
- GIVEN an expected value appears only in request/profile/plan/INI/snapshot
- WHEN attestation is verified
- THEN evidence is `INCONCLUSIVE` and no receipt commits

#### Scenario: Independent sources agree
- GIVEN owned frames and independent readers match all bindings and stream bytes
- WHEN attestation is verified
- THEN the decisive receipt MAY commit

## MODIFIED Requirements

### Requirement: Write-Once Execution Profile

Each campaign MUST reference one canonical versioned profile containing tester model, deposit/currency/leverage, broker/server, terminal build, account mode, symbol contract, costs, sessions/timezone, and dataset identity. Fields MUST retain immutable observed/declared provenance. Correction MUST create append-only supersession; update/deletion after use MUST be rejected.

(Previously: profiles were immutable but field provenance and superseding corrections were not required.)

#### Scenario: Reuse unchanged profile
- GIVEN a campaign already bound to a profile
- WHEN identical canonical profile/provenance recur
- THEN persisted profile returns unchanged

#### Scenario: Execution assumptions drift
- GIVEN a campaign already bound to a profile
- WHEN any value/provenance differs
- THEN refusal precedes MT5 launch

#### Scenario: Manual correction
- GIVEN a used profile needs correction
- WHEN accepted
- THEN a new identity supersedes it; bindings remain unchanged

### Requirement: Decisive Evaluation Fidelity

Decisive evidence MUST attest actual input, runtime, symbol, period, account, terminal, session, and effective dependency facts. Snapshots are provenance pins, never consumption proof. Model 4 MUST require frozen request plus exact MQL-observed/Python `CopyTicksRange` count/digest equality over the pinned source.

SHA-256 input MUST be ASCII `RTBTICK`, NUL, uint32-BE schema 1, then each delivered `OnTick` in order with duplicates: tag `01`; int64-BE `time`,`time_msc`; binary64-BE bid/ask/last; uint64-BE volume; binary64-BE `volume_real`; uint32-BE flags. MQL union/Python packing MUST preserve finite bits including -0/+0. Division, rounding, locale, conversion, omission, or native endian MUST NOT enter bytes.

Non-finite doubles, range/flag faults, `time_msc < 0`, `time != floor(time_msc/1000)`, or reinterpretation failure MUST refuse. END MUST bind uint64 count/digest. Omission, duplicate, reorder, substitution, or `volume_real`-only drift MUST be `INCONCLUSIVE`.

(Previously: decisive fidelity required profile matching without field-provenance conformance.)

#### Scenario: Fast exploratory model
- GIVEN an exploratory run uses a cheaper model
- WHEN classified
- THEN it MAY inform exploration but MUST NOT satisfy decisive gates

#### Scenario: Declared assumption lacks attestation
- GIVEN a decisive run cannot independently attest a declared assumption
- WHEN conformance is evaluated
- THEN it is `INCONCLUSIVE`

#### Scenario: INI claims Model 4 without stream proof
- GIVEN requested Model 4 differs from independent count/digest
- WHEN classified
- THEN Model 4 is not attested

#### Scenario: Tick canonicalization is invalid
- GIVEN a field/encoding is invalid or reinterpretation unavailable
- WHEN delivered-stream evidence is built
- THEN it fails closed without normalization

#### Scenario: Tick bytes or sequence drift
- GIVEN bytes differ by width, signedness, endian, -0, order, duplicate, or `volume_real`
- WHEN MQL and Python evidence is compared
- THEN the evidence is `INCONCLUSIVE`
