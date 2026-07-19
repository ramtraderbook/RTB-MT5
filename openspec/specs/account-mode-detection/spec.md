# account-mode-detection Specification

## Purpose

Detect a terminal's account margin mode (hedging vs netting) via read-only MT5 account info and record it per terminal. Gating deployment on netting is out of scope for this phase — detection and recording only.

## Requirements

### Requirement: Detect and Record Account Mode Per Terminal

The system MUST detect whether a connected terminal's account is `HEDGING` or `NETTING` and MUST record the result associated with that terminal's identifier.

#### Scenario: Darwinex Zero detected as hedging

- GIVEN `darwinex_demo` or `darwinex_real` connected (Darwinex Zero broker)
- WHEN account-mode detection runs
- THEN the recorded mode is `HEDGING`, associated with that terminal's identifier

#### Scenario: Netting broker detected correctly

- GIVEN a terminal connected to a netting-mode broker account
- WHEN account-mode detection runs
- THEN the recorded mode is `NETTING`, associated with that terminal's identifier

#### Scenario: Recorded mode is retrievable

- GIVEN detection already ran and recorded a mode for a terminal
- WHEN the recorded mode is queried again
- THEN the previously recorded value is returned without re-running detection

### Requirement: No Deployment Gating in This Phase

The system MUST NOT block, restrict, or alter deployment behavior based on detected mode in this phase; detection is record-only.

#### Scenario: Netting detection has no side effect

- GIVEN a terminal is detected as `NETTING`
- WHEN detection completes
- THEN no gating, blocking, or deployment-restriction logic is invoked
