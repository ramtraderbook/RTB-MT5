# RTB Flow Minting Specification

## Purpose

Mint verified designs atomically while distinguishing recognized database guard outcomes from unknown integrity defects.

## Requirements

### Requirement: Recognized Mint Integrity Refusals Are Typed

`freeze_and_mint` MUST preserve its live campaign re-read that translates concurrent campaign closure to `CampaignClosedError`. It MUST translate another recognized, expected trigger-backed mint refusal to the appropriate existing typed campaign, storage, or minting error. An `sqlite3.IntegrityError` that cannot be attributed to a supported guard or race condition MUST be re-raised unchanged.

#### Scenario: Concurrent campaign closure is typed

- GIVEN a campaign closes concurrently with a mint attempt
- WHEN the mint transaction detects the closure through its live campaign re-read
- THEN `freeze_and_mint` returns `CampaignClosedError`
- AND no design is minted

#### Scenario: Recognized trigger refusal is typed and rolled back

- GIVEN a supported database trigger refuses a mint under a recognized guard condition
- WHEN `freeze_and_mint` receives the resulting integrity failure
- THEN it returns the appropriate typed error
- AND the mint transaction leaves no candidate or finalized design partial state

#### Scenario: Unknown integrity error propagates

- GIVEN `freeze_and_mint` receives an integrity failure not attributable to a supported guard or race condition
- WHEN it handles the failure
- THEN the original integrity error propagates unchanged
- AND no partial mint state is committed

### Requirement: Mint Failures Preserve Atomicity and the DRAFTED Invariant

The mint operation MUST remain a single atomic transaction. A failed compile binding, path validation, verification check, expected infrastructure failure, or database guard check MUST mint nothing and leave the design DRAFTED, except where an existing campaign-limit rule intentionally changes campaign state.

#### Scenario: Stale evidence creates no partial state

- GIVEN a DRAFTED design fails trusted compile receipt validation
- WHEN minting is attempted
- THEN no candidate or finalized design state is created
- AND the design remains DRAFTED

### Requirement: Minting Does Not Expand Product Capabilities

This repair MUST NOT add trade/order-mutation capabilities, candidate-state changes, capability-grant changes, audit-readonly expansion, migrations, or lifecycle changes beyond the stated failure handling.

#### Scenario: Minting interface remains capability-derived and non-trading

- GIVEN the repaired minting flow is inspected
- WHEN registered capabilities and lifecycle effects are evaluated
- THEN trade mutation remains structurally absent
- AND no new lifecycle or migration behavior is present
