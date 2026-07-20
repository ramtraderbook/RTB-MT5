"""`rtb.walkforward` configuration (change `campaign-walk-forward`, PR1,
task 1.2).

`WalkForwardConfig` is frozen and slotted -- fold generation and
orchestration are pure functions of `(train_start_utc, oos_start_utc,
config)`, no mutable global state (mirrors `rtb.robustness.config.
MonteCarloConfig`'s discipline). `__post_init__` validates fail-closed,
mirroring `MonteCarloConfig.__post_init__` (design decision "fail-closed
`__post_init__`... every rejection raises a typed error BEFORE any work
is attempted"): every rejection raises `rtb.walkforward.errors.
WalkForwardError` immediately at construction time, so an invalid
config can never reach `generate_fold_windows()` or
`run_walk_forward()` and fail partway through.

There is deliberately NO `seed` field anywhere on this config (design
decision "Determinism" -- "NO randomness anywhere ... walk-forward is
deterministic ORCHESTRATION over N individually-deterministic
backtests; adding a seed would imply nonexistent RNG").
"""

from __future__ import annotations

from dataclasses import dataclass

from rtb.walkforward.errors import WalkForwardError

__all__ = [
    "DEFAULT_MAX_FOLD_PROFIT_SHARE",
    "DEFAULT_MIN_PROFITABLE_FOLD_FRACTION",
    "MAX_N_FOLDS",
    "WalkForwardConfig",
]

DEFAULT_MIN_PROFITABLE_FOLD_FRACTION = 0.6
"""Single source of truth for the default `min_profitable_fold_fraction`
-- used as BOTH this config's own field default AND (via
`rtb.campaign.walk_forward_gate.default_walk_forward_criterion()`) the
default criterion's threshold, so the two never drift apart into
duplicated bare literals (design decision 2, "Default stability
criterion")."""

DEFAULT_MAX_FOLD_PROFIT_SHARE = 0.65
"""Single source of truth for the default `max_fold_profit_share` --
same reasoning as `DEFAULT_MIN_PROFITABLE_FOLD_FRACTION` above."""

MAX_N_FOLDS = 20
"""Fail-closed wall-clock ceiling for `n_folds` (mirrors
`rtb.robustness.config.MAX_N_SIMULATIONS`'s OOM-ceiling reasoning, but
for wall-clock cost): each fold is ONE sequential `run_backtest()` call
against a real (or faked) MT5 strategy tester run -- an unbounded fold
count could make a single walk-forward evaluation take an unreasonable
amount of wall-clock time. Raise this constant deliberately, with a
reviewed reason, if a real use case needs more."""


def _validate(config: WalkForwardConfig) -> None:
    if not (2 <= config.n_folds <= MAX_N_FOLDS):
        raise WalkForwardError(
            f"WalkForwardConfig.n_folds must be within [2, {MAX_N_FOLDS}], "
            f"got {config.n_folds!r}"
        )
    if config.min_fold_days < 1:
        raise WalkForwardError(
            f"WalkForwardConfig.min_fold_days must be >= 1, got {config.min_fold_days!r}"
        )
    if config.min_trades_per_fold < 1:
        raise WalkForwardError(
            "WalkForwardConfig.min_trades_per_fold must be >= 1, got "
            f"{config.min_trades_per_fold!r}"
        )
    if not (0.0 < config.min_profitable_fold_fraction <= 1.0):
        raise WalkForwardError(
            "WalkForwardConfig.min_profitable_fold_fraction must be within (0, 1], "
            f"got {config.min_profitable_fold_fraction!r}"
        )
    if not (0.0 < config.max_fold_profit_share <= 1.0):
        raise WalkForwardError(
            "WalkForwardConfig.max_fold_profit_share must be within (0, 1], "
            f"got {config.max_fold_profit_share!r}"
        )


@dataclass(frozen=True, slots=True)
class WalkForwardConfig:
    n_folds: int = 5
    min_fold_days: int = 30
    min_trades_per_fold: int = 10
    min_profitable_fold_fraction: float = DEFAULT_MIN_PROFITABLE_FOLD_FRACTION
    max_fold_profit_share: float = DEFAULT_MAX_FOLD_PROFIT_SHARE
    # NO seed field -- no randomness exists anywhere in walk-forward
    # orchestration (design decision "Determinism").

    def __post_init__(self) -> None:
        _validate(self)
