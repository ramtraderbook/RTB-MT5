# Campaign Creation Guidance Specification

## Requirements

### Requirement: Safe guided creation

The system SHALL provide a backend-derived creation schema, omit absent optional values, preview immutable limits, robustness axes, and historical OOS windows, and require confirmation. It MUST report creation and binding separately, explain that open MCP sessions require restart, and preflight frontend dependencies before disrupting healthy services.

#### Scenario: Invalid or partially activated creation
- GIVEN an invalid pin or a campaign created without binding activation
- WHEN the result is displayed
- THEN no invalid campaign is created, while successful creation and failed activation remain distinct with recovery guidance

#### Scenario: Confirmed creation
- GIVEN schema-valid values and a confirmed immutable preview
- WHEN creation succeeds with activation
- THEN the canonical pin is created and next-session guidance is displayed
