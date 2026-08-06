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
dispatched.

NOT THE OPTIMIZATION CEILING, which shares this exact name and is
FORTY TIMES larger: `rtb.optimization.config.MAX_GRID_POINTS` is 2000.
Both are re-exported from their package `__init__`, so either can be
imported under the bare name and silently shadow the other. Quoting
"MAX_GRID_POINTS" without its module is therefore ambiguous by a factor
of 40 -- always name the module.

WHAT MAKES 50 ENOUGH HERE IS GRID SHAPE, NOT PER-POINT COST, and a first
draft of this paragraph said the opposite: it explained the gap by "a
sensitivity point is a full sequential backtest", which is equally true
of an optimization point (that constant's own docstring says so
verbatim), so it could not explain any difference at all. The real
difference is the formula. `generate_perturbation_grid()` is ADDITIVE
one-at-a-time -- `1 + sum(2 * n_steps)` -- so an ordinary sweep lands in
the tens. `generate_optimization_grid()` is a CROSS PRODUCT --
`prod(2 * n_steps + 1)` -- so an ordinary FOUR-AXIS sweep at the default
step count is already `5**4 = 625`. Two budgets, two shapes; neither
bounds the other."""


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE
    float (Judgment Day Phase-9 audit round 2, item RC5 follow-up --
    mirrors `rtb.sensitivity.grid._is_finite_number()`'s own identical
    helper). Guards `math.isfinite()` against a value it cannot
    convert -- an `int` too large for a float (e.g. `step=10**400`)
    raises an UNCAUGHT `OverflowError` instead of the typed
    `SensitivityError` this module's own docstring promises."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def _is_numeric(value: object) -> bool:
    """A real int or float, never a bool -- guards a bare comparison
    against a value it cannot accept (`None`, a string) raising an
    UNCAUGHT `TypeError` instead of this module's own typed
    `SensitivityError`. Same helper, same name and same reasoning as
    `rtb.robustness.config._is_numeric()`, which already cites this
    module's `_validate_bound()` below as its own precedent."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_bound(
    perturbation: ParameterPerturbation, *, bound_name: str, bound_value: object
) -> None:
    """Fail closed on a declared `min_value`/`max_value` bound
    (Judgment Day Phase-9 audit round 2, item CF4, sibling of `rtb.
    optimization.config._validate_bound()`'s identical hardening for
    `OptimizationAxis` -- `ParameterPerturbation` carries the SAME two
    fields, read by `rtb.sensitivity.grid.generate_perturbation_grid()`'s
    own bound checks, but never had this validation until now): `None`
    (no declared bound) is always accepted, but a NON-`None` bound must
    be a genuinely finite numeric (never `bool`, never NaN/inf) -- a NaN
    bound would silently compare `False` against every generated value
    in `generate_perturbation_grid()`'s own `< perturbation.min_value`/
    `> perturbation.max_value` checks, disabling the declared bound
    entirely instead of rejecting it at construction."""
    if bound_value is None:
        return
    if (
        isinstance(bound_value, bool)
        or not isinstance(bound_value, (int, float))
        or not _is_finite_number(bound_value)
    ):
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).{bound_name} must be a "
            f"finite numeric (non-bool) value or None, got {bound_value!r}"
        )


def _validate_perturbation(perturbation: ParameterPerturbation) -> None:
    if not perturbation.name:
        raise SensitivityError("ParameterPerturbation.name must be non-empty")
    if isinstance(perturbation.step, bool) or not isinstance(perturbation.step, (int, float)):
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).step must be numeric, "
            f"got {perturbation.step!r}"
        )
    if not _is_finite_number(perturbation.step) or perturbation.step <= 0:
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).step must be > 0 and "
            f"finite, got {perturbation.step!r}"
        )
    if (
        isinstance(perturbation.n_steps, bool)
        or not isinstance(perturbation.n_steps, int)
        or perturbation.n_steps < 1
    ):
        # Judgment Day Phase-9 audit round 2, item CF4 (sibling of the
        # identical `rtb.optimization.config.OptimizationAxis.n_steps`
        # hardening): a bare `< 1` check alone lets `float('nan')`
        # silently construct here (`nan < 1` is `False`), which later
        # crashes as an uncaught `TypeError` from `range(-n_steps, ...)`
        # in `generate_perturbation_grid()` instead of failing closed at
        # this config's own origin; a `bool` also passes silently.
        raise SensitivityError(
            f"ParameterPerturbation({perturbation.name!r}).n_steps must be an int "
            f">= 1, got {perturbation.n_steps!r}"
        )
    _validate_bound(perturbation, bound_name="min_value", bound_value=perturbation.min_value)
    _validate_bound(perturbation, bound_name="max_value", bound_value=perturbation.max_value)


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
    if (
        isinstance(config.max_grid_points, bool)
        or not isinstance(config.max_grid_points, int)
        or not (2 <= config.max_grid_points <= MAX_GRID_POINTS)
    ):
        # Bool-/int-type-required in addition to the [2, MAX_GRID_POINTS]
        # range check (Judgment Day Phase-9 audit round 2, item CF4,
        # sibling of `rtb.optimization.config.OptimizationConfig.
        # max_grid_points`'s identical hardening): an `int` can never be
        # NaN, so this closes the same NaN-fail-open class, defense-in-
        # depth against any non-finite/non-int value slipping through a
        # widened comparison in the future.
        raise SensitivityError(
            f"SensitivityConfig.max_grid_points must be an int within "
            f"[2, {MAX_GRID_POINTS}], got {config.max_grid_points!r}"
        )
    if (
        isinstance(config.min_trades_per_point, bool)
        or not isinstance(config.min_trades_per_point, int)
        or config.min_trades_per_point < 1
    ):
        # Bool-/int-type-required, not merely `< 1` (Judgment Day
        # Phase-9 audit round 2, item CF4, sibling of `rtb.optimization.
        # config.OptimizationConfig.min_trades_per_point`'s identical
        # hardening): `float('nan') < 1` is `False`, so a bare `< 1`
        # check lets a NaN threshold construct here and only surface far
        # downstream as an always-`False` (never-excluding) evidence
        # floor -- fail-open.
        raise SensitivityError(
            f"SensitivityConfig.min_trades_per_point must be an int >= 1, got "
            f"{config.min_trades_per_point!r}"
        )
    if not _is_numeric(config.min_robust_point_fraction) or not (
        0.0 < config.min_robust_point_fraction <= 1.0
    ):
        # TYPE FIRST, then range -- the same sweep `rtb.robustness.config.
        # _validate()` applied to every `MonteCarloConfig` numeric field
        # (change `campaign-config-bound-at-creation`'s Judgment Day fix),
        # which stopped at that module's boundary and left these two
        # fields behind while the two checks ABOVE in this same function
        # already carried their own type guard.
        #
        # The gap was reachable through `POST /campaigns`: `rtb.api.models.
        # SensitivityConfigRequest` declares both fields `| None = None`,
        # and `exclude_unset=True` means an explicitly-sent `null` is
        # INCLUDED in the dump and forwarded here as `None`. A bare
        # `0.0 < None <= 1.0` raises an UNCAUGHT `TypeError`, which is
        # neither a `SensitivityError` (so `_validate_every_section_builds`
        # does not catch it) nor a `ValueError` (so pydantic does not
        # convert it) -- it escaped FastAPI entirely as an unhandled 500
        # instead of the 422 every other numeric field in the four
        # robustness sections returns. Measured before the fix by posting
        # an explicit `null` into every optional field of the whole
        # `robustness_config` body: these two were the ONLY ones that
        # returned 500 -- deliberately stated without a denominator, since
        # the field count moves whenever a config section gains a field
        # and a number frozen into a comment would silently stop being
        # true. `test_api_campaign_create._NULLABLE_SWEEP` is the live
        # version of that measurement.
        #
        # NaN needs no separate arm: `0.0 < nan <= 1.0` is `False`, so this
        # branch already raises on VALUE. The guard is only what stops the
        # comparison from being attempted against a non-number at all.
        raise SensitivityError(
            "SensitivityConfig.min_robust_point_fraction must be within (0, 1], "
            f"got {config.min_robust_point_fraction!r}"
        )
    if not _is_numeric(config.max_neighbor_profit_degradation) or not (
        0.0 < config.max_neighbor_profit_degradation <= 1.0
    ):
        # Same reasoning as `min_robust_point_fraction` directly above.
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
