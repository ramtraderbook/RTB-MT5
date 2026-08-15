# Delta for Web API

## ADDED Requirements

### Requirement: Research Request Projections Are Read-Only

The API MUST expose request details, lists, checkpoints, outcomes, ambiguities, and request-to-design lineage as persisted projections. It MUST NOT submit, interpret, advance, or otherwise mutate a research request, and startup MUST require no LLM composition.

#### Scenario: Monitor request

- GIVEN a persisted request
- WHEN its projection is read
- THEN stored state and nullable attribution return without mutation or inference

#### Scenario: Legacy request

- GIVEN a legacy request lacks design attribution
- WHEN its projection is read
- THEN the absent link is represented truthfully rather than repaired

#### Scenario: Mutation attempt

- GIVEN a client attempts request creation or advancement through HTTP
- WHEN routing is resolved
- THEN no such application route exists

## REMOVED Requirements

### Requirement: Research Request API Is Resumable

(Reason: Request submission and advancement belong exclusively to the terminal/TUI LLM through research MCP.)
(Migration: API consumers use read projections; authoring consumers use research MCP.)
