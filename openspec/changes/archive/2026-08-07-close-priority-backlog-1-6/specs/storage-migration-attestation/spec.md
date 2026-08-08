# Delta for Storage Migration Attestation
## ADDED Requirements
### Requirement: Superseding Migrations Remain Attestable
Replacements MUST attest copied definitions and results. Guards MUST cover derived primary and unique identities.
#### Scenario: Supersession
- GIVEN attested schema rows
- WHEN superseded
- THEN lineage verifies
#### Scenario: Missing arm
- GIVEN incomplete guard identity
- WHEN verified
- THEN verification fails
