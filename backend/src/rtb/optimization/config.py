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

__all__ = [
    "DEFAULT_GRID_POINTS",
    "MAX_GRID_POINTS",
    "OptimizationAxis",
    "OptimizationConfig",
]

MAX_GRID_POINTS = 2000
"""The CEILING a campaign may declare for an optimization spec's total
CROSS-PRODUCT grid point count. `OptimizationConfig.max_grid_points` is
configurable in `[2, MAX_GRID_POINTS]`, and `rtb.optimization.grid.
generate_optimization_grid()` fail-closes the spec's formula total
against whatever that config declared, BEFORE any point is generated or
dispatched -- it REFUSES, it never truncates to the cap.

RAISED FROM 100 (change `grid-ceiling-and-honest-count`) because a
four-axis design is ordinary and 100 does not hold one.

TWO CONSTANTS CARRY THIS NAME and they differ by fortyfold:
`rtb.sensitivity.config.MAX_GRID_POINTS` is 50. Both are re-exported
from their package `__init__`, so `from rtb.optimization import
MAX_GRID_POINTS` and `from rtb.sensitivity import MAX_GRID_POINTS` are
both legal, and five PRODUCTION modules already import from both
packages. Every import in the tree today spells the submodule
(`from rtb.sensitivity.config import MAX_GRID_POINTS`); keep it that
way, and always name the module when quoting a figure, because the two
engines size grids by DIFFERENT formulas -- see the sensitivity
constant's own docstring for which is which.

AND IT IS NOT `DEFAULT_GRID_POINTS`, which is still 100 -- see its own
docstring below for why the two were split rather than raised together.
An agent reading "the grid cap is 100" somewhere and repeating it has
conflated the default with the ceiling; that has already happened, and
the advice it produced ("cut axes before pinning the config") was wrong
in the expensive direction, because the fix is to DECLARE
`max_grid_points`, not to shrink the search.

THE ARITHMETIC IS ODD-ONLY, and getting that wrong is easy: each axis
contributes `2 * n_steps + 1` values, so every factor is an odd integer
>= 3 and every grid size is a product of odd numbers. A four-axis grid
at the default `n_steps = 2` is `5**4 = 625` -- refused under the old
ceiling, allowed now. At `n_steps = 3` it is `7**4 = 2401`, still
refused, which is the intended shape: 2000 buys the ordinary four-axis
case and still stops a spec nobody costed.

An even total such as 1400 is not reachable at all. A first draft of
this docstring cited one, taken from a design's per-axis VALUE counts
rather than from this formula.

AND THE RETRY DOUBLES IT. `OptimizationPointExecutionError` is
RETRYABLE and a retry re-dispatches the WHOLE grid -- no partial-point
reuse -- so the worst case for one optimization step is two full
sweeps. At the ceiling that is 4000 sequential terminal backtests.
The campaign runtime limit cannot interrupt either: it is evaluated at
gate boundaries, and the gate runs after the grid.

WHAT THE CEILING BOUNDS IS WALL CLOCK, not statistics. Every grid point
is a FULL sequential terminal backtest over the whole in-sample window,
so a 1400-point spec is 1400 tester runs per optimization pass per
candidate -- hours, not minutes. Contrast `rtb.robustness.config`'s
default of 1000 Monte Carlo simulations, which cost nothing because they
resample an already-measured deal series and never open a terminal. The
two numbers look comparable and are not."""

DEFAULT_GRID_POINTS = 100
"""What a config that declares nothing gets, deliberately left at the
OLD ceiling rather than raised with it.

Splitting the two is the point of this change. When one constant served
as both, raising the ceiling would have silently raised every
undeclared config's budget by twentyfold -- a spec that is refused today
at 101 points would quietly start spending 101 real backtests, with
nobody having asked for it. A campaign that wants the bigger search now
says so, which is the right shape for a decision measured in hours of
terminal time."""


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE
    float (Judgment Day Phase-9 audit round 2, item RC5 follow-up --
    mirrors `rtb.optimization.grid._is_finite_number()`'s own identical
    helper). Guards `math.isfinite()` against a value it cannot
    convert -- an `int` too large for a float (e.g. `step=10**400`)
    raises an UNCAUGHT `OverflowError` instead of the typed
    `OptimizationError` this module's own docstring promises."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def _validate_bound(axis: OptimizationAxis, *, bound_name: str, bound_value: object) -> None:
    """Fail closed on a declared `min_value`/`max_value` bound
    (Judgment Day Phase-9 consolidated audit, item 2d): `None` (no
    declared bound) is always accepted, but a NON-`None` bound must be a
    genuinely finite numeric (never `bool`, never NaN/inf) -- a NaN
    bound would silently compare `False` against every generated value
    in `rtb.optimization.grid.generate_optimization_grid()`'s own
    `< axis.min_value`/`> axis.max_value` checks, disabling the declared
    bound entirely instead of rejecting it at construction."""
    if bound_value is None:
        return
    if (
        isinstance(bound_value, bool)
        or not isinstance(bound_value, (int, float))
        or not _is_finite_number(bound_value)
    ):
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).{bound_name} must be a finite numeric "
            f"(non-bool) value or None, got {bound_value!r}"
        )


def _validate_axis(axis: OptimizationAxis) -> None:
    if not axis.name:
        raise OptimizationError("OptimizationAxis.name must be non-empty")
    if isinstance(axis.step, bool) or not isinstance(axis.step, (int, float)):
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).step must be numeric, got {axis.step!r}"
        )
    if not _is_finite_number(axis.step) or axis.step <= 0:
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).step must be > 0 and finite, got "
            f"{axis.step!r}"
        )
    if isinstance(axis.n_steps, bool) or not isinstance(axis.n_steps, int) or axis.n_steps < 1:
        # Judgment Day Phase-9 consolidated audit ROUND 2, item R2a: a
        # bare `< 1` check alone lets `float('nan')` silently construct
        # here (`nan < 1` is `False`) -- `range(-axis.n_steps, ...)` in
        # `rtb.optimization.grid.generate_optimization_grid()` then
        # crashes with an uncaught `TypeError` far downstream instead of
        # failing closed at this config's own origin; a `bool` also
        # passes silently (an `int` subclass but not a real step count).
        raise OptimizationError(
            f"OptimizationAxis({axis.name!r}).n_steps must be an int >= 1, got "
            f"{axis.n_steps!r}"
        )
    _validate_bound(axis, bound_name="min_value", bound_value=axis.min_value)
    _validate_bound(axis, bound_name="max_value", bound_value=axis.max_value)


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
    if (
        isinstance(config.max_grid_points, bool)
        or not isinstance(config.max_grid_points, int)
        or not (2 <= config.max_grid_points <= MAX_GRID_POINTS)
    ):
        # Bool-/int-type-required in addition to the `[2, MAX_GRID_POINTS]`
        # range check (Judgment Day Phase-9 consolidated audit, item 2c):
        # an `int` can never be NaN, so this closes the same NaN-fail-open
        # class the `min_trades_per_point` guard below closes, even though
        # a bare `<=` range check alone already rejects `float('nan')`
        # here (`nan <= x` is always `False`) -- defense-in-depth against
        # any OTHER non-finite/non-int value slipping through a widened
        # comparison in the future.
        raise OptimizationError(
            f"OptimizationConfig.max_grid_points must be an int within "
            f"[2, {MAX_GRID_POINTS}], got {config.max_grid_points!r}"
        )
    if (
        isinstance(config.min_trades_per_point, bool)
        or not isinstance(config.min_trades_per_point, int)
        or config.min_trades_per_point < 1
    ):
        # Bool-/int-type-required, not merely `< 1` (Judgment Day Phase-9
        # consolidated audit, item 2b): `float('nan') < 1` is `False`, so
        # a bare `< 1` check lets a NaN threshold construct here and only
        # surface far downstream, in `rtb.optimization.objective`'s
        # `total_trades < config.min_trades_per_point` comparison, as an
        # always-`False` (never-excluding) evidence floor -- fail-open.
        raise OptimizationError(
            f"OptimizationConfig.min_trades_per_point must be an int >= 1, got "
            f"{config.min_trades_per_point!r}"
        )


@dataclass(frozen=True, slots=True)
class OptimizationConfig:
    axes: tuple[OptimizationAxis, ...]
    max_grid_points: int = DEFAULT_GRID_POINTS
    min_trades_per_point: int = 10
    # NO seed field -- no randomness exists anywhere in optimization
    # orchestration (design decision "Determinism").

    def __post_init__(self) -> None:
        _validate_config(self)
