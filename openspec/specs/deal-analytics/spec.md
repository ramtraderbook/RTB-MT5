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

`compute_deal_analytics()` MUST accept an optional `opening_balance`. When supplied, that level MUST be included in the balance series the drawdown computation runs over, BEFORE the first deal's own balance.

This exists because a windowed series does not contain its own starting level: every element is a real deal, and the first deal's `balance` is already the opening level PLUS that deal's result. Without it the running peak begins one deal in, and a decline from the level the window opened at is reported as no drawdown at all.

`opening_balance` MUST affect `max_drawdown` and `max_drawdown_percent` and NOTHING else. It is not a deal: it MUST NOT enter any trade count, any profit sum, any rate, `pairing_ok`, or any hash computed over the deal list.

Omitting it MUST leave the computation exactly as it was. A full-history series' first deal IS its beginning, so a full-history caller has no separate opening level to supply, and adding one would shift a stored figure.

The caller MUST supply a finite value.

#### Scenario: a decline from the window's opening level is measured

- GIVEN a windowed deal series whose first deal is the losing close of a position opened before the window
- AND the balance level the window opened at
- WHEN analytics are computed with that level supplied
- THEN `max_drawdown` reflects the decline from that opening level, and `max_drawdown_percent` is that decline as a share of it

#### Scenario: omitting the level reproduces the previous computation

- GIVEN any deal series
- WHEN analytics are computed without an opening level
- THEN the result is identical to the computation before this capability existed

#### Scenario: the opening level touches no other metric

- GIVEN one deal series
- WHEN analytics are computed with and without an opening level
- THEN the two results differ only in the drawdown pair
- AND every count, profit sum, rate and `pairing_ok` value is equal

#### Scenario: an opening level below everything that follows adds no peak

- GIVEN a windowed series whose opening level is lower than every subsequent balance
- WHEN analytics are computed with that level supplied
- THEN the drawdown is unchanged from the same series computed without it
