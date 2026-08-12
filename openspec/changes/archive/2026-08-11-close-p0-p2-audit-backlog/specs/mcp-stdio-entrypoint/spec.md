# Delta for MCP Stdio Entrypoint

## ADDED Requirements

### Requirement: Research Startup Preflights Terminal Usability Safely

Research startup MUST prove the terminal initializes. Failure MUST be actionable. Every path MUST release the session and any process it started before lazy serving; cleanup failure MUST fail closed.

#### Scenario: Installed but broken terminal is refused

- GIVEN an installed terminal that cannot initialize
- WHEN startup preflights it
- THEN serving stops with an initialization error

#### Scenario: Successful preflight leaves no collision

- GIVEN a usable terminal
- WHEN preflight completes
- THEN it leaves no session or process and serving stays lazy
