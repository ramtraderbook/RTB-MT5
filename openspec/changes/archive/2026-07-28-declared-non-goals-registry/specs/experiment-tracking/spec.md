# Delta for experiment-tracking

## ADDED Requirements

### Requirement: Declared Scope Boundary — Re-Log Deduplication

`log_candidate_run()` creates a new MLflow run on every call; logging the
same candidate twice yields two runs. This is a settled decision, not a
gap, and MUST be recorded in `docs/NON-GOALS.md` with its rationale and
its reversal condition. It MUST NOT be pinned by a test asserting the
absence of deduplication — that would have to be deleted by the change
that implements it.

The omission MUST remain cheap to reverse: the deterministic identity a
future dedup would key on already exists as the `rtb.run_hash` tag
written on every run (requirement "Deterministic run identity via
`run_hash()`"). Any change to run identity MUST preserve that property,
so no new identity scheme has to be invented if dedup is later added.

The boundary holds only while the tracking store stays an observational
side channel — written to, never read from, by any gate or engine. A
change that makes any decision depend on stored runs reopens this
decision, because a duplicate run would then be able to mislead.

#### Scenario: Re-logging the same candidate creates a second run

- GIVEN a candidate that has already been logged
- WHEN `log_candidate_run()` is called again with the same inputs
- THEN a new MLflow run is created rather than the prior run being reused or updated
- AND both runs carry the same `rtb.run_hash` tag, so the duplication is detectable after the fact
