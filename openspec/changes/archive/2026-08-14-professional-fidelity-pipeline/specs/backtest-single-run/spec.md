# Delta for Backtest Single Run

## ADDED Requirements

### Requirement: Effective Tester Execution Receipt

Every run MUST persist or return a canonical receipt linking the requested profile, effective tester configuration, terminal/build identity, report identity, and tick-dataset attestation. A decisive run MUST fail closed before promotion when effective values are missing, differ from the bound profile, or do not prove Model 4 real-tick execution.

#### Scenario: Effective configuration matches

- GIVEN MT5 completes under the bound profile
- WHEN the run receipt is verified
- THEN every decisive field and dataset digest matches and the receipt is eligible for gates

#### Scenario: MT5 substitutes an execution setting

- GIVEN the requested and effective model, symbol contract, or account assumptions differ
- WHEN the receipt is verified
- THEN the run is `INCONCLUSIVE` and cannot satisfy a decisive gate

