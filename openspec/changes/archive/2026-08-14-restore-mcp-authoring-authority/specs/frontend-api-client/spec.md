# Delta for Frontend API Client

## ADDED Requirements

### Requirement: Research Request Client Is Projection-Only

The frontend client MUST type and validate request, checkpoint, ambiguity, outcome, mode, and request-to-design projections. It MUST expose no request submit, interpret, or advance method and MUST preserve absent legacy attribution.

#### Scenario: Current request projection

- GIVEN a valid request response
- WHEN the client parses it
- THEN typed monitoring data is returned without mutation capability

#### Scenario: Legacy attribution

- GIVEN request-to-design attribution is absent
- WHEN the response is parsed
- THEN absence remains valid and is not synthesized

#### Scenario: Unsupported lifecycle value

- GIVEN a response contains an unknown request state
- WHEN validation runs
- THEN parsing fails closed
