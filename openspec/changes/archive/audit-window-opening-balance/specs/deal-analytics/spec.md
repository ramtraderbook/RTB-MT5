# deal-analytics (delta)

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Windowed Audit Drawdown Is Computed From the Window's Own Opening Level

A windowed audit MUST compute `max_drawdown`/`max_drawdown_percent` over a series that begins at the balance level the window opened at, not at the balance after its first in-window trading deal.

The audit runner already derives that level to seed its cash-flow-excluded rebase; it MUST also supply it to the analytics computation. It MUST NOT supply an opening level when computing the backtest baseline's own analytics, which is a full history.

(Previously: the level was used only as a running-sum seed and never entered the series. Because `max_drawdown_percent` is gated with `adverse="above"`, the resulting understatement could only ever read as an improvement — never a breach, never BLOCKED — making the defect fail-open on a gated metric. The runner's own documentation asserted the opposite, claiming the opening level WAS visible.)

#### Scenario: a window opening mid-position reports its real drawdown

- GIVEN an audit window whose first in-window trading deal closes a position opened before the window, at a loss
- WHEN the audit runs
- THEN the comparison payload's `max_drawdown_percent` reflects the decline from the window's opening level

#### Scenario: the baseline is computed without an opening level

- GIVEN an audit comparing a live window against a backtest baseline
- WHEN the baseline's analytics are computed
- THEN no opening level is supplied, so the stored baseline figures are unchanged

### Requirement: The Documented Limitation States Only What Holds

The runner's documentation of what a windowed audit cannot see MUST NOT claim visibility the computation does not have.

(Previously: it said a windowed audit sees no peak from before the window "beyond the single absolute balance level the window opens at", asserting that opening level was visible when it was not.)

#### Scenario: the remaining limitation is stated accurately

- GIVEN the runner's documentation of windowed-audit limitations
- THEN it states that a peak occurring strictly before the window is invisible
- AND that the window's opening level is the floor of what the window can know
