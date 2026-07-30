# Proposal: Put the Window's Own Opening Level Into Its Drawdown Series

## Intent

A windowed audit computes `max_drawdown` over a balance series that
never contains the level the window opened at.

`run_audit()` derives `window_start_balance` — the absolute
reconstructed balance immediately before the window's first in-window
trading deal — and passes it to `_exclude_cash_flow_deals()` as the
SEED of a running sum. It is never emitted as a data point. Every
element of that list is a real deal, and the first one's `balance` is
already `opening level + that deal's own result`.

So `_max_drawdown()`'s running peak starts one deal in. When that first
in-window deal is a losing `out` — a position opened before the window
and closed inside it, which is the normal case for any "audit the last
N days" request — the decline from the window's own opening level is
invisible.

## Reproduced

Twice, at two different scales, and the two are stated separately
because they are DIFFERENT fixtures — an earlier draft ran their numbers
together and read as one reproduction.

**Analytics level** (`test_analytics_deals.py`). Window opens at
10 000.00; a position opened before the window closes inside it at
−500.00; a round trip then makes +300.00:

```
series the code actually feeds     : [9500, 9500, 9800]         -> (0.0, 0.0)
same series with the opening level : [10000, 9500, 9500, 9800]  -> (500.0, 5.0)
```

Hand-checked: peak 10 000, trough 9 500, decline 500, and
`500 / 10000 * 100 = 5.0` %.

**Runner level** (`test_audit_runner.py`), through the real
`run_audit()`. Same shape at a 1 000.00 opening level: anchor deposit
+1 000 and a position OPEN both before the window; that position's
−500.00 close and a +300.00 round trip inside it. The comparison
payload now carries `max_drawdown_percent.current = 50.0` where it
previously carried `0.0`.

Hand-checked: peak 1 000, trough 500, decline 500, and
`500 / 1000 * 100 = 50.0` %. The code agrees with both.

## Why this is worse than an inaccurate number

`max_drawdown_percent` is gated with `adverse="above"`. An UNDERSTATED
drawdown can therefore only ever read as an *improvement* — it can never
breach, never produce BLOCKED. The defect was fail-open on a gated
metric, in the one direction an audit exists to catch.

## The docstring asserted the opposite

`audit/runner.py`'s KNOWN LIMITATION paragraph said a windowed audit
sees no peak from before the window *"beyond the single absolute balance
level the window opens at"* — which asserts that opening level WAS
visible. It was not. This is the repo's signature defect shape, and it
is why the gap survived review: the prose described the intended
behaviour, and nobody re-checked the series.

The nearby FIX-7 rationale explains why it went unnoticed for so long:
it assumes *"the very first chronological trading deal is typically a
zero-profit position-open"*. When that holds, `starting_balance + 0 ==
starting_balance` and the opening level appears in the series **by
coincidence**. It holds for since-inception windows and fails for every
mid-position one.

Corroborating evidence that no test covered this: the fix broke **zero**
existing tests.

## Change

`compute_deal_analytics(deals, *, opening_balance=None)` and
`_max_drawdown(balance, *, opening_balance=None)`. When supplied, the
level is prepended to the series before the peak accumulation.
`run_audit()` passes the `window_start_balance` it already computed.

Chosen over the alternative of prepending a synthetic `type="balance"`
deal: that would have worked for the drawdown (balance rows are
included in the series and excluded from every trading metric) but it
would also have entered `compute_deals_sha256()`, changing an evidence
hash for a row that is not a deal. A parameter cannot leak.

## Containment

`opening_balance` reaches the drawdown pair and nothing else. It is not
a deal, so it enters no count, no profit sum, no rate, and no hash —
pinned by a test that compares every other `DealAnalytics` field with
and without it.

`None` is the default, so the two other production callers
(`analytics/baseline.py`, `portfolio/returns.py`) are byte-identical to
before — verified by a `to_json()` equality test. That matters
specifically because the audit compares against a backtest baseline: a
full history's first deal IS its beginning, so adding an opening level
there would shift a stored figure and manufacture a deviation.

## Consequence, stated plainly

Windowed audits that opened mid-position will now report a larger
`max_drawdown`/`max_drawdown_percent` than before, and some that
previously PASSED may now breach. That is the point — the previous value
was wrong in the permissive direction. No stored row is rewritten; only
future audits change.

## Verification

- 3821 backend tests pass (from 3815), `ruff check .` clean.
- Differential at the analytics level: the same deals, with and without
  the opening level, giving 0.0 vs 500.0.
- Wiring test through the real `run_audit()`, proving the value reaches
  the comparison payload — the layer the defect actually lived in.
- Independent hand computation matching the code's output.

## Deliberately NOT fixed

A windowed audit still cannot see a drawdown peak that occurred strictly
BEFORE the window. If the true all-time peak is higher than the level
the window opens at, this calculation still misses it. The opening level
is now the floor of what a window can know, not the whole truth — the
docstring now says exactly that instead of overstating it.
