# Delta for Causal Strategy Validation

## MODIFIED Requirements

### Requirement: Deterministic Causality Checks

Before the first OOS dispatch, the system MUST derive and persist runtime-bound observations for indicator warm-up, lookahead, multi-timeframe alignment, and timestamp availability, then validate them deterministically. Prose or design metadata alone MUST NOT count as evidence. A violation MUST reject the candidate; missing, inconsistent, or failed observation MUST be `INCONCLUSIVE` without spending OOS.

(Previously: deterministic validation was required, but production runtime observations and strict pre-OOS ordering were not explicit.)

#### Scenario: Future value influences a signal
- GIVEN runtime evidence shows a value unavailable at the decision timestamp
- WHEN causality validation runs
- THEN the candidate is rejected with the violated rule and timestamp

#### Scenario: Evidence cannot be established
- GIVEN required runtime warm-up or timestamp observations are unavailable
- WHEN validation runs
- THEN the result is `INCONCLUSIVE` and no OOS process launches

#### Scenario: Prose claims causal safety
- GIVEN design metadata claims no lookahead but no authoritative observations exist
- WHEN decisive causality is evaluated
- THEN the claim is insufficient and cannot produce PASS

### Requirement: Forward-Only Evidence

Parameter selection MUST use only attested training evidence preceding its validation window. Selected parameters MUST be frozen before that validation dispatch; later validation or OOS results MUST NOT influence earlier selection.

(Previously: future influence was forbidden without requiring attested training evidence and a persisted freeze boundary.)

#### Scenario: Selection requests future metrics
- GIVEN a selection step references its validation window or later data
- WHEN the evaluation plan is validated
- THEN execution is refused before any trial starts

#### Scenario: Selection changes after validation begins
- GIVEN a fold's selected parameters were frozen
- WHEN any component attempts to replace them after validation dispatch
- THEN the attempt is refused and no replacement evidence is written
