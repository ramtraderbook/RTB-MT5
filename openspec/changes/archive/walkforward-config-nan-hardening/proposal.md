# Proposal: Finish the CF4 Hardening on `WalkForwardConfig`

## Intent

Judgment Day Phase-9 audit item **CF4** established that a config field
validated by a bare `x < k` comparison is NaN-fail-open, and applied a
type-first guard to `SensitivityConfig` and `OptimizationConfig`.
`WalkForwardConfig` — the third sibling, with the same shape and the
same failure mode — was never given it.

## The mechanism, because it explains which fields were already safe

Every comparison against NaN is `False`. So the two forms this module
uses behave differently:

- `not (a <= x <= b)` — the inner test is `False` for NaN, `not` makes
  it `True`, so the value is **rejected**.
- `x < k` — `float('nan') < 1` is `False`, so the value is **accepted**.

`n_folds` and both fraction fields used the first form and were already
NaN-safe. `min_fold_days` and `min_trades_per_fold` used the second and
were not. That is not a difference in care; it is a difference in
comparison shape, which is exactly why spotting it by reading is hard.

## Reproduced against the current tree

```
ACCEPTED {'min_fold_days': nan}
ACCEPTED {'min_trades_per_fold': nan}
ACCEPTED {'n_folds': 5.0}          <- float where an int is required
ACCEPTED {'min_fold_days': True}   <- bool is an int subclass, True == 1
ACCEPTED {'min_fold_days': 2.5}
ACCEPTED {'min_profitable_fold_fraction': True}
refused  {'n_folds': nan}          <- the range form caught this one
```

Two consequences, both measured:

**1. A NaN `min_fold_days` produces INVERTED fold windows.** With
`n_folds=5, min_fold_days=nan` over a 3-day range, the documented
`FoldWindowError` never fires (`0 < nan` is `False`) and
`generate_fold_windows()` emits five identical `2024-01-04 ..
2024-01-03` windows — `from_date > to_date` — which `run_walk_forward()`
then dispatches to real `run_backtest()` calls. The control with
`min_fold_days=1` raises `FoldWindowError` correctly.

**2. A NaN `min_trades_per_fold` vacates the per-fold evidence floor.**
`0 < nan` is `False`, so no fold is ever rejected for having too few
trades. Fail-open, and silent.

This also contradicts the module's own docstring, which promises that
"every rejection raises `WalkForwardError` immediately at construction
time, so an invalid config can never reach `generate_fold_windows()` or
`run_walk_forward()` and fail partway through". A `n_folds=5.0` escapes
as an untyped `TypeError` from `range()` far downstream.

## Change

Type-first validation on all five fields, mirroring
`SensitivityConfig`'s existing shape: reject `bool` (an `int` subclass
whose `True == 1` slips through every numeric comparison), reject
non-`int` for the three integer fields, reject non-numeric for the two
fractions, and only then range-check.

An explicit type check subsumes the whole class rather than the two
spellings of it: an `int` can never be NaN.

## Reachability

`WalkForwardConfig` is never constructed inside `backend/src` with
caller-supplied values — it arrives through a `--config` JSON file the
operator writes. JSON has no NaN literal, but `json.loads` accepts
`NaN`, `Infinity` and `-Infinity` by default, and a float where an int
belongs is an ordinary typo (`"min_fold_days": 30.0`). So this is
caller-supplied input, which is precisely the surface a fail-closed
constructor exists for.

## Verification

- 3861 backend tests pass (from 3824), `ruff check .` clean.
- Every invalid shape refused: NaN, ±inf, float, non-integral float,
  bool and str across all three integer fields; NaN, bool and str across
  both fractions.
- Every healthy input still accepted, including the boundaries a real
  caller uses (`n_folds` 2 and 20, `min_fold_days=1`,
  `min_trades_per_fold=1`, `max_fold_profit_share=1.0`) and the
  legitimate INT `min_profitable_fold_fraction=1`, meaning "every fold
  must be profitable". A guard that rejected that would be an outage,
  not caution.
