"""Pure OAT (one-at-a-time) perturbation-grid generator (change
`campaign-sensitivity`, PR1, task 3.1).

`generate_perturbation_grid()` is a pure function of `(base_params,
config)` -- no clock, no random reads. Same inputs called twice always
produce identical grid tuples (byte-identical replay).

**Pinned arithmetic** (design decision 2, "Grid shape = OAT" -- baseline
at index 0, each declared parameter varied independently, holding every
other parameter at its base/optimum value; CROSS-PRODUCT REJECTED):

    total = 1 + sum(2 * n_steps_i for every declared perturbation i)
    point value = base_params[name] + offset * step   -- single
                  multiply, NO accumulation

Grid order is deterministic: the baseline point first (index 0), then
each declared perturbation IN DECLARED ORDER, each contributing its
points in ascending offset order `-n_steps..-1, +1..+n_steps` (zero
skipped -- it IS the baseline, never duplicated).

Fails closed, BEFORE any point is generated or dispatched, with a typed
`GridSpecError`: if the spec's formula total would exceed
`SensitivityConfig.max_grid_points` (checked first -- pure function of
`config` alone, no `base_params` needed); if a declared parameter name is
absent from `base_params`; if a base value is a bool or otherwise
non-numeric; if an int base value is paired with a float `step`; or if a
generated value falls outside a declared `min_value`/`max_value` bound
(NO clamping, ever).
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from rtb.sensitivity.config import SensitivityConfig
from rtb.sensitivity.errors import GridSpecError
from rtb.sensitivity.models import GridPoint
from rtb.sensitivity.profile_config import PercentageOatConfig
from rtb.sensitivity.profile_plan import build_percentage_oat_plan

__all__ = ["generate_perturbation_grid"]


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE
    float (Judgment Day Phase-9 audit round 2, item RC2, applying item
    RC5's hardened treatment here too -- mirrors `rtb.optimization.grid.
    _is_finite_number()`'s own identical helper, itself mirroring `rtb.
    storage.campaigns._is_finite_number()`'s established convention).
    Guards `math.isfinite()` against a value it cannot convert -- an
    `int` too large for a float (e.g. `base=10**308`, `step=10**308`,
    `n_steps>=2` -> `3*10**308` as a Python `int`, an EXACT,
    non-overflowing integer computation) raises an UNCAUGHT
    `OverflowError` from `math.isfinite()` itself instead of the typed
    `GridSpecError` this module's own docstring promises."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def generate_perturbation_grid(
    base_params: Mapping[str, object], config: SensitivityConfig
) -> tuple[GridPoint, ...]:
    """Generate the OAT perturbation grid for `base_params` per `config`'s
    declared `perturbations`, per this module's pinned arithmetic.

    Raises `GridSpecError` -- fail-closed, BEFORE any point is generated
    -- per this module's docstring."""
    if isinstance(config, PercentageOatConfig):
        return build_percentage_oat_plan(base_params, config).grid()
    total = 1 + sum(2 * perturbation.n_steps for perturbation in config.perturbations)
    if total > config.max_grid_points:
        raise GridSpecError(
            f"perturbation spec would generate {total} grid point(s) "
            f"(1 + sum(2*n_steps)), exceeding SensitivityConfig.max_grid_points "
            f"({config.max_grid_points!r}) -- refusing to generate or dispatch "
            "any point"
        )

    for perturbation in config.perturbations:
        if perturbation.name not in base_params:
            raise GridSpecError(
                f"declared parameter {perturbation.name!r} is absent from "
                f"base_params ({sorted(base_params.keys())!r}) -- refusing to "
                "generate a grid point around a nonexistent parameter"
            )
        base_value = base_params[perturbation.name]
        if isinstance(base_value, bool) or not isinstance(base_value, (int, float)):
            raise GridSpecError(
                f"base_params[{perturbation.name!r}] = {base_value!r} is not a "
                "numeric (non-bool) value -- refusing to perturb it"
            )
        if not _is_finite_number(base_value):
            # Judgment Day Phase-9 audit round 2, item RC2 (applying
            # item RC5's hardened treatment here too, mirroring `rtb.
            # optimization.grid`'s identical item-2e guard): the
            # isinstance check above alone lets a NaN/inf/too-large-int
            # base value through -- every perturbed point's value would
            # then also be non-finite, silently corrupting the whole
            # grid instead of failing closed here, before any point is
            # generated.
            raise GridSpecError(
                f"base_params[{perturbation.name!r}] = {base_value!r} is not "
                "finite -- refusing to perturb a NaN/inf base parameter"
            )
        if isinstance(base_value, int) and isinstance(perturbation.step, float):
            raise GridSpecError(
                f"base_params[{perturbation.name!r}] = {base_value!r} is an int "
                f"but ParameterPerturbation.step ({perturbation.step!r}) is a "
                "float -- refusing this base/step type combination"
            )
        # Pre-validate the extreme offsets (`-n_steps`/`+n_steps`) against
        # declared bounds HERE, in this pre-flight loop -- not inside the
        # point-generation loop below -- so a bounds violation also fails
        # closed BEFORE any point is generated, exactly as this module's
        # docstring claims. Sound because `perturbation.step > 0`
        # (`_validate_perturbation()`) makes `value = base_value +
        # offset*step` strictly monotonic in `offset`: the offset
        # `-n_steps` always produces the single smallest generated value
        # and `+n_steps` the single largest, so checking only these two
        # extremes catches every possible bound violation for this
        # perturbation without generating any intermediate point.
        min_extreme_value = base_value + (-perturbation.n_steps) * perturbation.step
        max_extreme_value = base_value + perturbation.n_steps * perturbation.step
        if not _is_finite_number(min_extreme_value) or not _is_finite_number(max_extreme_value):
            # Judgment Day Phase-9 audit round 2, item RC2 (applying item
            # RC5's hardened treatment here too, mirroring `rtb.
            # optimization.grid`'s identical overflow guard): `base_value`/
            # `perturbation.step` are each individually finite, but their
            # PRODUCT/SUM here can still overflow to a non-finite result
            # for an extreme combination -- checked BEFORE any point is
            # generated, mirroring this loop's own "fails closed before
            # generation" discipline for declared-bound violations
            # immediately below.
            raise GridSpecError(
                f"perturbed value for {perturbation.name!r} would overflow to a "
                f"non-finite result (extremes {min_extreme_value!r}.."
                f"{max_extreme_value!r}) -- refusing to generate a non-finite grid "
                "point"
            )
        if perturbation.min_value is not None and min_extreme_value < perturbation.min_value:
            raise GridSpecError(
                f"perturbed value {min_extreme_value!r} for {perturbation.name!r} "
                f"(offset {-perturbation.n_steps!r}) falls below declared min_value "
                f"{perturbation.min_value!r} -- no clamping"
            )
        if perturbation.max_value is not None and max_extreme_value > perturbation.max_value:
            raise GridSpecError(
                f"perturbed value {max_extreme_value!r} for {perturbation.name!r} "
                f"(offset {perturbation.n_steps!r}) exceeds declared max_value "
                f"{perturbation.max_value!r} -- no clamping"
            )

    points: list[GridPoint] = [
        GridPoint(index=0, param_name=None, offset=0, params=dict(base_params))
    ]
    index = 1
    for perturbation in config.perturbations:
        base_value = base_params[perturbation.name]
        offsets = list(range(-perturbation.n_steps, 0)) + list(
            range(1, perturbation.n_steps + 1)
        )
        for offset in offsets:
            value = base_value + offset * perturbation.step
            if perturbation.min_value is not None and value < perturbation.min_value:
                raise GridSpecError(
                    f"perturbed value {value!r} for {perturbation.name!r} "
                    f"(offset {offset!r}) falls below declared min_value "
                    f"{perturbation.min_value!r} -- no clamping"
                )
            if perturbation.max_value is not None and value > perturbation.max_value:
                raise GridSpecError(
                    f"perturbed value {value!r} for {perturbation.name!r} "
                    f"(offset {offset!r}) exceeds declared max_value "
                    f"{perturbation.max_value!r} -- no clamping"
                )
            point_params = dict(base_params)
            point_params[perturbation.name] = value
            points.append(
                GridPoint(
                    index=index, param_name=perturbation.name, offset=offset, params=point_params
                )
            )
            index += 1

    return tuple(points)
