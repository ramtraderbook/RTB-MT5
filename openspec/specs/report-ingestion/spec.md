# report-ingestion Specification

## Purpose

Persists a Phase 2 `BacktestReport` (summary metrics + per-deal `TesterDeal` records) into the registry, linked to a strategy_id + magic_number, with idempotent re-ingestion and full per-deal granularity preservation.

## Requirements

### Requirement: A BacktestReport Is Persisted Linked to Strategy and Magic Number

The system MUST persist a parsed `BacktestReport`'s summary metrics as a `backtests` row and its deal list as `deals` rows, explicitly linked to a given `strategy_id` and `magic_number` supplied by the caller at ingest time (since `TesterDeal` itself carries no magic number).

#### Scenario: ingest a fresh report

- GIVEN a parsed `BacktestReport` with summary metrics and N deals
- AND a target strategy_id and magic_number
- WHEN the caller ingests the report
- THEN a `backtests` row is created linking the summary metrics to strategy_id + magic_number
- AND exactly N `deals` rows are created, each linked to the same `backtests` row

### Requirement: Ingestion Is Atomic

The `backtests` row and ALL of its `deals` rows MUST be persisted within a single transaction (see `storage-transactions`). A failure at any point during ingestion MUST leave neither the `backtests` row nor any of its `deals` rows committed — never a `backtests` row with zero or partial deals.

#### Scenario: mid-ingest failure leaves nothing committed

- GIVEN a parsed `BacktestReport` with N deals being ingested
- WHEN a simulated failure ("database is locked") occurs after the `backtests` row insert but before all `deals` rows are written
- THEN the transaction rolls back and neither the `backtests` row nor any `deals` row for that run exists afterward

#### Scenario: successful ingestion is all-or-nothing visible

- GIVEN ingestion of a report with N deals completes without error
- WHEN the caller reads the run back
- THEN the `backtests` row and all N `deals` rows are visible together — never one without the other

### Requirement: Ingestion Is Idempotent Per Run Identity

The system MUST compute a run identity from `strategy_id + magic_number + hash(params/report content)`. Re-ingesting a report that produces the same run identity MUST NOT create a duplicate `backtests` row or duplicate `deals` rows (upsert or no-op). A report whose params, dates, or content differ MUST be treated as a distinct new run. The idempotency short-circuit MUST only match a prior run that is COMPLETE (a `backtests` row together with its full `deals` set); it MUST NOT treat a bare `backtests` row lacking deals as satisfying idempotency.

#### Scenario: re-ingesting identical report is a no-op

- GIVEN a report already ingested for a given run identity
- WHEN the caller ingests the identical report (same strategy_id, magic_number, params, and content)
- THEN no new `backtests` row is created
- AND the deal count for that run is unchanged (no duplicate deals)

#### Scenario: distinct params produce a new run

- GIVEN a report already ingested for strategy_id S and magic_number M
- WHEN the caller ingests a report for the same strategy_id S and magic_number M but with different EA parameters or date range
- THEN a new `backtests` row is created with a distinct run identity
- AND its deals are stored separately from the prior run's deals

#### Scenario: idempotency check ignores an incomplete prior run

- GIVEN a run identity for which no complete prior run exists (defense-in-depth: the atomic ingestion requirement above prevents this state from arising, but the check does not trust that alone)
- WHEN the caller ingests a report for that run identity
- THEN ingestion proceeds as a fresh run rather than short-circuiting as a no-op

### Requirement: Per-Deal Granularity Is Fully Preserved

Ingestion MUST retain every field present in the parsed `TesterDeal` records (time, symbol, type, direction, volume, price, order_id, commission, swap, profit, balance, comment) without loss or aggregation, so stored deals round-trip against the parsed input.

#### Scenario: round-trip parity

- GIVEN a parsed `BacktestReport` with N deals carrying full field data
- WHEN the report is ingested and then the stored deals are read back for that run
- THEN the read-back deal count equals N
- AND each stored deal's fields match the corresponding parsed `TesterDeal` field-for-field

#### Scenario: deals are bound to the caller-supplied strategy/magic linkage

- GIVEN a parsed `BacktestReport` whose deals carry no magic number
- WHEN the caller ingests the report under strategy_id S and magic_number M
- THEN every stored deal for that run is associated with strategy_id S and magic_number M

### Requirement: Execution Provenance Is Atomic
Ingestion MUST atomically bind context and stage; conflicts MUST fail closed.
#### Scenario: Failure
- GIVEN report provenance
- WHEN writing fails
- THEN nothing commits
#### Scenario: Reuse
- GIVEN an identical run
- WHEN binding an empty stage
- THEN evidence is reused
