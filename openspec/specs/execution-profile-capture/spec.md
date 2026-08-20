# Execution Profile Capture Specification

## Purpose

Create safe immutable tester profiles from owned observations and honest declarations.

## Requirements

### Requirement: Field-Level Provenance Is Immutable

Each canonical field MUST record value, source kind (`observed` or `declared`), source identity, capture time, and verification status. MT5-observable facts MUST come from owned read-only observation; unattestable costs, slippage, session/timezone meaning, cache proof, and effective tester state MUST require explicit declarations and MUST NOT be guessed.

#### Scenario: MT5 cannot attest a required field
- GIVEN discovery cannot verify a required execution assumption
- WHEN capture is finalized without a declaration
- THEN no usable profile is produced and the blocker identifies that field

### Requirement: Overrides Create New Identity

A bound or used profile MUST NOT be edited or deleted. A manual correction MUST create a new canonical profile identity plus an append-only supersession record preserving old and new values, provenance, reason, and actor declaration.

#### Scenario: Operator corrects a captured field
- GIVEN an immutable profile contains an incorrect observed value
- WHEN the operator declares a correction
- THEN a new profile is created and prior campaigns remain bound to the original

### Requirement: Capture Respects Process Ownership

Profile discovery MUST run only through an ownership-contained research-terminal operation and MUST clean up only its owned process tree. FastAPI and the frontend MUST NOT initialize MT5, import the tester launch layer, kill discovered processes, or infer ownership.

#### Scenario: Foreign terminal is present
- GIVEN discovery observes an unowned terminal process
- WHEN capture is requested
- THEN it refuses to use or terminate that process and reports a precise blocker

### Requirement: Bootstrap and Doctor Are Honest

One bootstrap/doctor entrypoint MUST validate the locked Python environment, database/schema, terminal registry, MCP binding, pipeline configuration, profile completeness, and ownership-safe terminal readiness. It MUST emit a reusable profile artifact only when all required facts are observed or declared.

#### Scenario: Local setup is incomplete
- GIVEN any required dependency, binding, terminal, or profile field is unresolved
- WHEN doctor runs
- THEN it exits non-successfully with actionable blockers and claims no readiness

### Requirement: Projections Are Read-Only

API and frontend profile views MUST project stored profiles, provenance, compatibility, and blockers only. They MAY select an existing immutable profile during sanctioned campaign creation, but MUST NOT perform discovery, edit evidence, or drive tester work.

#### Scenario: Guided creation selects a profile
- GIVEN doctor produced compatible immutable profiles
- WHEN the operator creates a campaign in the frontend
- THEN the UI selects a stored identity and displays provenance without accepting raw profile JSON
