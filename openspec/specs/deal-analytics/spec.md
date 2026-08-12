# deal-analytics Specification

## Purpose

Computes deterministic per-strategy/Magic-Number analytics from stored `deals` rows: net profit, profit factor, max drawdown, trade count, win rate, average/median trade duration, total commission+swap, long/short bias, and monthly breakdown. Outputs are JSON-serializable.

## Requirements

### Requirement: Analytics Are Deterministic Given the Same Stored Deals

Computing analytics for a given `backtests` run MUST produce byte-for-byte identical output across repeated invocations, given unchanged stored deals. Analytics MUST NOT depend on wall-clock time, random seeds, or non-deterministic iteration order.

#### Scenario: repeated computation is stable

- GIVEN a `backtests` run with stored deals unchanged since the last computation
- WHEN analytics are computed twice for that run
- THEN both results are identical field-for-field

#### Scenario: headline metrics match report summary

- GIVEN a `backtests` run whose summary metrics (net profit, trade count, profit factor) were persisted at ingestion
- WHEN analytics are computed from the stored deals for that run
- THEN the computed net profit, trade count, and profit factor reproduce the persisted summary metrics

### Requirement: Analytics Cover Net Profit, Risk, Trade, and Timing Metrics

Analytics output MUST include: net profit, profit factor, max drawdown, trade count, win rate, average trade duration, median trade duration, total commission+swap cost, long/short bias, and a monthly profit breakdown. Output MUST be JSON-serializable.

#### Scenario: full metric set produced

- GIVEN a `backtests` run with stored deals spanning multiple months and both long and short trades
- WHEN analytics are computed
- THEN the result includes all required metric fields, each populated from the stored deals
- AND the result serializes to JSON without error

### Requirement: Trade-Level Metrics Require Entry/Exit Pairing With a Defined Fallback

Trade metrics MUST pair only unambiguous deals. Same-side overlaps without `position_id` MUST degrade, never remain `pairing_ok` through FIFO. The existing per-deal fallback and non-trade metrics MUST remain available.
(Previously: Identity-less overlap could silently pair FIFO.)

#### Scenario: Identified sequence pairs successfully

- GIVEN unambiguous position identities
- WHEN metrics are computed
- THEN trades pair and `pairing_ok` is true

#### Scenario: Same-side overlap fails closed

- GIVEN same-side overlap without `position_id`
- WHEN metrics are computed
- THEN pairing degrades and the fallback applies

### Requirement: A Windowed Caller May Supply the Level Its Window Opened At
Window context MAY include opening and prior peak. Only drawdown MUST use it; omission MUST preserve behavior.
(Previously: opening-only.)
#### Scenario: Opening decline
- GIVEN loss below opening
- WHEN context is supplied
- THEN drawdown includes it
#### Scenario: Omitted
- GIVEN any series
- WHEN context is omitted
- THEN output is unchanged
#### Scenario: Isolation
- GIVEN context changes
- WHEN compared
- THEN only drawdown differs
#### Scenario: Lower context
- GIVEN context below balances
- WHEN computed
- THEN drawdown is unchanged
