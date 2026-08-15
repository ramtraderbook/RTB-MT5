# Autonomous Research Loop Specification

## Purpose

Orchestrate one System A design through existing generation, minting, and evaluation.

## Requirements

### Requirement: Provider-Neutral Research Lifecycle

The external terminal/TUI agent MUST own interpretation and continuation through MCP. RTB-MT5 MUST validate and persist each supplied artifact, run unchanged deterministic generation/evaluation contracts, and MUST NOT select or invoke a provider/model. `AUTOMATIC` means the external agent continues the tool sequence until a durable stop; `STAGED` means it stops after each durable checkpoint.

(Previously: an application service accepted injected interpretation/generation dependencies and sequenced the request.)

#### Scenario: Automatic agent continuation

- GIVEN a valid automatic request and research target
- WHEN the terminal agent follows MCP outcomes
- THEN it continues until terminality, clarification, failure, or inconclusive outcome

#### Scenario: Fresh typed design

- GIVEN the agent supplies a valid design
- WHEN deterministic processing starts
- THEN registration, generation, minting, and dispatch use existing guarded contracts

#### Scenario: Staged agent pause

- GIVEN a staged request
- WHEN one stage commits
- THEN MCP returns the checkpoint and the server starts no next stage itself

#### Scenario: Boundary failure

- GIVEN invalid artifacts, exhausted generation, ambiguity, or an audit target
- WHEN a tool handles it
- THEN progression stops before forbidden effects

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

The execution mode and completed artifacts MUST be persisted. Every MCP call MUST re-read them, MUST NOT repeat committed effects, and MUST leave continuation to the external agent.

(Previously: application orchestration resumed the next stage.)

#### Scenario: Resume staged request

- GIVEN a staged request with a committed design
- WHEN the agent advances it
- THEN interpretation is not repeated and only the next valid transition may commit
