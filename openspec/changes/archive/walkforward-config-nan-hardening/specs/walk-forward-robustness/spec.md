# walk-forward-robustness (delta)

## ADDED Requirements

### Requirement: WalkForwardConfig Validates Type Before Range

`WalkForwardConfig.__post_init__` MUST reject a field of the wrong TYPE before applying any range comparison, raising `WalkForwardError` at construction time.

`n_folds` MUST be a real `int`. `min_fold_days` and `min_trades_per_fold` MUST be whole numbers — a real `int`, or a `float` with no fractional part. `min_profitable_fold_fraction` and `max_fold_profit_share` MUST be non-`bool` numeric values. `bool` MUST be refused everywhere, because it is an `int` subclass whose `True == 1` satisfies every numeric comparison unnoticed.

The asymmetry is required, not incidental. `n_folds` reaches `range()`, so a `float` there was never workable. The other two are only ever COMPARED, so a `float` behaved identically to the equivalent `int` and may already be pinned verbatim in a write-once `campaign_robustness_configs` row; refusing it would leave no constructible config able to reproduce that pinned JSON, and the pin is deliberately non-amendable, so the campaign could never be driven again. Admitting a whole `float` weakens nothing: neither NaN nor an infinity is a whole number.

A range check alone is NOT sufficient, and the reason is specific: every comparison against NaN is `False`, so a `not (a <= x <= b)` form rejects a NaN while a bare `x < k` form accepts one. Requiring an `int` closes the whole class, because an `int` can never be NaN.

#### Scenario: a non-finite integer field is refused at construction

- GIVEN a `WalkForwardConfig` whose `min_fold_days` or `min_trades_per_fold` is NaN or infinite
- WHEN it is constructed
- THEN `WalkForwardError` is raised naming that field

#### Scenario: a float where an int is required is refused

- GIVEN a `WalkForwardConfig` whose `n_folds` is `5.0`
- WHEN it is constructed
- THEN `WalkForwardError` is raised, rather than an untyped `TypeError` surfacing later from `range()`

#### Scenario: a whole float is still accepted where it always worked

- GIVEN a `WalkForwardConfig` whose `min_fold_days` or `min_trades_per_fold` is `30.0`
- WHEN it is constructed
- THEN it is accepted, so a campaign whose write-once robustness config was pinned with that value can still be resumed

#### Scenario: a fractional float is refused

- GIVEN a `WalkForwardConfig` whose `min_fold_days` is `2.5`
- WHEN it is constructed
- THEN `WalkForwardError` is raised

#### Scenario: a bool is refused for every field

- GIVEN a `WalkForwardConfig` whose integer or fraction field is `True`
- WHEN it is constructed
- THEN `WalkForwardError` is raised

#### Scenario: healthy boundary values are still accepted

- GIVEN `n_folds` at 2 or at its maximum, `min_fold_days=1`, `min_trades_per_fold=1`, `max_fold_profit_share=1.0`, or the integer `min_profitable_fold_fraction=1` meaning "every fold must be profitable"
- WHEN the config is constructed
- THEN it is accepted

### Requirement: An Invalid Config Cannot Reach Fold Generation

An invalid `WalkForwardConfig` MUST NOT be constructible, so no invalid config can reach `generate_fold_windows()` or `run_walk_forward()`.

#### Scenario: a NaN minimum fold length cannot produce inverted windows

- GIVEN a `min_fold_days` of NaN
- WHEN a config is constructed with it
- THEN construction fails
- AND `generate_fold_windows()` is therefore never reached with it, so it cannot emit windows whose `from_date` is after their `to_date`

#### Scenario: a NaN per-fold trade floor cannot vacate the evidence requirement

- GIVEN a `min_trades_per_fold` of NaN
- WHEN a config is constructed with it
- THEN construction fails, so the per-fold evidence floor can never silently accept every fold
