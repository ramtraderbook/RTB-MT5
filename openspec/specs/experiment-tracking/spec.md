# Experiment Tracking Specification

## Purpose

`rtb.tracking` is a non-invasive observer library logging
already-computed campaign evidence (`Candidate`, `Campaign`, `Strategy`,
gate records, `MonteCarloResult.to_dict()`) to MLflow for cross-run
comparison. Pure translation only — no engine/gate edits, no
determinism impact. The candidate driver now supports optional, fail-open
tracking after approval; omitting tracking preserves the no-import/no-MLflow
path. The demonstration driver remains available for isolated use.

Non-goals: mandatory tracking, MLflow Model Registry, sqlite
tracking backend, UI beyond `mlflow ui` against the local store.

## Requirements

### Requirement: Optional Driver Observation Fails Open

The candidate driver MAY log an approved candidate when a caller supplies a
tracking configuration. It MUST log only persisted evidence after the terminal
decision and MUST warn-and-continue on any tracking failure. Tracking omitted
MUST execute no MLflow import or call.

#### Scenario: Tracking cannot change approval

- GIVEN an approved candidate and a configured tracking function that raises
- WHEN the driver emits tracking
- THEN the candidate remains approved and the pipeline outcome is unchanged

### Requirement: Non-invasive translation only

The system MUST log only already-computed objects returned by existing
gates/records; it MUST NOT mutate engine, gate, or robustness module
state, and MUST NOT alter a deterministic run's inputs or outputs.

#### Scenario: Logging does not touch gate modules

- GIVEN a completed evidence record returned by an existing gate
- WHEN `rtb.tracking` logs it to MLflow
- THEN no gate/engine module state is mutated and the gate's return
  value is unchanged

#### Scenario: Logging does not perturb determinism

- GIVEN the same gate chain runs twice, once with tracking and once
  without
- WHEN both runs complete
- THEN the computed evidence is identical between the two runs

### Requirement: Run and experiment granularity

The system MUST create exactly one MLflow run per `Candidate` and MUST
group runs under one MLflow experiment per campaign/strategy.

#### Scenario: One run per candidate

- GIVEN a candidate with OOS, walk-forward, sensitivity, and
  Monte-Carlo evidence
- WHEN the evidence chain is logged
- THEN exactly one MLflow run holds all four evidence sub-records

#### Scenario: Runs grouped by campaign/strategy

- GIVEN two candidates from the same campaign
- WHEN both are logged
- THEN both runs appear under the same MLflow experiment

### Requirement: Deterministic run identity via `run_hash()`

The system MUST derive run identity by reusing the existing
`run_hash()` convention (canonical JSON, `sort_keys`, `repr()` floats)
and MUST NOT introduce a second hashing scheme.

#### Scenario: Identical inputs produce identical identity

- GIVEN unchanged candidate/binding content logged twice
- WHEN `run_hash()` is computed both times
- THEN the identity value is identical

#### Scenario: Content difference changes identity

- GIVEN a candidate's params or metrics differ between two calls
- WHEN `run_hash()` is computed for each
- THEN the identity values differ

### Requirement: VERBATIM artifact serialization discipline

The system MUST log artifacts using the same VERBATIM-`*_json` fields
and `repr()`-float discipline as `manifest.py`'s `build_manifest()`,
with no re-serialization before logging.

#### Scenario: Manifest fields logged verbatim

- GIVEN a `build_manifest()` output for a candidate
- WHEN it is logged as an MLflow artifact
- THEN every `*_json` field is byte-identical and every float is the
  same `repr()` string as the manifest

### Requirement: Local, gitignored tracking store

The system MUST configure MLflow's tracking URI to a local file store
under gitignored `backend/var/mlruns/` and MUST NOT allow MLflow's
default `./mlruns` at the repository root.

#### Scenario: Tracking writes land under `backend/var/mlruns/`

- GIVEN the library runs from any working directory in the repo
- WHEN a run is logged
- THEN data lands under `backend/var/mlruns/` and no root `mlruns/` is
  created

### Requirement: Safety surface unchanged

The system MUST introduce no trade/order-mutation surface, no
`Capability`/`MODE_CAPABILITIES` change, and no schema/migration/
golden-hash change; the whole-tree source-scan MUST stay green.

#### Scenario: Source-scan passes over the new package

- GIVEN `rtb.tracking` is added under `backend/src/rtb/`
- WHEN the structural source-scan test runs over the whole tree
- THEN no forbidden MT5 trade symbol is found and no engine/gate/
  schema/hash file shows a diff

### Requirement: Demonstration driver proves end-to-end logging

The system MUST ship a manual/test-style driver, mirroring
`test_campaign_integration.py`'s gate-chaining, logging a full
candidate evidence chain against real gate results. It MUST NOT be
represented as live-pipeline auto-instrumentation.

#### Scenario: Driver logs a full evidence chain

- GIVEN the driver runs the same gate chain as
  `test_campaign_integration.py`
- WHEN it completes
- THEN one MLflow run holds identity, params, all four evidence
  records, and the manifest artifact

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
