# Delta for Parameter-Sensitivity Robustness
## ADDED Requirements
### Requirement: Grid Points Have Canonical Evidence
Points MUST persist context, report, and stage binding. Gates MUST revalidate; retries MUST reuse them.
#### Scenario: Inconsistent
- GIVEN metrics disagree
- WHEN gating
- THEN mutation is refused
#### Scenario: Resume
- GIVEN persisted points
- WHEN resuming
- THEN only missing points run
