# Pipeline Drive Jobs Specification

## Requirements

### Requirement: Durable exclusive drive

The system SHALL persist normalized requests, process identity, output, exit result, and `queued`, `running`, `succeeded`, `refused`, `failed`, or `lost` state; reconcile restarts; and prevent concurrent drives per terminal. It MUST require explicit OOS confirmation when applicable without bypassing ownership, pin, state, terminal, or write-once guards.

#### Scenario: Unconfirmed or lost drive
- GIVEN OOS confirmation is absent or a recorded process cannot be verified after restart
- WHEN drive admission or reconciliation runs
- THEN no unconfirmed process starts and unverifiable work becomes `lost` without inferred success

#### Scenario: Drive completes
- GIVEN a valid confirmed request and available terminal
- WHEN its process completes
- THEN the durable job records output, exit result, and terminal state
