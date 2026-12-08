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

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from rtb.optimization.errors import OptimizationError

__all__ = [
    "DEFAULT_GRID_POINTS",
    "MAX_GRID_POINTS",
    "OptimizationAxis",
    "OptimizationConfig",
    "PromotionPolicyV1",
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
    # An empty tuple is the native fixed-plan form: grid generation yields
    # exactly one point at the candidate's frozen base parameters. It is not
    # an omitted optimization declaration or a request to invent an axis.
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
    promotion_shortlist_k: int = 3
    promotion_minimum_k: int = 1
    promotion_quantum: str = "0.000001"
    promotion_plateau_radius: str = "1"
    promotion_plateau_epsilon: str = "0"
    promotion_minimum_neighbours: int = 0
    # NO seed field -- no randomness exists anywhere in optimization
    # orchestration (design decision "Determinism").

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "promotion_quantum",
            _canonical_policy_decimal(
                self.promotion_quantum, "promotion_quantum", positive=True
            ),
        )
        object.__setattr__(
            self,
            "promotion_plateau_radius",
            _canonical_policy_decimal(
                self.promotion_plateau_radius, "promotion_plateau_radius", positive=True
            ),
        )
        object.__setattr__(
            self,
            "promotion_plateau_epsilon",
            _canonical_policy_decimal(
                self.promotion_plateau_epsilon, "promotion_plateau_epsilon", positive=False
            ),
        )
        _validate_config(self)
        if (
            isinstance(self.promotion_shortlist_k, bool)
            or not isinstance(self.promotion_shortlist_k, int)
            or self.promotion_shortlist_k < 1
            or isinstance(self.promotion_minimum_k, bool)
            or not isinstance(self.promotion_minimum_k, int)
            or not 1 <= self.promotion_minimum_k <= self.promotion_shortlist_k
            or isinstance(self.promotion_minimum_neighbours, bool)
            or not isinstance(self.promotion_minimum_neighbours, int)
            or self.promotion_minimum_neighbours < 0
        ):
            raise OptimizationError("promotion K/minimum/neighbour configuration is invalid")


def validate_zone_controls(epsilon: str, minimum_neighbours: int) -> None:
    """Reject non-default controls that the v2 selection rule does not use."""
    if epsilon != "0" or minimum_neighbours != 0:
        raise OptimizationError("v2 requires zero epsilon and minimum neighbours")


@dataclass(frozen=True, slots=True)
class ZoneOptimizationConfig(OptimizationConfig):
    promotion_rule: str = "zone-median-v2"

    def __post_init__(self) -> None:
        super(ZoneOptimizationConfig, self).__post_init__()
        validate_zone_controls(self.promotion_plateau_epsilon, self.promotion_minimum_neighbours)
        if self.promotion_rule != "zone-median-v2" or self.promotion_plateau_radius != "0.5":
            raise ValueError("unsupported promotion rule or radius")


def _policy_decimal(raw: str, label: str, *, positive: bool | None) -> Decimal:
    try:
        value = Decimal(raw)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError(f"{label} must be a finite decimal") from exc
    finite = value.is_finite()
    invalid_sign = finite and (
        (positive is True and value <= 0) or (positive is False and value < 0)
    )
    if not finite or invalid_sign:
        qualifier = "positive" if positive else "non-negative"
        raise ValueError(f"{label} must be a finite {qualifier} decimal")
    return value


def _canonical_policy_decimal(raw: object, label: str, *, positive: bool | None) -> str:
    """Return the one canonical string form accepted for persisted policy decimals.

    API request fields are strings, while JSON pipeline profiles historically
    admitted integer literals. Normalize those two representations at the
    model boundary so every later canonical JSON, hash, and immutable pin
    observes the same bytes. Floats and booleans are deliberately not a
    compatibility surface: their JSON representation is ambiguous or
    non-semantic for this policy declaration.
    """
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise ValueError(f"{label} must be a decimal string or integer")
    if isinstance(raw, str) and raw != raw.strip():
        raise ValueError(f"{label} must be a decimal string or integer")
    value = _policy_decimal(str(raw), label, positive=positive)
    return _canonical_decimal_text(value)


def _canonical_decimal_text(value: Decimal) -> str:
    """Render finite ``Decimal`` text without applying the active context.

    ``Decimal.normalize()`` uses the current decimal context and can round
    a valid policy declaration before it becomes immutable identity data.
    ``as_tuple()`` exposes the exact coefficient and exponent instead, so
    this only removes representation-only trailing fractional zeroes.
    """
    sign, digits, exponent = value.as_tuple()
    if not any(digits):
        return "0"
    coefficient = "".join(str(digit) for digit in digits)
    prefix = "-" if sign else ""
    if exponent >= 0:
        return prefix + coefficient + ("0" * exponent)
    point = len(coefficient) + exponent
    if point > 0:
        whole, fraction = coefficient[:point], coefficient[point:]
    else:
        whole, fraction = "0", ("0" * -point) + coefficient
    fraction = fraction.rstrip("0")
    return prefix + whole if not fraction else f"{prefix}{whole}.{fraction}"


@dataclass(frozen=True, slots=True)
class PromotionPolicyV1:
    quantum: str
    normalization_bounds: Mapping[str, tuple[str, str]]
    plateau_radius: str
    plateau_epsilon: str
    minimum_neighbours: int
    shortlist_k: int
    minimum_k: int
    objective_name: str
    plateau_version: str = "plateau-v1"
    diversity_version: str = "normalized-farthest-v1"
    tie_order: tuple[str, ...] | None = None
    second_floor_fraction: str | None = None

    def __post_init__(self) -> None:
        _policy_decimal(self.quantum, "quantum", positive=True)
        _policy_decimal(self.plateau_radius, "plateau_radius", positive=True)
        _policy_decimal(self.plateau_epsilon, "plateau_epsilon", positive=False)
        # A fixed plan has no varying coordinates. Its one Model1 point can
        # still be promoted under the ordinary policy, with an empty bounds
        # map and the same canonical integrity material as an axis-backed plan.
        for name, bounds in self.normalization_bounds.items():
            if not name or len(bounds) != 2:
                raise ValueError("normalization bounds are malformed")
            low = _policy_decimal(bounds[0], f"{name} lower bound", positive=None)
            high = _policy_decimal(bounds[1], f"{name} upper bound", positive=None)
            if high <= low:
                raise ValueError(f"{name} normalization bounds must increase")
        if (
            isinstance(self.minimum_neighbours, bool)
            or self.minimum_neighbours < 0
            or isinstance(self.shortlist_k, bool)
            or self.shortlist_k < 1
            or isinstance(self.minimum_k, bool)
            or not 1 <= self.minimum_k <= self.shortlist_k
        ):
            raise ValueError("promotion neighbour/K/minimum_k values are invalid")
        versions = (self.plateau_version, self.diversity_version)
        if versions == ("plateau-v1", "normalized-farthest-v1"):
            if self.second_floor_fraction is not None:
                raise ValueError("v1 does not support a second floor")
        elif versions == ("zone-median-v2", "normalized-farthest-floor-v2"):
            if self.second_floor_fraction != "0.5" or self.plateau_radius != "0.5":
                raise ValueError("v2 requires radius and floor of 0.5")
            if self.plateau_epsilon != "0" or self.minimum_neighbours != 0:
                raise ValueError("v2 requires zero epsilon and minimum neighbours")
        else:
            raise ValueError("unsupported promotion version")
        expected_order = (("median", "objective", "parameters")
                          if self.plateau_version == "zone-median-v2"
                          else ("worst", "median", "objective", "parameters"))
        if self.tie_order is None or (
            self.plateau_version == "zone-median-v2"
            and self.tie_order == ("worst", "median", "objective", "parameters")
        ):
            object.__setattr__(self, "tie_order", expected_order)
        if (
            not self.objective_name
            or not self.plateau_version
            or not self.diversity_version
            or self.tie_order != expected_order
        ):
            raise ValueError("promotion objective/tie order is unsupported")

    def canonical_json(self) -> str:
        payload = {
            "diversity_version": self.diversity_version,
            "minimum_k": self.minimum_k,
            "minimum_neighbours": self.minimum_neighbours,
            "normalization_bounds": {
                name: list(self.normalization_bounds[name])
                for name in sorted(self.normalization_bounds)
            },
            "objective_name": self.objective_name,
            "plateau_epsilon": self.plateau_epsilon,
            "plateau_radius": self.plateau_radius,
            "plateau_version": self.plateau_version,
            "quantum": self.quantum,
            "shortlist_k": self.shortlist_k,
            "tie_order": list(self.tie_order),
        }
        if self.second_floor_fraction is not None:
            payload["second_floor_fraction"] = self.second_floor_fraction
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()
