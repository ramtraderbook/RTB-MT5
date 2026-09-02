# Campaign Creation Guidance Specification

## Requirements

### Requirement: Safe guided creation

The system SHALL provide a backend-derived creation schema, omit absent optional values, preview immutable limits, robustness axes, historical OOS windows, and the staged-fidelity policy, and require confirmation. For profile-bound creation it MUST show Model 1 M1-OHLC screening, Model 4 decisive/downstream fidelity, fixed shortlist `K`, and policy versions; select a compatible immutable profile; show provenance/blockers; and MUST NOT accept raw profile JSON. Creation and binding MUST remain separate. An open research MCP session MAY switch immediately through its own `bind_campaign`; React/HTTP MUST publish the binding for the next start, and restart guidance is a fallback only when no live session is being rebound.

(Previously: creation did not preview the immutable staged-search contract and permitted raw execution-profile JSON.)

#### Scenario: Invalid or unbound creation
- GIVEN an invalid pin or a campaign created without a successful explicit binding
- WHEN the result is displayed
- THEN no invalid campaign is created, while successful creation and failed binding remain distinct with recovery guidance

#### Scenario: Confirmed creation
- GIVEN schema-valid values and a compatible stored profile are confirmed
- WHEN creation succeeds
- THEN the campaign is created without activation or binding, and the result reports the exact selected profile identity with guidance to bind it explicitly later

#### Scenario: No compatible profile exists
- GIVEN doctor has not produced a compatible complete profile
- WHEN profile-bound creation is opened
- THEN precise blockers are shown and raw JSON cannot bypass them

### Requirement: Operator Surfaces Do Not Own Tester Work

The API and frontend MUST only project stored profiles, provenance, readiness, and dossier data. They MUST NOT discover MT5 state, launch decisive runs directly, edit evidence, or embed an LLM/provider; driving MUST continue through the sanctioned standard-driver handoff.

#### Scenario: Frontend displays readiness
- GIVEN stored readiness contains an MT5 or evidence blocker
- WHEN the campaign view loads
- THEN it renders that blocker without connecting to MT5 or mutating research state
