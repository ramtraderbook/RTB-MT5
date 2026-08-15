# Delta for Campaign Tick-Data Pinning

## ADDED Requirements

### Requirement: Decisive Run Dataset Verification

The system MUST verify the bound dataset immediately before and after each decisive MT5 run and MUST link both observations to its execution receipt. Equality of a stored pin alone MUST NOT claim that MT5 consumed the dataset.

#### Scenario: Dataset remains stable

- GIVEN pre-run, consumed-dataset, and post-run identities equal the campaign pin
- WHEN decisive evidence is recorded
- THEN the dataset attestation is complete

#### Scenario: Cache changes during execution

- GIVEN either boundary observation differs or consumption cannot be proven
- WHEN the run completes
- THEN its result is `INCONCLUSIVE` and no promotion gate advances

