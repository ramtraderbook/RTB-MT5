# Natural-Language Research Request Specification

## Purpose

Convert operator instructions into provider-neutral, auditable research contracts.

## Requirements

### Requirement: Typed Request Before Generation

The system MUST preserve the original instruction and hash, normalize it into a versioned `StrategyRequest`, and produce a validated `StrategyDesign` before MQL5 generation. Assumptions and unresolved ambiguities MUST be explicit; deterministic validators, not an AI provider, MUST decide admissibility.

#### Scenario: Complete instruction

- GIVEN an instruction contains sufficient strategy and risk constraints
- WHEN interpretation completes
- THEN the original, typed request, assumptions, and validated design are linked immutably

#### Scenario: Material ambiguity

- GIVEN an instruction omits information required by deterministic contracts
- WHEN interpretation completes
- THEN the request pauses with typed clarification needs and no code is generated

### Requirement: Provider Neutrality

Callers MUST inject interpretation and generation dependencies. Persisted lineage MAY record provider/model metadata but MUST NOT require or select a concrete provider or model.

#### Scenario: Equivalent injected provider

- GIVEN a conforming alternate provider adapter
- WHEN it returns the same normalized artifacts
- THEN downstream deterministic behavior is unchanged

