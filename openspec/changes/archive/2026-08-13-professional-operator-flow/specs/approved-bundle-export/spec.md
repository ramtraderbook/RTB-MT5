# Approved Bundle Export Specification

## Requirements

### Requirement: Confined idempotent export

The system SHALL export only approved frozen packages under the configured root using closed arguments. It MUST NOT overwrite divergent content, mutate evidence, install into terminals, or operate them; an identical existing bundle SHALL return its verified path.

#### Scenario: Unsafe export
- GIVEN an unapproved package, escaping destination, or conflicting content
- WHEN export is requested
- THEN it fails closed without changing files or evidence

#### Scenario: Approved export
- GIVEN a valid frozen approved package
- WHEN export is requested
- THEN its verified copyable bundle path is returned under the approved root
