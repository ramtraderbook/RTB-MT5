"""Typed errors for `rtb.optimization` (change
`phase-9b-candidate-optimization`, PR1).

Fail-closed contract, mirroring `rtb.sensitivity.errors` in spirit but
with DISTINCT names (design decision "Layout") so the driver's
`RETRYABLE`/`NONRETRYABLE_INCONCLUSIVE` classification tuples
(`rtb.orchestrator.models`) can list this package's errors alongside
`rtb.sensitivity`'s own without any name collision: a degenerate
optimization spec, a per-point backtest execution failure, or a
zero-selectable-point grid ALWAYS raises one of these typed errors --
never a partial/silent-pass `OptimizationResult`, and never a mutated
candidate/campaign state.
"""

from __future__ import annotations

__all__ = [
    "NoSelectablePointError",
    "OptimizationError",
    "OptimizationGridError",
    "OptimizationPointExecutionError",
]


class OptimizationError(Exception):
    """Base class for every typed error raised by `rtb.optimization`."""


class OptimizationGridError(OptimizationError):
    """Raised by `rtb.optimization.grid.generate_optimization_grid()`
    (and `rtb.optimization.models.build_optimization_result()`,
    `rtb.optimization.runner.run_optimization()`) when: the axis
    spec's cross-product point-count ceiling
    (`prod(2*n_steps+1)`) would exceed `OptimizationConfig.
    max_grid_points` (checked BEFORE any point is generated); a
    declared axis name is absent from `base_params`; a base value is a
    bool or otherwise non-numeric; an int base value is paired with a
    float `step`; a generated value falls outside a declared
    `min_value`/`max_value` bound (no clamping); or `grid_points`/
    `point_results` do not correspond one-to-one. INCONCLUSIVE at the
    driver boundary -- fails closed BEFORE any point is generated or
    dispatched."""


class OptimizationPointExecutionError(OptimizationError):
    """Raised by `rtb.optimization.runner.run_optimization()` when a
    per-point `run_backtest()`/`parse_report()` call fails. RETRYABLE at
    the driver boundary (an infrastructure error, NOT a statistical
    criterion outcome, mirroring `rtb.sensitivity.errors.
    GridPointExecutionError`): it raises WITHOUT writing any
    `optimization_results` row and WITHOUT transitioning the candidate,
    which stays `BACKTESTED` and remains safely retryable."""


class NoSelectablePointError(OptimizationError):
    """Raised by `rtb.optimization.models.build_optimization_result()`
    when every generated grid point is excluded by the objective
    (degenerate `max_drawdown`, non-positive `net_profit`, insufficient
    trades, or a non-finite score) -- zero points are selectable.
    INCONCLUSIVE at the driver boundary: the candidate stays
    `BACKTESTED`, remains safely retryable, and no
    `optimization_results` row is ever written for this run."""
