# Autonomous Research Loop Specification

## Purpose

Orchestrate one System A design through existing generation, minting, and evaluation.

## Requirements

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

### Requirement: Resume Uses Persisted Truth

Invocations MUST freshly read state. DRAFTED MAY repeat generation; GENERATED MUST skip registration, generation, and minting; terminal candidates MUST return persisted classification without redispatch. Pre-mint failure MUST leave DRAFTED without a candidate.

#### Scenario: Crash spans the mint boundary
- GIVEN a crash with workspace artifacts but no committed mint
- WHEN restarted
- THEN orchestration MUST resume DRAFTED
- BUT a committed mint MUST resolve the existing candidate without reminting

#### Scenario: Evaluation was interrupted
- GIVEN interruption after committed candidate-stage evidence
- WHEN restarted
- THEN the driver MUST resume without repeating completed write-once gates

### Requirement: Handoff Ownership Is Atomic

Concurrent invocations MUST create at most one candidate and durable handoff claim. Only its owner MAY dispatch; losers MUST re-read and return the result or typed conflict. Durable effects define exactly-once. After ambiguous crashes, driver re-entry MAY use existing resumability.

#### Scenario: Mint and dispatch race
- GIVEN two invocations race for one DRAFTED design
- WHEN one commits mint and ownership
- THEN exactly one candidate and active dispatch MUST exist

### Requirement: Resume Preserves Chosen Mode

The execution mode and completed stage artifacts MUST be persisted. Resume MUST re-read them and MUST NOT repeat committed write-once effects.

#### Scenario: Resume staged request

- GIVEN a staged request with a committed design
- WHEN the next stage is advanced
- THEN design interpretation is not repeated and execution continues from persisted truth
