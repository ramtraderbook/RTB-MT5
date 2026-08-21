# Operator Readiness Specification

## Requirements

### Requirement: Truthful preparation and rebinding

The system SHALL report candidate state, next stage, binding, compatible profiles and research terminals, and target-specific process blockers. It SHALL compose commands only from validated server data. Rebinding MUST affect only future MCP starts, MUST identify open sessions as unchanged, and MUST NOT terminate discovered processes.

#### Scenario: Blocked terminal after rebind
- GIVEN a campaign is rebound and the selected terminal has a blocking process
- WHEN readiness is requested
- THEN next-start guidance and the blocker are reported without claiming session change or process ownership

#### Scenario: Candidate is ready
- GIVEN compatible campaign, profile, binding, and terminal data
- WHEN readiness is requested
- THEN the next stage and complete copyable command are returned

### Requirement: Shared Professional Readiness

Doctor SHALL report `READY` only when the same central acceptance contract used by
repository selection, campaign creation, and the driver accepts the immutable
profile. The contract SHALL verify decisive Model 4, observed dataset provenance,
terminal/build/model/symbol/period, canonical symbol contract digest, exact windows,
and nonzero coverage.

#### Scenario: Legacy completeness false-positive
- GIVEN a complete-looking profile whose dataset was manually declared or is not manifest v2
- WHEN Doctor diagnoses readiness
- THEN it reports blocked and campaign creation and the driver also refuse that profile
