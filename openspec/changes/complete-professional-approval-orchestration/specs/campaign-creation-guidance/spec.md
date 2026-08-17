# Delta for Campaign Creation Guidance

## MODIFIED Requirements

### Requirement: Safe Guided Creation

The system SHALL provide a backend-derived creation schema, omit absent optional values, preview immutable limits, robustness axes, and historical OOS windows, and require confirmation. Profile-bound creation MUST select a compatible immutable profile produced by bootstrap/doctor, show field provenance and blockers, and MUST NOT accept raw profile JSON. Creation and binding MUST remain separate, and open MCP sessions MUST be reported as requiring restart.

(Previously: guided creation required immutable previews but still permitted manual raw execution-profile JSON entry.)

#### Scenario: Invalid or partially activated creation
- GIVEN an invalid pin or a campaign created without binding activation
- WHEN the result is displayed
- THEN no invalid campaign is created, while successful creation and failed activation remain distinct with recovery guidance

#### Scenario: Confirmed profile-bound creation
- GIVEN schema-valid values and a compatible stored profile are confirmed
- WHEN creation succeeds with activation
- THEN the campaign binds that exact profile identity and next-session guidance is displayed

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
