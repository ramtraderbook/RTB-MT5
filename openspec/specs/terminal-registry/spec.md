# terminal-registry Specification

## Purpose

Config-driven registry of terminal definitions (`config/`) with declared mode, validated at load time. Configs hold only path, mode, and identifier — no credentials.

## Requirements

### Requirement: Config Schema Excludes Credentials

Terminal configs MUST contain only `path`, `mode`, and `identifier`. Credentials MUST be sourced from environment/secret store, never from `config/`.

#### Scenario: Reject credential fields in config

- GIVEN a terminal config file containing a password/login/secret field
- WHEN the registry loads it
- THEN loading fails with a schema validation error

### Requirement: Registry Loads and Validates the Four Defined Terminals

The registry MUST load `research_01`, `research_02` (mode `research`) and `darwinex_demo`, `darwinex_real` (mode `audit_readonly`).

#### Scenario: Load all four terminals with correct modes

- GIVEN the four terminal configs in `config/`
- WHEN the registry loads
- THEN it returns 4 entries with `research_01`/`research_02` = `research` and `darwinex_demo`/`darwinex_real` = `audit_readonly`

### Requirement: Registry Tolerates Non-Installed Terminal Paths

The registry MUST validate schema and mode but MUST NOT require the declared terminal path to exist on the filesystem.

#### Scenario: Path not present on disk still loads

- GIVEN a valid config whose `path` does not exist on this machine
- WHEN the registry loads it
- THEN the terminal entry loads successfully with no filesystem-presence check performed

### Requirement: Registry Rejects Invalid Schema or Mode

The registry MUST reject configs with missing required fields or a mode outside `research`/`audit_readonly`.

#### Scenario: Unknown mode rejected

- GIVEN a config with `mode: "live"`
- WHEN the registry loads it
- THEN loading fails with a validation error and no terminal entry is created

#### Scenario: Missing required field rejected

- GIVEN a config missing `identifier`
- WHEN the registry loads it
- THEN loading fails with a validation error
