# Natural-Language Research Request Specification

## Purpose

Convert operator instructions into provider-neutral, auditable research contracts.

## Requirements

### Requirement: Typed Request Before Generation

The research MCP client MUST supply the original instruction, a typed versioned `StrategyRequest`, explicit assumptions and ambiguities, and a validated `StrategyDesign` before generation. RTB-MT5 MUST preserve the exact instruction hash, validate the supplied artifacts deterministically, and link request and design immutably; it MUST NOT interpret the instruction itself.

(Previously: application-injected interpretation produced the typed request and design.)

#### Scenario: Complete terminal-authored request

- GIVEN a terminal LLM supplies complete typed artifacts
- WHEN research MCP admits them
- THEN the instruction, hash, request, assumptions, and design are linked immutably

#### Scenario: Material ambiguity

- GIVEN required meaning remains unresolved
- WHEN the typed request is submitted or advanced
- THEN a durable clarification checkpoint is returned and no design or code is generated

### Requirement: Provider Neutrality

RTB-MT5 MUST NOT construct or call an LLM provider, require provider/model configuration, or store provider secrets. Any compatible terminal/TUI LLM MAY reason externally and use the same MCP contract; persisted provider/model metadata MAY be supplied as non-authoritative provenance.

(Previously: application callers injected interpretation and generation dependencies.)

#### Scenario: Compatible terminal client

- GIVEN any conforming TUI LLM connects through MCP
- WHEN it supplies equivalent typed artifacts
- THEN deterministic downstream behavior is unchanged without application provider configuration

#### Scenario: Provider-free startup

- GIVEN no model, API key, or provider adapter is configured
- WHEN API or MCP starts
- THEN startup succeeds and RTB-MT5 makes no LLM call
