# Engineering Quality Gates Specification

## Purpose

Make builds reproducible and changes continuously verifiable.

## Requirements

### Requirement: Reproducible Dependency and CI Gates

Python dependencies MUST be locked reproducibly with integrity data. Windows CI MUST run the supported Python 3.14 backend tests, Ruff, frontend tests/lint/typecheck/build, package build/install, and migrations from empty and supported schemas. Real-MT5 tests MUST remain an isolated opt-in runner job.

#### Scenario: Ordinary pull request

- GIVEN a change without MT5 credentials or terminal state
- WHEN CI runs
- THEN every deterministic gate executes and the opt-in MT5 job is clearly skipped

#### Scenario: Lock drift

- GIVEN declared dependencies and the lock disagree
- WHEN CI validates reproducibility
- THEN the build fails before release

### Requirement: Gradual Static Typing

Static typing MUST be introduced through explicit, expanding module scopes and MUST NOT claim unchecked modules are covered.

#### Scenario: Typed scope regression

- GIVEN a module belongs to the enforced scope
- WHEN its type check fails
- THEN CI fails with that module identified

