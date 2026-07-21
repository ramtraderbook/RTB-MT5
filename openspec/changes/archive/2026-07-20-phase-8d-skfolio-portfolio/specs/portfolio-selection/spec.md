# Portfolio Selection Specification

## Purpose

`rtb.portfolio` is a read-only, non-invasive library that turns an
approved package's ingested backtest deals into a monthly return series,
aligns N series into a return matrix, and runs a deterministic
minimum-variance selector recommending capital-allocation weights. It
never executes, places, or mutates trades/orders; it only reads via
`rtb.analytics`/`rtb.storage` and outputs weights + diagnostics.

## Requirements

### Requirement: Monthly return series construction

`build_return_series` MUST derive a monthly fractional-return series from
ingested deals: each month's return is `net_profit` (from
`compute_deal_analytics`'s `monthly_breakdown`) divided by the initial
deposit, recovered from the ingested `type="balance"` initial-deposit deal
row. Returns are non-compounded (fixed base = initial deposit throughout).
It MUST fail closed if the deposit row is absent.

#### Scenario: Deposit row present

- GIVEN ingested deals include a `type="balance"` initial-deposit row
- WHEN `build_return_series` is called
- THEN it returns monthly fractional returns as `net_profit / initial_deposit`

#### Scenario: Deposit row absent — fail closed

- GIVEN ingested deals have no `type="balance"` initial-deposit row
- WHEN `build_return_series` is called
- THEN it MUST raise rather than assume a default deposit

### Requirement: N-asset return-matrix alignment

`align_return_matrix` MUST align N assets' monthly series onto the
intersection of their covered month ranges into one T×N matrix, filling
in-window trade-free months with `0.0`. It MUST fail closed when the
intersection length is below a tunable minimum-overlap parameter
(sensible default).

#### Scenario: Overlapping series with a trade-free month

- GIVEN N series with overlapping ranges and one asset with a trade-free in-window month
- WHEN `align_return_matrix` is called
- THEN the matrix covers only the intersection, with that month filled `0.0`

#### Scenario: Insufficient overlap — fail closed

- GIVEN N series whose intersection is shorter than the minimum-overlap parameter
- WHEN `align_return_matrix` is called
- THEN it MUST raise rather than return an under-length matrix

### Requirement: Deterministic minimum-variance weight selection

The selector MUST wrap `skfolio.optimization.MeanRisk` configured as
`MeanRisk(objective_function=ObjectiveFunction.MINIMIZE_RISK,
risk_measure=RiskMeasure.VARIANCE, min_weights=0.0, max_weights=1.0,
budget=1.0, solver="CLARABEL")` -- long-only, box-constrained weights in
`[0, 1]` summing to a budget of `1.0` -- to produce per-asset WEIGHTS
plus diagnostics (portfolio variance/volatility; per-asset risk
contribution where skfolio exposes it) from a T×N matrix. The solver
MUST be pinned; identical inputs MUST produce identical weights across
runs, with no seed.

#### Scenario: Deterministic weights on fixed input

- GIVEN a fixed T×N aligned return matrix
- WHEN the selector runs twice on it
- THEN both runs produce identical weight vectors and diagnostics

#### Scenario: Weights are a valid allocation

- GIVEN any valid T×N aligned return matrix
- WHEN the selector produces weights
- THEN the weights sum to 1 across the N assets

### Requirement: No trade surface

`rtb.portfolio` MUST NOT define, import, or expose any order/position
mutation method; its only output is recommended weights + diagnostics. It
MUST NOT require any change to `Capability`, `MODE_CAPABILITIES`, schema,
migrations, or golden hashes. The whole-tree source-scan test MUST stay
green with `rtb.portfolio` in its coverage.

#### Scenario: Source-scan coverage

- GIVEN `backend/src/rtb/portfolio/` exists
- WHEN the whole-tree source-scan test runs
- THEN it finds zero forbidden trade/order symbols in `rtb/portfolio`, unmodified

### Requirement: Non-invasive dependency on analytics and storage

`rtb.portfolio` MUST call `rtb.analytics`/`rtb.storage` only as read-only
dependencies. Zero edits are permitted to those modules or any engine/gate
file when adding this capability.

#### Scenario: No edits to reused modules

- GIVEN `rtb.portfolio` is added
- WHEN the change is reviewed
- THEN `rtb/analytics/`, `rtb/storage/`, and engine/gate files show zero diffs

### Requirement: Demonstration driver with real linkage

A demonstration driver MUST build 2-3 approved packages via real gate
calls and real `ingest_report()` calls, wiring a real `backtest_id`
through `record_oos_result()`, then feed the resulting deals through the
builder, aligner, and selector end-to-end. Not a live/large-N pipeline.

#### Scenario: End-to-end demonstration run

- GIVEN 2-3 approved packages with `ingest_report()`-persisted deals and a real `backtest_id` wired through `record_oos_result()`
- WHEN the demonstration driver runs
- THEN it builds a return matrix from genuine deals and produces weights summing to 1 with diagnostics
