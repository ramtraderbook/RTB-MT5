# Delta for Experiment Tracking

## ADDED Requirements

### Requirement: Complete Trial Observation

Tracking SHOULD expose every persisted trial, its parameters, metrics, verdict, and total search count without becoming a source of truth. Missing tracking MUST NOT alter persisted evidence or approval.

#### Scenario: Multi-trial optimization

- GIVEN a candidate has several persisted trials
- WHEN its run is observed
- THEN each trial and the total search cost are linked to the candidate run

### Requirement: Structured Pipeline Events

The system MUST emit structured events for campaign, candidate, design, job, stage, attempt, duration, cost, outcome, and typed reason where known. Events MUST preserve deterministic results and MUST NOT expose secrets.

#### Scenario: Stage refusal

- GIVEN a gate refuses a candidate
- WHEN the event is emitted
- THEN identifiers, stage, attempt, outcome, and typed refusal reason are queryable

