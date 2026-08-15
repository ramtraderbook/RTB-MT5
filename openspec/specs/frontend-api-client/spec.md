# Frontend API Client Specification

## Purpose

A typed TypeScript client (`frontend/src/api/`) over the current FastAPI
contract: hand-written interfaces mirroring every pydantic response model,
routed exclusively through the Vite dev-proxy, mapping the HTTP status
taxonomy to typed results/errors, with a mockable fetch boundary for tests.

## Requirements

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

### Requirement: Dev-proxy-only network path

The client MUST issue every API call as a relative `/api/...` request
resolved by the Vite dev-proxy to `http://127.0.0.1:8010`, and the proxy
config MUST NOT set `changeOrigin: true`, so the forwarded `Host` header
stays loopback-compliant for `TrustedHostMiddleware`.

#### Scenario: Proxy forwards same-origin request

- GIVEN the frontend dev server is running with the configured proxy
- WHEN a client call targets `/api/campaigns`
- THEN the request is forwarded to `http://127.0.0.1:8010/campaigns` with
  Host left loopback-compliant
- AND no direct cross-origin fetch to port 8010 is ever made (no CORS
  exists on the backend)

### Requirement: HTTP status taxonomy mapping

The client MUST map API responses to typed results/errors: 200
(including a persisted `BLOCKED` audit verdict) is a successful typed
result, never an error; 403 maps to a wrong-mode error; 404 maps to a
not-found error; 422 maps to a validation error; 502/503 and any other 5xx
map to a generic "backend unavailable" error built ONLY from `status` and
the handled-exception `error` field — the generic `detail` string MUST
NEVER be parsed for structured information.

#### Scenario: 200 with BLOCKED verdict is a success result

- GIVEN `POST /audits/run` returns 200 with `verdict: "BLOCKED"`
- WHEN the client parses the response
- THEN it returns a successful typed `AuditResultResponse` including
  `blocked_reason`, not an error

#### Scenario: 5xx detail is never parsed

- GIVEN the backend returns 503 with a generic `detail` string
- WHEN the client handles the error response
- THEN it surfaces a fixed "backend unavailable" message derived from
  `status`/`error` only
- AND it does not read or display the `detail` field content

#### Scenario: 404 and 422 map to distinct typed errors

- GIVEN `GET /candidates/{id}` returns 404, or `POST /audits/run` returns
  422 for invalid window bounds
- WHEN the client handles either response
- THEN it returns a distinctly typed not-found error, or a validation
  error carrying field-level detail when present

### Requirement: Mockable fetch boundary

The client MUST expose its network calls through a single fetch
abstraction that tests can substitute without a live backend or network
access.

#### Scenario: Test substitutes fetch

- GIVEN a unit test supplies a mock fetch implementation
- WHEN a client function under test executes
- THEN it parses the mocked response through the same typed-result path
  used against a live backend

### Requirement: Typed interpretation contracts

The client MUST type and validate dossier, attempt history, lineage, comparison, limitations, provenance, and stage-status projections, preserving nullability and legacy fields safely.

#### Scenario: Legacy response

- GIVEN a valid projection with unavailable fields
- WHEN the client validates it
- THEN nulls and explicit statuses are preserved
- AND malformed status or provenance values are rejected

### Requirement: Validated visualization contract

The client MUST validate typed version, axes, curves, units, bounds, and provenance, rejecting non-finite, misaligned, oversized, malformed, or unsupported payloads without transformation.

#### Scenario: Invalid payload is unavailable

- GIVEN a payload violates any artifact invariant
- WHEN the client validates it
- THEN validation fails closed and no chart-ready values are produced

### Requirement: Costly Action Exclusivity

The client MUST allow at most one in-flight request per action context and MUST reuse a stable idempotency key for retries whose intent is unchanged.

#### Scenario: Retry after transport loss

- GIVEN response delivery fails after server admission
- WHEN the client retries unchanged intent
- THEN it sends the same idempotency key and does not create duplicate work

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
