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

Win rate and trade duration MUST be derived by pairing entry and exit deals within each position's deal sequence. When a deal sequence is ambiguous or cannot be unambiguously paired (e.g., partial closes, overlapping same-magic positions without a clear open/close match), the system MUST flag that run's trade-level metrics as degraded and fall back to per-deal statistics instead of guessing a pairing.

#### Scenario: clean sequence pairs successfully

- GIVEN a deal sequence with clear alternating open (in) and close (out) deals per position
- WHEN trade-level metrics are computed
- THEN each position is paired into a single trade with a duration and win/loss outcome
- AND win rate and average/median duration are computed from the paired trades

#### Scenario: unpairable sequence falls back and is flagged

- GIVEN a deal sequence containing partial closes or ambiguous overlapping positions that cannot be unambiguously paired
- WHEN trade-level metrics are computed
- THEN the result marks trade-level metrics for that run as degraded/flagged
- AND win rate and duration are computed from per-deal statistics instead of a guessed pairing
- AND non-trade-level metrics (net profit, drawdown, trade count) are still computed normally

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
