# tester-launch-guard Specification

## Purpose

Single fail-closed choke-point that authorizes every terminal64.exe/metaeditor64.exe spawn (compile and backtest). Consumes `terminal-registry` (mode) and `terminal-permissions` (capability) from Phase 1, unchanged. Non-negotiable: this guard exists and is enforced before any launch capability ships.

## Requirements

### Requirement: Only `research`-Mode Terminals May Be Launched

The guard MUST authorize a launch (compile or backtest) only when the target terminal's registry entry has mode `research`. Any other mode, including `audit_readonly`, MUST be refused.

#### Scenario: research terminal authorized

- GIVEN `research_01` registered with mode `research`
- WHEN the guard evaluates a backtest launch request for `research_01`
- THEN the guard returns authorized and the launch may proceed

#### Scenario: audit_readonly terminal refused

- GIVEN `darwinex_demo` registered with mode `audit_readonly`
- WHEN the guard evaluates a compile or backtest launch request for `darwinex_demo`
- THEN the guard refuses with a clear error naming the mode violation, and no subprocess is spawned

#### Scenario: audit_readonly real terminal refused

- GIVEN `darwinex_real` registered with mode `audit_readonly`
- WHEN the guard evaluates any launch request for `darwinex_real`
- THEN the guard refuses; this holds unconditionally, with no override path

### Requirement: Unknown or Ambiguous Targets Fail Closed

The guard MUST refuse launch when the target cannot be resolved to a single unambiguous `research`-mode registry entry.

#### Scenario: unregistered terminal refused

- GIVEN a terminal identifier not present in the registry
- WHEN the guard evaluates a launch request for that identifier
- THEN the guard refuses with an "unknown terminal" error and no subprocess is spawned

#### Scenario: registry lookup error refused

- GIVEN the registry raises an error or returns no result while resolving mode
- WHEN the guard evaluates a launch request
- THEN the guard refuses rather than defaulting to authorized

### Requirement: Path Prefix Is a Defense-in-Depth Check

In addition to the mode check, the guard MUST verify the resolved terminal executable path lies under a configured research-terminal path prefix before authorizing.

#### Scenario: research-mode entry with out-of-prefix path refused

- GIVEN a registry entry with mode `research` but a path outside the configured research path prefix
- WHEN the guard evaluates a launch request for that entry
- THEN the guard refuses, citing the path-prefix mismatch, even though mode passed

### Requirement: Single Choke Point — No Direct Spawn Elsewhere

All process spawning of terminal64.exe or metaeditor64.exe MUST route through this guard. No other module MAY invoke these executables directly.

#### Scenario: structural scan finds no bypass

- GIVEN the full backend source tree
- WHEN a structural/source-scan test searches for `terminal64.exe` or `metaeditor64.exe` spawn calls outside the guard's choke-point module
- THEN zero matches are found; the test fails the build if any direct spawn exists

### Requirement: Research Terminals Must Not Carry Live Credentials (Operational)

Research terminals used for compile/backtest MUST NOT have live-account credentials configured. This is an operational/documentation constraint; the guard code SHOULD perform best-effort detection where credential state is inspectable, but MUST NOT claim to guarantee absence of profile-embedded credentials it cannot inspect.

#### Scenario: documented operational constraint

- GIVEN the research-terminal setup documentation
- WHEN an operator provisions a research terminal
- THEN the documentation states live-account credentials MUST NOT be configured on it, as a precondition independent of code enforcement
