"""Pure CROSS-PRODUCT parameter-optimization-grid generator (change
`phase-9b-candidate-optimization`, PR1).

`generate_optimization_grid()` is a pure function of `(base_params,
config)` -- no clock, no random reads. Same inputs called twice always
produce identical grid tuples (byte-identical replay).

**Pinned arithmetic** (design decision "Grid: cross-product" --
deliberately UNLIKE `rtb.sensitivity.grid.generate_perturbation_grid()`'s
OAT shape, which varies one parameter at a time holding every other at
its base value): every declared axis is varied SIMULTANEOUSLY and
INDEPENDENTLY, and the grid is the full cross product of every axis's
own offset range:

    total = prod(2 * n_steps_i + 1 for every declared axis i)
    point value (per axis) = base_params[name] + offset * step -- single
                              multiply, NO accumulation

Grid order is deterministic: `itertools.product()` over each axis's own
ascending offset list (`-n_steps..+n_steps`, 0 included), axes combined
in DECLARED order; `index` is simply the enumeration order of that
product (0, 1, 2, ...) -- there is no distinguished "baseline" point at
a fixed index the way the OAT grid has one at index 0.

Fails closed, BEFORE any point is generated or dispatched, with a typed
`OptimizationGridError`: if the spec's formula total would exceed
`OptimizationConfig.max_grid_points` (checked first -- pure function of
`config` alone, no `base_params` needed); if a declared axis name is
absent from `base_params`; if a base value is a bool or otherwise
non-numeric; if an int base value is paired with a float `step`; or if a
generated value falls outside a declared `min_value`/`max_value` bound
(NO clamping, ever) -- mirrors `rtb.sensitivity.grid`'s pre-flight
discipline exactly, adapted for the cross-product shape.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping

from rtb.optimization.config import OptimizationConfig
from rtb.optimization.errors import OptimizationGridError
from rtb.optimization.models import OptimizationGridPoint
from rtb.optimization.profile_config import AutomaticProfileConfig
from rtb.optimization.profile_plan import build_profile_plan

__all__ = ["generate_optimization_grid"]


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE
    float (Judgment Day Phase-9 audit round 2, item RC5, MUST -- mirrors
    `rtb.storage.campaigns._is_finite_number()`'s own convention).
    Guards `math.isfinite()` against a value it cannot convert -- an
    `int` too large for a float (e.g. `base=10**308`, `step=10**308`,
    `n_steps>=2` -> `3*10**308` as a Python `int`, still an exact,
    non-overflowing INTEGER computation) raises an UNCAUGHT
    `OverflowError` from `math.isfinite()` itself instead of the typed
    `OptimizationGridError` this module's own docstring promises
    (confirmed: `math.isfinite(3*10**308)` raises `OverflowError:
    int too large to convert to float`)."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def generate_optimization_grid(
    base_params: Mapping[str, object], config: OptimizationConfig
) -> tuple[OptimizationGridPoint, ...]:
    """Generate the cross-product optimization grid for `base_params`
    per `config`'s declared `axes`, per this module's pinned arithmetic.

    Raises `OptimizationGridError` -- fail-closed, BEFORE any point is
    generated -- per this module's docstring."""
    if isinstance(config, AutomaticProfileConfig):
        return build_profile_plan(base_params, config).grid()
    total = math.prod(2 * axis.n_steps + 1 for axis in config.axes)
    if total > config.max_grid_points:
        raise OptimizationGridError(
            f"optimization spec would generate {total} grid point(s) "
            f"(prod(2*n_steps+1)), exceeding OptimizationConfig.max_grid_points "
            f"({config.max_grid_points!r}) -- refusing to generate or dispatch "
            "any point"
        )

    for axis in config.axes:
        if axis.name not in base_params:
            raise OptimizationGridError(
                f"declared axis {axis.name!r} is absent from base_params "
                f"({sorted(base_params.keys())!r}) -- refusing to generate a grid "
                "point around a nonexistent parameter"
            )
        base_value = base_params[axis.name]
        if isinstance(base_value, bool) or not isinstance(base_value, (int, float)):
            raise OptimizationGridError(
                f"base_params[{axis.name!r}] = {base_value!r} is not a numeric "
                "(non-bool) value -- refusing to vary it"
            )
        if not _is_finite_number(base_value):
            # Judgment Day Phase-9 consolidated audit, item 2e: the
            # isinstance check above alone lets a NaN/inf base value
            # through (both are real `float` instances) -- every
            # generated point's value (`base_value + offset*step`) would
            # then also be non-finite, silently corrupting the whole
            # grid instead of failing closed here, before any point is
            # generated. `_is_finite_number()` (round 2, item RC5) also
            # catches a bare `int` too large for `math.isfinite()` to
            # convert to float (e.g. `base_params[axis.name] = 10**400`),
            # which would otherwise crash with an uncaught `OverflowError`
            # here instead of this typed `OptimizationGridError`.
            raise OptimizationGridError(
                f"base_params[{axis.name!r}] = {base_value!r} is not finite -- "
                "refusing to vary a NaN/inf base parameter"
            )
        if isinstance(base_value, int) and isinstance(axis.step, float):
            raise OptimizationGridError(
                f"base_params[{axis.name!r}] = {base_value!r} is an int but "
                f"OptimizationAxis.step ({axis.step!r}) is a float -- refusing this "
                "base/step type combination"
            )
        # Pre-validate the extreme offsets (`-n_steps`/`+n_steps`) against
        # declared bounds HERE -- not inside the point-generation loop
        # below -- so a bounds violation also fails closed BEFORE any
        # point is generated. Sound because `axis.step > 0`
        # (`_validate_axis()`) makes `value = base_value + offset*step`
        # strictly monotonic in `offset` for THIS axis, independent of
        # every other axis's own offset: `-n_steps` always produces the
        # single smallest generated value and `+n_steps` the single
        # largest for this axis, so checking only these two extremes
        # catches every possible bound violation for this axis without
        # generating any intermediate point (mirrors
        # `rtb.sensitivity.grid`'s identical reasoning).
        min_extreme_value = base_value + (-axis.n_steps) * axis.step
        max_extreme_value = base_value + axis.n_steps * axis.step
        if not _is_finite_number(min_extreme_value) or not _is_finite_number(max_extreme_value):
            # Judgment Day Phase-9 audit round 2, item CF5: `base_value`/
            # `axis.step` are each individually finite (validated above /
            # by `_validate_axis()`), but their PRODUCT/SUM here can still
            # overflow to +/-inf for an extreme combination (e.g. a
            # ~1e308 `base_value` with no declared `min_value`/
            # `max_value` bound to catch it) -- checked BEFORE any point
            # is generated, mirroring this loop's own "fails closed
            # before generation" discipline for declared-bound
            # violations immediately below. Item RC5 (round 2, MUST):
            # `_is_finite_number()` also catches the case where the
            # extreme value is a huge but exact Python `int` (e.g.
            # `base=10**308`, `step=10**308`, `n_steps=2` ->
            # `3*10**308`, itself never overflowing as pure integer
            # arithmetic) that `math.isfinite()` alone cannot convert to
            # `float` -- confirmed `OverflowError`, not `False`.
            raise OptimizationGridError(
                f"varied value for {axis.name!r} would overflow to a non-finite "
                f"result (extremes {min_extreme_value!r}..{max_extreme_value!r}) -- "
                "refusing to generate a non-finite grid point"
            )
        if axis.min_value is not None and min_extreme_value < axis.min_value:
            raise OptimizationGridError(
                f"varied value {min_extreme_value!r} for {axis.name!r} (offset "
                f"{-axis.n_steps!r}) falls below declared min_value "
                f"{axis.min_value!r} -- no clamping"
            )
        if axis.max_value is not None and max_extreme_value > axis.max_value:
            raise OptimizationGridError(
                f"varied value {max_extreme_value!r} for {axis.name!r} (offset "
                f"{axis.n_steps!r}) exceeds declared max_value {axis.max_value!r} -- "
                "no clamping"
            )

    per_axis_offsets = [list(range(-axis.n_steps, axis.n_steps + 1)) for axis in config.axes]

    points: list[OptimizationGridPoint] = []
    for index, offset_combo in enumerate(itertools.product(*per_axis_offsets)):
        offsets: dict[str, int] = {}
        params = dict(base_params)
        for axis, offset in zip(config.axes, offset_combo, strict=True):
            value = base_params[axis.name] + offset * axis.step
            if axis.min_value is not None and value < axis.min_value:
                raise OptimizationGridError(
                    f"varied value {value!r} for {axis.name!r} (offset {offset!r}) "
                    f"falls below declared min_value {axis.min_value!r} -- no clamping"
                )
            if axis.max_value is not None and value > axis.max_value:
                raise OptimizationGridError(
                    f"varied value {value!r} for {axis.name!r} (offset {offset!r}) "
                    f"exceeds declared max_value {axis.max_value!r} -- no clamping"
                )
            offsets[axis.name] = offset
            params[axis.name] = value
        points.append(OptimizationGridPoint(index=index, offsets=offsets, params=params))

    return tuple(points)
