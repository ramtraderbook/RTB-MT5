# Delta for Frontend Shell

## MODIFIED Requirements

### Requirement: Audit-Trigger Form Invokes the Validated Endpoint Only

The form MUST submit and display the exact candidate identity captured at submission with terminal and window inputs. It MUST keep server validation authoritative, treat a 200 `BLOCKED` verdict as a result, and prevent another submission while the request is active.

(Previously: the displayed result could derive candidate identity from route state and submission exclusivity was unspecified.)

#### Scenario: Edited candidate differs from route

- GIVEN the route candidate differs from the validated form candidate
- WHEN the audit succeeds
- THEN the result is attributed only to the submitted candidate

#### Scenario: Duplicate click

- GIVEN an audit request is active
- WHEN the operator activates submit again
- THEN no second request is sent and the control exposes its busy state

#### Scenario: BLOCKED verdict displays as a result

- GIVEN the server persists `BLOCKED`
- WHEN the response returns 200
- THEN verdict and reason render as a successful audit result

#### Scenario: Server-side errors surface distinctly

- GIVEN the server returns a typed 4xx or 5xx response
- WHEN submission completes
- THEN the mapped error is displayed without duplicating server validation

## ADDED Requirements

### Requirement: Accessible Workflow-Oriented Shell

Navigation MUST follow Ideas, Campaigns, Authoring, Evaluation, Approved for Demo, and Audits. Views MUST provide semantic landmarks, keyboard focus, labelled controls, consistent status badges, and a pipeline timeline with state, next action, blockers, and OOS status. Technical evidence MUST remain progressively discoverable.

#### Scenario: Keyboard workflow

- GIVEN an operator uses only a keyboard
- WHEN navigating and starting a sanctioned action
- THEN focus order, labels, busy state, and resulting status are perceivable
