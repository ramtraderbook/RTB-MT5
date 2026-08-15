# Delta for Frontend API Client

## MODIFIED Requirements

### Requirement: Typed Response Interfaces

The system MUST type research requests/stages, campaign schema, readiness/binding, drive jobs, export, audit, dossier, and existing responses. Names, enums, attribution identifiers, idempotency keys, and nullable-versus-optional semantics MUST match backend contracts; absent optional values MUST be omitted.

(Previously: research-request, attribution, and idempotency contracts were absent.)

#### Scenario: Contract parity

- GIVEN a workflow model with an absent optional field
- WHEN serialized and parsed
- THEN typed values match and the absent key is not emitted as `null`

#### Scenario: Invalid attribution

- GIVEN a response identifies a different candidate than the submitted action
- WHEN parsed against the action context
- THEN validation fails closed without publishing the result

#### Scenario: Invalid lifecycle value

- GIVEN a response contains an unsupported job or request state
- WHEN parsed
- THEN validation fails closed without producing a typed workflow result

## ADDED Requirements

### Requirement: Costly Action Exclusivity

The client MUST allow at most one in-flight request per action context and MUST reuse a stable idempotency key for retries whose intent is unchanged.

#### Scenario: Retry after transport loss

- GIVEN response delivery fails after server admission
- WHEN the client retries unchanged intent
- THEN it sends the same idempotency key and does not create duplicate work
