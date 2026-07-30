# Tasks: walkforward-config-nan-hardening

## 1. Validation

- [x] 1.1 Add `_is_int()` / `_is_float()` helpers that reject `bool`
  explicitly — it is an `int` subclass, and `True == 1` satisfies every
  numeric comparison in this module unnoticed.
- [x] 1.2 Type-check BEFORE range-checking on all five fields, mirroring
  `rtb.sensitivity.config.SensitivityConfig`'s existing CF4 shape.
- [x] 1.3 Record the mechanism in the code, not just the change log: a
  `not (a <= x <= b)` form rejects NaN while a bare `x < k` accepts one,
  which is why `n_folds` and the fractions were already safe and the two
  `>= 1` fields were not. Without that, the next reader sees five
  similar checks and no reason two of them were wrong.
- [x] 1.4 Widen the messages to say "must be an int" / "must be a
  non-bool number", so a refusal names the actual rule.

## 2. Tests

- [x] 2.1 Parametrized refusal across all three integer fields x
  {NaN, inf, -inf, float, non-integral float, bool, str}.
- [x] 2.2 Parametrized refusal across both fraction fields x
  {NaN, bool, str}.
- [x] 2.3 Pin the two CONSEQUENCES, not just the constructor: a NaN
  `min_fold_days` used to reach `generate_fold_windows()` and produce
  INVERTED windows; a NaN `min_trades_per_fold` used to vacate the
  per-fold evidence floor.
- [x] 2.4 The other half of the contract: every healthy boundary value
  still accepted, INCLUDING the integer `min_profitable_fold_fraction=1`
  ("every fold must be profitable"). A guard that rejected that would be
  an outage, not caution.
- [x] 2.5 Full suite (3861 passed, from 3824) + `ruff check .`.

## 2b. Judgment Day correction (applied)

Round 1: no CRITICAL. One judge returned zero findings; the other found
a compatibility consequence the first missed, and it was the right call.

- [x] 2b.1 **Do not strand an already-pinned campaign.** A pre-change
  operator config carrying `"min_fold_days": 30.0` constructed cleanly,
  drove campaigns CORRECTLY (both that field and
  `min_trades_per_fold` are only ever compared, never used as an index
  or a timedelta), and was pinned VERBATIM into the write-once
  `campaign_robustness_configs` row. `docs/NON-GOALS.md` entry 6 makes
  that pin non-amendable, and a resume drive must supply a config
  canonicalizing to the same JSON. Int-only admission would therefore
  have left NO constructible config able to reproduce `30.0`, refused
  the drive at `_load_configs` before any recovery path, and stranded
  the campaign permanently — the exact wedge class change
  `orchestrator-walkforward-preflight` exists to prevent, reintroduced
  by the fix meant to harden this module.

  Fixed by `_is_whole_number()` for those two fields: a real int, or a
  float with no fractional part. This weakens NOTHING — `.is_integer()`
  is False for NaN and for both infinities, so the entire fail-open
  class stays closed; it differs only in accepting a value that already
  worked.

  `n_folds` deliberately keeps strict `int`: it reaches
  `range(config.n_folds)`, so a float there was ALWAYS a `TypeError`
  and no working campaign can have been pinned with one.

- [x] 2b.2 Checked the live database: its one pinned row uses proper
  ints, so nothing was actually stranded. A near miss, not an averted
  outage — recorded as such rather than dressed up.

- [x] 2b.3 Tests split per field: the fractional/NaN/inf/bool/str matrix
  still refuses across all three integer fields, `n_folds` alone refuses
  a whole float, and both comparison-only fields accept `30.0`.

## 3. Notes

- This completes Judgment Day Phase-9 audit item CF4, which applied the
  same discipline to `SensitivityConfig` and `OptimizationConfig` and
  left this sibling out. The gap was found by an audit sweep, not by a
  failure in production.
- `WalkForwardConfig` is never constructed with caller-supplied values
  inside `backend/src`; it arrives from an operator-written `--config`
  JSON file. `json.loads` accepts `NaN`/`Infinity` by default, and a
  float where an int belongs (`"min_fold_days": 30.0`) is an ordinary
  typo — so this is exactly the surface a fail-closed constructor is for.
