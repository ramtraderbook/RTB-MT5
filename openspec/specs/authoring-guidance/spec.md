# Authoring Guidance Specification

## Requirements

### Requirement: Bounded MCP Assistance

The system SHALL explain startup binding, in-session MCP rebinding with `bind_campaign`, readiness, prior attempts, ambiguities, deterministic validation, and the external agent's next MCP action. Only research MCP MAY persist typed requests or authoring artifacts. API and React MUST remain read-only for requests and MUST NOT interpret instructions, author MQL5, mint candidates, or bypass gates.

(Previously: assistance could create typed requests outside the MCP authority.)

#### Scenario: Request guidance

- GIVEN complete prerequisites
- WHEN guidance is read
- THEN it identifies the research MCP tools and required typed artifacts without creating them

#### Scenario: Recipe guidance

- GIVEN a supported recipe
- WHEN guidance is read
- THEN it describes a reviewable MCP brief without creating a candidate

#### Scenario: Missing prerequisite

- GIVEN binding, readiness, or meaning is incomplete
- WHEN guidance is read
- THEN the missing item is explicit and no readiness or authoring claim is made
