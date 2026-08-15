# Delta for Autonomous Research Loop

## MODIFIED Requirements

### Requirement: Provider-Neutral Research Lifecycle

The service MUST accept a validated natural-language research request or design, explicit identities/inputs, execution mode (`automatic` or `staged`), and injected dependencies. It MUST use bounded generation, authoritative minting, deterministic validation, and candidate-driver contracts. It MUST NOT select a provider/model, construct trading, target `audit_readonly`, or bypass write-once gates.

(Previously: the lifecycle accepted one complete design and had no automatic-or-staged request mode.)

#### Scenario: Automatic request completes safely

- GIVEN a valid request, research target, and conforming injected dependencies
- WHEN automatic execution runs
- THEN it advances through resumable stages until a terminal, clarification, or inconclusive outcome

#### Scenario: Fresh design completes safely

- GIVEN a valid design, approved research target, and conforming injected dependencies
- WHEN automatic execution runs
- THEN registration, generation, minting, and dispatch use existing guarded contracts

#### Scenario: Staged request pauses

- GIVEN a valid request configured for staged execution
- WHEN the current stage commits its artifacts
- THEN the service returns the persisted checkpoint without starting the next stage

#### Scenario: Boundary failure stops progression

- GIVEN exhausted generation, infrastructure failure, ambiguity, or an `audit_readonly` target
- WHEN handled
- THEN typed refusal or pause semantics apply before any forbidden progression

## ADDED Requirements

### Requirement: Resume Preserves Chosen Mode

The execution mode and completed stage artifacts MUST be persisted. Resume MUST re-read them and MUST NOT repeat committed write-once effects.

#### Scenario: Resume staged request

- GIVEN a staged request with a committed design
- WHEN the next stage is advanced
- THEN design interpretation is not repeated and execution continues from persisted truth
