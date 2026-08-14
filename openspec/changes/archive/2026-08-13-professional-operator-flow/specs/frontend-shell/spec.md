# Delta for Frontend Shell

## ADDED Requirements

### Requirement: Truthful operator path

The shell SHALL guide schema-driven creation, readiness, next-start binding, drive progress, export, and authoring assistance. Raw robustness JSON MUST NOT be primary. Irreversible actions MUST disclose consequences and require confirmation; asynchronous and MCP/process states MUST remain truthful, with no kill controls or installation claims.

#### Scenario: Refused drive
- GIVEN a drive reports `refused` before candidate progress
- WHEN the view updates
- THEN refusal and recovery are shown instead of indefinite polling or inferred success

#### Scenario: Approved export succeeds
- GIVEN an approved bundle is prepared
- WHEN the result renders
- THEN its copyable path is shown without claiming installation or trading
