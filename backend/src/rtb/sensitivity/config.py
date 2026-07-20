"""`rtb.sensitivity` configuration (change `campaign-sensitivity`, PR1,
task 1.2).

`ParameterPerturbation`/`SensitivityConfig` are frozen and slotted --
grid generation and orchestration are pure functions of
`(base_params, config)`, no mutable global state (mirrors
`rtb.walkforward.config.WalkForwardConfig`'s discipline). `__post_init__`
validates fail-closed on both classes: every rejection raises
`rtb.sensitivity.errors.SensitivityError` immediately at construction
time, so an invalid config or perturbation declaration can never reach
`generate_perturbation_grid()` or `run_sensitivity()` and fail partway
through.

There is deliberately NO `seed` field anywhere on this config (same
"Determinism" reasoning as `WalkForwardConfig` -- NO randomness
anywhere; sensitivity is deterministic ORCHESTRATION over N
individually-deterministic backtests).

`DEFAULT_MIN_ROBUST_POINT_FRACTION`/`DEFAULT_MAX_NEIGHBOR_PROFIT_
DEGRADATION` are the SINGLE source of truth used by BOTH this config's
own field defaults AND (via
`rtb.campaign.sensitivity_gate.default_sensitivity_criterion()`) the
default criterion's thresholds -- the walk-forward literal-coupling
lesson (`DEFAULT_MIN_PROFITABLE_FOLD_FRACTION`/
`DEFAULT_MAX_FOLD_PROFIT_SHARE`), applied here from the start instead of
as a later fix.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from rtb.sensitivity.errors import SensitivityError

__all__ = [
    "DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION",
    "DEFAULT_MIN_ROBUST_POINT_FRACTION",
    "MAX_GRID_POINTS",
    "ParameterPerturbation",
    "SensitivityConfig",
]

DEFAULT_MIN_ROBUST_POINT_FRACTION = 0.7
"""Single source of truth for the default `min_robust_point_fraction` --
used as BOTH `SensitivityConfig`'s own field default AND (via
`rtb.campaign.sensitivity_gate.default_sensitivity_criterion()`) the
default criterion's threshold, so the two never drift apart into
duplicated bare literals."""

DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION = 0.5
"""Single source of truth for the default `max_neighbor_profit_
degradation` -- same reasoning as `DEFAULT_MIN_ROBUST_POINT_FRACTION`
above. A neighbor grid point is "robust" iff it is profitable AND
retains at least `(1 - DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION)` of the
baseline's net profit."""

MAX_GRID_POINTS = 50
"""Fail-closed wall-clock ceiling for a perturbation spec's total grid
point count (mirrors `rtb.walkforward.config.MAX_N_FOLDS`'s reasoning,
but heavier: each grid point is a FULL sequential terminal backtest over
the WHOLE in-sample window, not just one fold). `SensitivityConfig.
max_grid_points` is configurable in `[2, MAX_GRID_POINTS]`;
`rtb.sensitivity.grid.generate_perturbation_grid()` fail-closes the
spec's formula total against it BEFORE any point is generated or
dispatched."""


def _validate_perturbation(perturbation: ParameterPerturbation) -> None:
    if not perturbation.name:
        raise SensitivityError("ParameterPerturbation.name must be non-empty")
    if isinstance(perturbation.step, bool) or not isinstance(perturbation.step, (int, float)):
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).step must be numeric, "
            f"got {perturbation.step!r}"
        )
    if not math.isfinite(perturbation.step) or perturbation.step <= 0:
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).step must be > 0 and "
            f"finite, got {perturbation.step!r}"
        )
    if perturbation.n_steps < 1:
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).n_steps must be >= 1, "
            f"got {perturbation.n_steps!r}"
        )


@dataclass(frozen=True, slots=True)
class ParameterPerturbation:
    """One declared perturbation axis -- `name` MUST match a key in the
    candidate's parsed `params_json` (bound at grid-generation time, not
    auto-discovered); the grid varies it `-n_steps..-1,+1..+n_steps`
    around its base value, each offset multiplied by `step` (single
    multiply, no accumulation). `min_value`/`max_value` are optional
    declared bounds -- a generated value outside them is REJECTED, never
    clamped (spec `parameter-sensitivity-robustness`)."""

    name: str
    step: float
    n_steps: int = 2
    min_value: float | None = None
    max_value: float | None = None

    def __post_init__(self) -> None:
        _validate_perturbation(self)


def _validate_config(config: SensitivityConfig) -> None:
    if not config.perturbations:
        raise SensitivityError("SensitivityConfig.perturbations must be non-empty")
    names = [p.name for p in config.perturbations]
    if len(names) != len(set(names)):
        raise SensitivityError(
            f"SensitivityConfig.perturbations must have unique names, got {names!r}"
        )
    if not (2 <= config.max_grid_points <= MAX_GRID_POINTS):
        raise SensitivityError(
            f"SensitivityConfig.max_grid_points must be within [2, {MAX_GRID_POINTS}], "
            f"got {config.max_grid_points!r}"
        )
    if config.min_trades_per_point < 1:
        raise SensitivityError(
            f"SensitivityConfig.min_trades_per_point must be >= 1, got "
            f"{config.min_trades_per_point!r}"
        )
    if not (0.0 < config.min_robust_point_fraction <= 1.0):
        raise SensitivityError(
            "SensitivityConfig.min_robust_point_fraction must be within (0, 1], "
            f"got {config.min_robust_point_fraction!r}"
        )
    if not (0.0 < config.max_neighbor_profit_degradation <= 1.0):
        raise SensitivityError(
            "SensitivityConfig.max_neighbor_profit_degradation must be within "
            f"(0, 1], got {config.max_neighbor_profit_degradation!r}"
        )


@dataclass(frozen=True, slots=True)
class SensitivityConfig:
    perturbations: tuple[ParameterPerturbation, ...]
    max_grid_points: int = MAX_GRID_POINTS
    min_trades_per_point: int = 10
    min_robust_point_fraction: float = DEFAULT_MIN_ROBUST_POINT_FRACTION
    max_neighbor_profit_degradation: float = DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION
    # NO seed field -- no randomness exists anywhere in sensitivity
    # orchestration (design decision "Determinism").

    def __post_init__(self) -> None:
        _validate_config(self)
