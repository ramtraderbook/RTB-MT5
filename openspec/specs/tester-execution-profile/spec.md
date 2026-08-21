# Tester Execution Profile Specification

## Purpose

Bind every campaign to immutable tester assumptions and provenance.

## Requirements

### Requirement: Write-Once Execution Profile

Each campaign MUST reference one immutable versioned tester/account/terminal/symbol/cost/session profile with provenance and evaluation-scoped dataset/windows. Correction or window expansion MUST create append-only supersession; used profiles MUST NOT change or disappear.

(Previously: profiles were immutable without field provenance or superseding corrections.)

#### Scenario: Reuse unchanged profile
- GIVEN identical canonical profile and provenance recur
- WHEN rebound
- THEN the persisted identity is returned unchanged

#### Scenario: Execution assumptions drift
- GIVEN any bound value or provenance differs
- WHEN verified
- THEN refusal precedes MT5 launch

#### Scenario: Manual correction
- GIVEN a used profile needs correction
- WHEN accepted
- THEN a new identity supersedes it without changing bindings

### Requirement: Decisive Evaluation Fidelity

The staged plan MUST bind screening to Model 1 M1-OHLC and every shortlist reevaluation, WFO training/validation, causal market observation, and final OOS to Model 4. Screening MUST have separate reproducible, non-decisive evidence. Decisive evidence MUST bind runtime/account/session, terminal/build, symbol contract, period, windows, and evaluation-scoped consumed tick bytes; unrelated out-of-range bytes MUST NOT affect identity. Pre/post ranges and MQL/Python `CopyTicksRange` count/digest MUST match.

Canonical tick hashing MUST preserve ordered duplicates, fixed big-endian widths, finite IEEE-754 bits including signed zero, flags, and `volume_real`. Invalid/non-finite fields, time inconsistency, omission, reorder, substitution, or reinterpretation failure MUST be `INCONCLUSIVE` without normalization.

Owned range reads MUST stream bounded raw chunks directly into the canonical digest/count accumulator. Chunks MUST be ordered and non-overlapping, and the implementation MUST NOT concatenate or otherwise retain the complete requested union in memory. Only an explicit independent-reader boundary MAY provide already-accumulated evidence; arbitrary evidence-returning callbacks MUST be refused.

(Previously: no immutable professional stage-to-model mapping existed.)

#### Scenario: Fast exploratory model
- GIVEN planned M1-OHLC screening
- WHEN classified
- THEN it MAY promote a shortlist but MUST NOT satisfy a decisive gate

#### Scenario: A decisive stage is not Model 4
- GIVEN reevaluation, WFO, causality, or OOS lacks Model 4 attestation
- WHEN lineage is evaluated
- THEN it is `INCONCLUSIVE`

#### Scenario: Tick stream drifts
- GIVEN encoding, order, duplicate, signed zero, or `volume_real` differs
- WHEN MQL and Python evidence is compared
- THEN it is `INCONCLUSIVE`

#### Scenario: Large range is accumulated incrementally
- GIVEN multiple ordered raw `CopyTicksRange` chunks
- WHEN Python computes independent evidence
- THEN digest/count equal the canonical full stream without materializing the full union

### Requirement: Deterministic Runtime Projection

Decisive execution MUST validate schema v2 and deterministically project every `value` into schema v1. Distinct envelope/runtime hashes MUST bind reservation/envelope; receipt MUST bind runtime hash/authority; outcome MUST bind receipt/authority. Neither hash MAY substitute for the other. A canonical hash-valid schema-v1 row MAY be used as its own runtime projection for legitimate legacy compatibility, but MUST remain legacy/`INCONCLUSIVE` for professional approval. Malformed, non-canonical, hash-drifted, or envelope-mismatched v1/v2 rows MUST fail closed.

#### Scenario: Canonical legacy runtime is projected
- GIVEN a schema-v1 profile whose exact canonical bytes, digest, model, and schema agree
- WHEN a compatible runtime route reads it
- THEN the runtime projection is byte-identical while professional approval authority remains unavailable

#### Scenario: Valid profile is projected
- GIVEN a complete immutable schema-v2 profile
- WHEN decisive inputs are prepared
- THEN every value, hash, and authority binds at its required stage

#### Scenario: Projection drifts
- GIVEN a field, provenance, projection, or hash differs
- WHEN decisive verification runs
- THEN it is `INCONCLUSIVE` before mutation

### Requirement: Independent Effective Observation

Decisive verification MUST read same-spawn runtime/session/dependencies from owned START/Tick/END frames and attributed artifacts, and independently reproduce consumed ticks from pinned `CopyTicksRange`. Request, profile, plan, INI, or snapshot MAY define expectations but MUST NOT certify observation or consumption.

#### Scenario: A declaration is echoed
- GIVEN a value exists only in requested material
- WHEN attestation is verified
- THEN no decisive receipt commits

#### Scenario: Independent sources agree
- GIVEN owned frames/readers match all bindings and bytes
- WHEN verified
- THEN a decisive receipt MAY commit

### Requirement: Sanctioned Professional Bootstrap

The Doctor composition root SHALL provide the production caller from a validated
campaign and canonical pipeline configuration to exact required evaluation windows,
an owned bounded `CopyTicksRange` stream, canonical
`EvaluationDatasetManifestV2`, immutable profile persistence, and atomic campaign,
true-WFO configuration, and profile binding. External tick reads MUST NOT hold a
long database transaction. Manual dataset declarations MUST remain declared and
MUST NOT satisfy professional readiness.

#### Scenario: Product callback captures the dataset
- GIVEN an owned registered research terminal and every required campaign window
- WHEN professional capture completes
- THEN dataset JSON and digest have verified observed terminal provenance and the profile MAY be `READY`

#### Scenario: Manual dataset declaration looks complete
- GIVEN canonical-looking dataset JSON supplied only by an operator declaration
- WHEN Doctor or campaign selection evaluates it
- THEN it is refused as non-professional before campaign creation

#### Scenario: Campaign scope exceeds profile coverage
- GIVEN a profile whose manifest omits or substitutes one exact required window
- WHEN campaign creation or the driver evaluates it
- THEN it is refused before campaign mutation or MT5 dispatch
