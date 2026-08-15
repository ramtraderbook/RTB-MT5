# Tester Execution Profile Specification

## Purpose

Bind every campaign to immutable tester assumptions and provenance.

## Requirements

### Requirement: Write-Once Execution Profile

Each campaign MUST reference one canonical, versioned profile containing tester model, deposit/currency/leverage, broker and data server, terminal build, account mode, exact symbol contract, costs, sessions/timezone, and tick-dataset identity. The profile MUST reject update or deletion after first use.

#### Scenario: Reuse unchanged profile

- GIVEN a campaign already bound to a profile
- WHEN the identical canonical profile is supplied again
- THEN the persisted profile is returned without mutation

#### Scenario: Execution assumptions drift

- GIVEN a campaign already bound to a profile
- WHEN any canonical field differs
- THEN the run is refused before MT5 launches

### Requirement: Decisive Evaluation Fidelity

OOS, causal validation, walk-forward, and approval evidence MUST use MT5 Model 4 with real ticks and MUST attest an effective environment matching the campaign profile. Missing or mismatched attestation MUST be `INCONCLUSIVE`, never passing.

#### Scenario: Fast exploratory model

- GIVEN an exploratory run uses a cheaper model
- WHEN its evidence is classified
- THEN it MAY inform exploration but MUST NOT satisfy a decisive gate

