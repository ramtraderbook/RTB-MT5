# Monte Carlo Visualization Artifact Specification

## Purpose

Persist bounded original-run fan-chart evidence.

## Requirements

### Requirement: Versioned deterministic evidence

The system MUST generate one immutable candidate artifact from the original
seeded run containing version, trade-step axis, observed realized-balance,
p05/p10/p25/p50/p75/p90/p95 curves, 20–25 deterministic representative curves,
units, seed, complete config, canonical input hash, and engine/NumPy versions.
Identical inputs MUST produce byte-identical artifacts. Fewer than 20
simulations MUST be refused before matrix allocation; 20–24 simulations
preserve every path and larger runs store 25.

#### Scenario: Original run produces reproducible evidence

- GIVEN identical deals, config, seed, and versions
- WHEN Monte Carlo evaluation runs twice
- THEN artifacts are byte-identical and curves share the trade-step axis

#### Scenario: Reading never reconstructs evidence

- GIVEN an artifact is absent or partial
- WHEN any reader requests it
- THEN no simulation, interpolation, derivation, or path selection occurs

### Requirement: Bounded artifact

The artifact MUST enforce maximum steps, curves, points, bytes, and finite numbers before persistence.

#### Scenario: Oversized evidence is rejected

- GIVEN generated evidence exceeds any declared bound
- WHEN persistence is attempted
- THEN no artifact or Monte Carlo verdict is committed

### Requirement: Atomic immutable persistence

The artifact and Monte Carlo evidence MUST commit atomically and remain write-once. Unsupported, malformed, or mismatched artifacts MUST be unavailable without hiding aggregates.

#### Scenario: Transaction failure leaves no partial state

- GIVEN either artifact or Monte Carlo evidence persistence fails
- WHEN the transaction ends
- THEN neither record is committed

#### Scenario: Legacy evidence remains readable

- GIVEN a legacy candidate has no artifact
- WHEN its evidence is read
- THEN aggregate evidence remains visible and visualization is explicitly unavailable
