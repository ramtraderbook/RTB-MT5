# Tasks: audit-window-opening-balance

## 1. The computation

- [x] 1.1 `_max_drawdown(balance, *, opening_balance=None)` — prepend the
  level to the series before the peak accumulation. `None` leaves the
  computation byte-identical.
- [x] 1.2 `compute_deal_analytics(deals, *, opening_balance=None)` —
  forward it to `_max_drawdown` and nowhere else, so it cannot reach a
  count, a profit sum, a rate, or `pairing_ok`.
- [x] 1.3 REFUSE a non-finite `opening_balance` with `AnalyticsError`.

  The first revision left this as a caller-side contract in prose,
  arguing the only production caller supplies a value already proven
  finite. Both blind judges independently landed on this spot and were
  right: `compute_deal_analytics` is public and exported, so "the only
  production caller" is not something the function can rely on — and
  the argument was not accurate for every branch of that caller anyway,
  since it passes a literal `0.0` when the window holds no trading deal.
  NaN would propagate through `np.maximum.accumulate` and corrupt BOTH
  returned values with no other symptom. The guard matches the
  finiteness checking `adapt_live_deals()` already applies to every
  numeric field it emits.

## 2. The wiring

- [x] 2.1 `run_audit()` passes the `window_start_balance` it already
  computes for the rebase seed.
- [x] 2.2 Pass it ONLY there — never to the baseline's own
  `compute_deal_analytics()` call. A backtest baseline is a full history
  whose first deal IS its beginning; adding an opening level there would
  shift a stored figure and manufacture a deviation.
- [x] 2.3 Record at the call site that `deals_sha256` is computed from
  `analytics_deals` alone and is therefore untouched.

## 3. Documentation that asserted the opposite

- [x] 3.1 `_exclude_cash_flow_deals()`'s KNOWN LIMITATION paragraph said
  a windowed audit sees no peak from before the window "beyond the
  single absolute balance level the window opens at" — asserting that
  level WAS visible. Corrected, with the mechanism named: the rebased
  list starts at `starting_balance + <first deal's result>` and the
  opening level cannot be a row there, because every element is a real
  deal.
- [x] 3.2 Record why it went unnoticed: FIX-7's rationale assumes the
  first chronological trading deal is a zero-profit position-open, which
  makes `starting_balance + 0 == starting_balance` and puts the opening
  level in the series BY COINCIDENCE. True for since-inception windows,
  false for every mid-position one.
- [x] 3.3 State the limitation that genuinely remains: a peak occurring
  strictly BEFORE the window is still invisible.

## 4. Tests

- [x] 4.1 The differential at analytics level: the same deals with and
  without the opening level, giving `(0.0, 0.0)` vs `(500.0, 5.0)`.
- [x] 4.2 Containment: every other `DealAnalytics` field equal with and
  without it.
- [x] 4.3 `None` is byte-identical (`to_json()` equality), pinning that
  the baseline and portfolio callers do not move.
- [x] 4.4 Over-correction guard: an opening level BELOW everything that
  follows adds no peak, so a window that opened at a trough still
  reports only the drawdown its own deals produce.
- [x] 4.5 The WIRING test through the real `run_audit()` — the layer the
  defect actually lived in. Asserts the comparison payload's
  `max_drawdown_percent.current` is 50.0 where it was 0.0.
- [x] 4.6 Full suite (3821 passed, from 3815) + `ruff check .`.

## 4b. Judgment Day corrections (applied)

Round 1: no CRITICAL from either judge. Both independently converged on
the same spot — the finiteness contract on the new public parameter.

- [x] 4b.1 Add the guard (see 1.3) and a test covering NaN, inf and -inf.
- [x] 4b.2 Fix the provenance overclaim in the runner's call-site
  comment: the fallback branch passes a literal `0.0` that never came
  from `adapt_live_deals()`. Both branches are finite, but for different
  reasons, and the comment now says so.
- [x] 4b.3 The proposal's "Reproduced" section ran two DIFFERENT
  fixtures' numbers together (analytics level opens at 10 000 -> 5.0%,
  runner level opens at 1 000 -> 50.0%), reading as one reproduction.
  Split and each hand-checked separately.

## 5. Notes for review

- The fix broke ZERO existing tests. That is not reassurance — it is the
  finding. No test exercised a window opening mid-position, which is
  exactly why the defect survived.
- Behaviour change, stated plainly: windowed audits that opened
  mid-position will now report a larger drawdown, and some that
  previously PASSED may breach. That is the correction, not a
  regression. No stored row is rewritten.
