# Delta for Tester Execution Profile

## ADDED Requirements

### Requirement: Deterministic Runtime Projection

Decisive execution MUST validate the complete canonical schema-v2 envelope and deterministically project every `value` into a schema-v1 runtime profile. Distinct envelope/runtime hashes MUST appear in reservation/envelope; receipt MUST attest runtime hash/authority digest; outcome MUST bind receipt/authority. Neither hash MAY replace the other.

#### Scenario: Valid profile is projected
- GIVEN a complete immutable schema-v2 profile is bound to the campaign
- WHEN decisive runtime inputs are prepared
- THEN every value, both hashes, and authority digest are bound at specified stages

#### Scenario: Projection or provenance drifts
- GIVEN any field, provenance, projection, or expected hash differs
- WHEN diagnostic, OOS, or freeze validation runs
- THEN it is `INCONCLUSIVE` before a decisive mutation

## MODIFIED Requirements

### Requirement: Write-Once Execution Profile

Each campaign MUST reference one canonical versioned profile containing tester model, deposit/currency/leverage, broker/data server, terminal build, account mode, exact symbol contract, costs, sessions/timezone, and tick-dataset identity. Every field MUST retain immutable observed/declared provenance. Correction MUST create a new profile and append-only supersession; update/deletion after use MUST be rejected.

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

Decisive evidence MUST attest actual input, runtime, symbol, period, account, terminal, and session facts against the profile. Cache snapshots MUST be provenance pins, never consumption proof. Effective Model 4 MUST require a frozen Model-4 request plus exact observed/Python delivered-tick count and digest equality over the pinned source.

SHA-256 input MUST be exact header bytes ASCII `RTBTICK` (`52 54 42 54 49 43 4B`), NUL `00`, schema uint32 BE `00000001`, followed by one fixed record per delivered `OnTick`, preserving order and duplicates: tag `01`; `time` signed int64 BE; `time_msc` signed int64 BE; raw IEEE-754 binary64 bits BE for bid, ask, last; volume unsigned uint64 BE; raw binary64 bits BE for `volume_real`; flags unsigned uint32 BE. MQL MUST use a double/ulong union and Python binary64 packing/bit reinterpretation. Division, rounding, locale text, point/digits conversion, null/omission, or native byte order MUST NOT enter bytes; every field is mandatory.

Missing/non-finite doubles, out-of-range integers, negative `time_msc`, `time != floor(time_msc/1000)`, invalid flags, or failed bit reinterpretation MUST refuse. All finite bits, including distinct -0/+0, MUST survive. Hash the exact header plus records; `END` MUST bind digest and unsigned uint64 count. Python MUST independently build identical bytes from pinned `CopyTicksRange`; omission, duplicate, reorder, substitution, or `volume_real`-only drift MUST be `INCONCLUSIVE`.

(Previously: decisive fidelity required profile matching without field-provenance conformance.)

#### Scenario: Fast exploratory model
- GIVEN an exploratory run uses a cheaper model
- WHEN classified
- THEN it MAY inform exploration but MUST NOT satisfy decisive gates

#### Scenario: Declared assumption lacks attestation
- GIVEN a decisive run cannot attest a declared assumption
- WHEN conformance is evaluated
- THEN it is `INCONCLUSIVE`

#### Scenario: INI claims Model 4 without stream proof
- GIVEN requested Model 4 differs from Python count/digest
- WHEN classified
- THEN Model 4 is not attested

#### Scenario: Tick canonicalization is invalid
- GIVEN a field is missing/non-finite/out-of-range, time fields disagree, flags are invalid, or bit reinterpretation is unavailable
- WHEN delivered-stream evidence is built
- THEN it fails closed without normalization

#### Scenario: Tick bytes or sequence drift
- GIVEN golden bytes differ by width, signedness, endian, -0 normalization, duplicate/order, or only `volume_real`
- WHEN MQL and Python count/digest evidence is compared
- THEN the evidence is `INCONCLUSIVE`
