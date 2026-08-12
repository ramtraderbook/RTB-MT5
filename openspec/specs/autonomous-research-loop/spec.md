# Autonomous Research Loop Specification

## Purpose

Orchestrate one System A design through existing generation, minting, and evaluation.

## Requirements

### Requirement: Provider-Neutral Research Lifecycle

The service MUST accept one design, explicit identities/inputs, and injected dependencies. It MUST use existing bounded generation, authoritative minting, and candidate-driver contracts. It MUST NOT select a model/provider, construct trading, target `audit_readonly`, invoke subprocesses, or add retries.

#### Scenario: Fresh design completes safely
- GIVEN an absent valid design, approved research target, and conforming injected generator
- WHEN the service runs
- THEN it MUST register, generate, mint one `GENERATED` candidate, dispatch it, and return the terminal outcome without provider-specific defaults

#### Scenario: Boundary failure stops progression
- GIVEN exhausted generation, infrastructure failure, or an `audit_readonly` target
- WHEN handled
- THEN existing failure/refusal semantics MUST apply before mint or dispatch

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
