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

### Requirement: Ingestion Is Idempotent Per Run Identity

The system MUST compute a run identity from `strategy_id + magic_number + hash(params/report content)`. Re-ingesting a report that produces the same run identity MUST NOT create a duplicate `backtests` row or duplicate `deals` rows (upsert or no-op). A report whose params, dates, or content differ MUST be treated as a distinct new run.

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
