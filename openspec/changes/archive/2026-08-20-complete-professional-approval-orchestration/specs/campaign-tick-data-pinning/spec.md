# Delta for Campaign Tick-Data Pinning

## ADDED Requirements

### Requirement: Evaluation-Scoped Candidate Dataset Identity

A decisive pin MUST bind terminal/build, tester model, symbol contract, period, and every declared evaluation window to an exhaustive manifest of the exact file ranges and tick bytes that evaluation can consume. Unrelated MT5-maintained files or bytes proven outside those ranges MUST NOT affect candidate identity. Any unknown coverage MUST fail closed. Expanding a window MUST require a new immutable pin/profile; an existing identity MUST NOT widen.

#### Scenario: Exact evaluated scope is pinned
- GIVEN complete range and tick coverage for declared windows
- WHEN the pin is created
- THEN every consumed byte and binding contributes to its identity

#### Scenario: Unrelated current-year cache changes
- GIVEN MT5 changes bytes outside every declared window
- WHEN the candidate identity is rechecked
- THEN the identity remains unchanged

#### Scenario: Evaluation scope expands
- GIVEN a candidate has an immutable pin
- WHEN evaluation needs a new window or range
- THEN a new pin/profile is required before launch

## MODIFIED Requirements

### Requirement: A Campaign's Tick Dataset Is Pinned Write-Once Per Symbol

Migration 020 MUST add a `campaign_tick_datasets` table holding, per `(campaign_id, symbol)` pair, the canonical evaluation-scoped manifest, its SHA-256, and recording time, protected against update/delete and admitting one row per pair. The manifest MUST remain bound to the immutable profile windows.

The migration MUST be additive at the `sqlite_master` row level and MUST NOT modify prior migrations. Every `RAISE(ABORT, ...)` MUST use one string literal.

(Previously: the row pinned an undifferentiated whole-symbol snapshot.)

#### Scenario: A pinned row cannot be updated
- GIVEN a pinned tick-dataset row exists
- WHEN an UPDATE is attempted
- THEN a trigger aborts it

#### Scenario: A pinned row cannot be deleted
- GIVEN a pinned tick-dataset row exists
- WHEN a DELETE is attempted
- THEN a trigger aborts it

#### Scenario: A second row for the same campaign and symbol is refused
- GIVEN a pinned row exists for a campaign and symbol
- WHEN another INSERT targets that pair
- THEN it is aborted

#### Scenario: A different symbol in the same campaign pins independently
- GIVEN one symbol is pinned
- WHEN another symbol is pinned in that campaign
- THEN the insert succeeds

### Requirement: Decisive Run Dataset Verification

The system MUST apply the evaluation-scoped tick manifest to Model 4 shortlist reevaluation, WFO training/validation, causal decisive observations, and final OOS. It MUST read every pinned range before and after each decisive run, independently prove consumed tick bytes, and bind all identities to the receipt. Model 1 M1-OHLC screening MUST instead bind separate reproducible bar-source identity and MUST NOT claim tick consumption. Relevant drift or unknown coverage MUST be `INCONCLUSIVE`; unrelated out-of-range maintenance MUST be ignored.

(Previously: decisive verification did not distinguish staged OHLC screening from Model 4 lineage.)

#### Scenario: Dataset remains stable
- GIVEN pre-run, consumed, and post-run scoped identities equal the pin
- WHEN evidence is recorded
- THEN dataset attestation is complete

#### Scenario: Screening evidence is classified
- GIVEN a Model 1 M1-OHLC screening attempt
- WHEN its dataset evidence is verified
- THEN bar identity is recorded separately and no decisive tick receipt is issued

#### Scenario: Cache changes during execution
- GIVEN a boundary, consumed byte, or binding differs or is unproven
- WHEN the run completes
- THEN it is `INCONCLUSIVE` and no promotion advances
