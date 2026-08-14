# Authoring Guidance Specification

## Requirements

### Requirement: Bounded MCP assistance

The system SHALL checklist binding, reopened MCP session, terminal readiness, and prior-attempt checking. It MAY create briefs from operator inputs and bounded named recipes, but MUST NOT author MQL5, mint candidates, bulk-generate strategies, or bypass MCP verification.

#### Scenario: Recipe assistance
- GIVEN a supported recipe and complete inputs
- WHEN assistance is requested
- THEN a brief for the MCP flow is produced without creating a candidate

#### Scenario: Missing prerequisite
- GIVEN binding or session readiness is incomplete
- WHEN the checklist is displayed
- THEN the missing prerequisite is stated without claiming authoring is ready
