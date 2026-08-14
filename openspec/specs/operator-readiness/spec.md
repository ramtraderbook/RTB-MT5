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
