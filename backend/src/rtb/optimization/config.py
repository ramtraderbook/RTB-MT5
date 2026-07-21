"""`rtb.optimization` configuration (change
`phase-9b-candidate-optimization`, PR1).

`OptimizationAxis`/`OptimizationConfig` are frozen and slotted --
mirrors `rtb.sensitivity.config.ParameterPerturbation`/
`SensitivityConfig`'s determinism discipline exactly: grid generation
and orchestration are pure functions of `(base_params, config)`, no
mutable global state. `__post_init__` validates fail-closed on both
classes: every rejection raises `rtb.optimization.errors.
OptimizationError` immediately at construction time, so an invalid
config or axis declaration can never reach
`generate_optimization_grid()` or `run_optimization()` and fail partway
through.

There is deliberately NO `seed` field anywhere on this config (same
"Determinism" reasoning as `SensitivityConfig`/`WalkForwardConfig` -- NO
randomness anywhere; optimization is deterministic full-grid search over
N individually-deterministic backtests).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from rtb.optimization.errors import OptimizationError

__all__ = ["MAX_GRID_POINTS", "OptimizationAxis", "OptimizationConfig"]

MAX_GRID_POINTS = 100
"""Fail-closed wall-clock ceiling for an optimization spec's total
CROSS-PRODUCT grid point count (mirrors `rtb.sensitivity.config.
MAX_GRID_POINTS`'s reasoning, set higher (100 vs 50) per this change's
proposal -- each grid point is still a FULL sequential terminal backtest
over the whole in-sample window). `OptimizationConfig.max_grid_points`
is configurable in `[2, MAX_GRID_POINTS]`; `rtb.optimization.grid.
generate_optimization_grid()` fail-closes the spec's formula total
against it BEFORE any point is generated or dispatched."""


def _validate_axis(axis: OptimizationAxis) -> None:
    if not axis.name:
        raise OptimizationError("OptimizationAxis.name must be non-empty")
    if isinstance(axis.step, bool) or not isinstance(axis.step, (int, float)):
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).step must be numeric, got {axis.step!r}"
        )
    if not math.isfinite(axis.step) or axis.step <= 0:
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).step must be > 0 and finite, got "
            f"{axis.step!r}"
        )
    if axis.n_steps < 1:
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).n_steps must be >= 1, got {axis.n_steps!r}"
        )


@dataclass(frozen=True, slots=True)
class OptimizationAxis:
    """One declared optimization axis -- `name` MUST match a key in the
    candidate's parsed `params_json` (bound at grid-generation time, not
    auto-discovered). The CROSS-PRODUCT grid varies every declared axis
    independently and simultaneously: this axis contributes offsets
    `-n_steps..+n_steps` (0 included) around its own base value, each
    offset multiplied by `step` (single multiply, no accumulation),
    combined with every other axis's own offset via the full cross
    product (`rtb.optimization.grid.generate_optimization_grid()`).
    `min_value`/`max_value` are optional declared bounds -- a generated
    value outside them is REJECTED, never clamped (mirrors
    `rtb.sensitivity.config.ParameterPerturbation`)."""

    name: str
    step: float
    n_steps: int = 2
    min_value: float | None = None
    max_value: float | None = None

    def __post_init__(self) -> None:
        _validate_axis(self)


def _validate_config(config: OptimizationConfig) -> None:
    if not config.axes:
        raise OptimizationError("OptimizationConfig.axes must be non-empty")
    names = [axis.name for axis in config.axes]
    if len(names) != len(set(names)):
        raise OptimizationError(f"OptimizationConfig.axes must have unique names, got {names!r}")
    if not (2 <= config.max_grid_points <= MAX_GRID_POINTS):
        raise OptimizationError(
            f"OptimizationConfig.max_grid_points must be within [2, {MAX_GRID_POINTS}], "
            f"got {config.max_grid_points!r}"
        )
    if config.min_trades_per_point < 1:
        raise OptimizationError(
            f"OptimizationConfig.min_trades_per_point must be >= 1, got "
            f"{config.min_trades_per_point!r}"
        )


@dataclass(frozen=True, slots=True)
class OptimizationConfig:
    axes: tuple[OptimizationAxis, ...]
    max_grid_points: int = MAX_GRID_POINTS
    min_trades_per_point: int = 10
    # NO seed field -- no randomness exists anywhere in optimization
    # orchestration (design decision "Determinism").

    def __post_init__(self) -> None:
        _validate_config(self)
