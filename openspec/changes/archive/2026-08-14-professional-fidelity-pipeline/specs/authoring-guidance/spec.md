# Delta for Authoring Guidance

## MODIFIED Requirements

### Requirement: Bounded MCP Assistance

The system SHALL checklist binding, reopened MCP session, terminal readiness, prior attempts, request ambiguities, and deterministic validation. It MAY create typed requests and briefs from operator instructions and bounded recipes, but MUST NOT let React author MQL5, mint candidates, bulk-generate strategies, or bypass MCP verification and campaign gates.

(Previously: guidance covered binding/readiness and briefs but not typed natural-language requests or ambiguity validation.)

#### Scenario: Request assistance

- GIVEN operator instructions and complete prerequisites
- WHEN assistance is requested
- THEN a typed request and reviewable brief are produced without minting a candidate

#### Scenario: Recipe assistance

- GIVEN a supported recipe and complete inputs
- WHEN assistance is requested
- THEN a brief for the MCP flow is produced without creating a candidate

#### Scenario: Missing prerequisite

- GIVEN binding, session readiness, or required request meaning is incomplete
- WHEN the checklist is displayed
- THEN the missing item is explicit and no readiness or authoring claim is made
