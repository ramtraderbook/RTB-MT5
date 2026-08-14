# Delta for Frontend API Client

## MODIFIED Requirements

### Requirement: Typed response interfaces

The system MUST type campaign schema and activation, readiness and binding, drive jobs, export, authoring guidance, and existing responses. Names, enums, and nullable-versus-optional semantics MUST match backend contracts; absent optional creation values MUST be omitted.

(Previously: workflow contracts were not included.)

#### Scenario: Contract parity
- GIVEN a workflow model with an absent optional field
- WHEN serialized and parsed
- THEN its typed values match and the absent key is not emitted as `null`

#### Scenario: Invalid lifecycle value
- GIVEN a response contains an unsupported job state
- WHEN parsed
- THEN validation fails closed without producing a typed workflow result
