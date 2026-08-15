# Delta for Frontend Shell

## MODIFIED Requirements

### Requirement: Truthful operator path

The shell SHALL guide campaign setup, readiness, binding, drive progress, export, audit, and read-only request monitoring. It MUST direct authoring to a terminal/TUI LLM through research MCP and MUST NOT accept or interpret prompts, submit or advance requests, or claim the server continues an automatic sequence. Irreversible actions and asynchronous states MUST remain truthful.

(Previously: browser authoring assistance and request mutation were part of the operator path.)

#### Scenario: Request monitoring

- GIVEN a request is advanced through MCP
- WHEN the shell refreshes
- THEN persisted checkpoint, mode, blockers, ambiguities, and lineage are shown read-only

#### Scenario: Refused drive

- GIVEN a drive reports `refused`
- WHEN the view updates
- THEN refusal and recovery appear instead of inferred progress

#### Scenario: Terminal projection refresh is causal

- GIVEN polling observes a terminal job
- WHEN a dependent projection refresh fails
- THEN the active projection remains until successful reconciliation

#### Scenario: Terminal dossier belongs to another candidate

- GIVEN a dossier identifies another candidate
- WHEN the response is validated
- THEN it is treated as projection failure and terminality is not published

#### Scenario: Approved export succeeds

- GIVEN an approved bundle is prepared
- WHEN the result renders
- THEN its path is shown without claiming installation or trading
