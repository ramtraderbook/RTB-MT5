"""Tests for `rtb.optimization.config` (change
`phase-9b-candidate-optimization`, PR1, task 1.3).

Mandatory RED tests: written before `rtb/optimization/config.py` existed.
Mirrors `test_sensitivity_config.py`'s structure -- fail-closed
`__post_init__` validation on both `OptimizationAxis` and
`OptimizationConfig`, plus the "no seed field" determinism assertion.
"""

from __future__ import annotations

import pytest

from rtb.optimization.config import MAX_GRID_POINTS, OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import OptimizationError


class TestOptimizationAxisValidation:
    def test_blank_name_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="name"):
            OptimizationAxis(name="", step=1.0)

    def test_non_numeric_step_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="step"):
            OptimizationAxis(name="period", step="1.0")  # type: ignore[arg-type]

    def test_bool_step_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="step"):
            OptimizationAxis(name="period", step=True)  # type: ignore[arg-type]

    def test_zero_step_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="step"):
            OptimizationAxis(name="period", step=0.0)

    def test_negative_step_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="step"):
            OptimizationAxis(name="period", step=-1.0)

    def test_non_finite_step_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="step"):
            OptimizationAxis(name="period", step=float("inf"))

    def test_huge_int_step_rejected_not_overflow_error(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC5 follow-up: an
        # `int` too large for `math.isfinite()` to convert to `float`
        # must raise the typed `OptimizationError`, never an uncaught
        # `OverflowError`.
        with pytest.raises(OptimizationError, match="step"):
            OptimizationAxis(name="period", step=10**400)

    def test_n_steps_below_one_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="n_steps"):
            OptimizationAxis(name="period", step=1.0, n_steps=0)

    @pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
    def test_n_steps_non_int_rejected(self, bad: object) -> None:
        # Judgment Day Phase-9 consolidated audit ROUND 2, item R2a: a
        # bare `< 1` check lets `float('nan')` silently construct here
        # (`nan < 1` is `False`), which later crashes as an uncaught
        # `TypeError` from `range(-nan, ...)` in `generate_optimization_
        # grid()` instead of failing closed at this config's own origin.
        with pytest.raises(OptimizationError, match="n_steps"):
            OptimizationAxis(name="period", step=1.0, n_steps=bad)  # type: ignore[arg-type]

    def test_valid_axis_constructs(self) -> None:
        axis = OptimizationAxis(name="period", step=1.0, n_steps=2)
        assert axis.name == "period"
        assert axis.n_steps == 2

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_non_finite_bound_rejected(self, bound_name: str) -> None:
        # Judgment Day Phase-9 consolidated audit, item 2d: a NaN
        # min_value/max_value would silently compare `False` against
        # every generated value in `generate_optimization_grid()`,
        # disabling the declared bound instead of enforcing it.
        with pytest.raises(OptimizationError, match=bound_name):
            OptimizationAxis(name="period", step=1.0, **{bound_name: float("nan")})

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_infinite_bound_rejected(self, bound_name: str) -> None:
        with pytest.raises(OptimizationError, match=bound_name):
            OptimizationAxis(name="period", step=1.0, **{bound_name: float("inf")})

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_huge_int_bound_rejected_not_overflow_error(self, bound_name: str) -> None:
        # Judgment Day Phase-9 audit round 2, item RC5 follow-up: same
        # `OverflowError` guard as `step` above, applied to the bound.
        with pytest.raises(OptimizationError, match=bound_name):
            OptimizationAxis(name="period", step=1.0, **{bound_name: 10**400})

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_bool_bound_rejected(self, bound_name: str) -> None:
        with pytest.raises(OptimizationError, match=bound_name):
            OptimizationAxis(name="period", step=1.0, **{bound_name: True})

    def test_none_bounds_still_accepted(self) -> None:
        axis = OptimizationAxis(name="period", step=1.0)
        assert axis.min_value is None
        assert axis.max_value is None


class TestOptimizationConfigValidation:
    def test_empty_axes_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="axes"):
            OptimizationConfig(axes=())

    def test_duplicate_axis_names_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="unique"):
            OptimizationConfig(
                axes=(
                    OptimizationAxis(name="period", step=1.0),
                    OptimizationAxis(name="period", step=2.0),
                )
            )

    def test_max_grid_points_below_two_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="max_grid_points"):
            OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),), max_grid_points=1)

    def test_max_grid_points_above_ceiling_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="max_grid_points"):
            OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),),
                max_grid_points=MAX_GRID_POINTS + 1,
            )

    def test_min_trades_per_point_below_one_rejected(self) -> None:
        with pytest.raises(OptimizationError, match="min_trades_per_point"):
            OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),), min_trades_per_point=0
            )

    @pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
    def test_min_trades_per_point_non_int_rejected(self, bad: object) -> None:
        # Judgment Day Phase-9 consolidated audit, item 2b: a bare `< 1`
        # check lets `float('nan')` silently construct here (`nan < 1`
        # is `False`), disabling the evidence floor entirely instead of
        # rejecting it at construction.
        with pytest.raises(OptimizationError, match="min_trades_per_point"):
            OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),), min_trades_per_point=bad
            )

    @pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
    def test_max_grid_points_non_int_rejected(self, bad: object) -> None:
        # Judgment Day Phase-9 consolidated audit, item 2c: bool-/
        # int-type-required in addition to the [2, MAX_GRID_POINTS]
        # range check.
        with pytest.raises(OptimizationError, match="max_grid_points"):
            OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),), max_grid_points=bad
            )

    def test_valid_config_constructs_with_defaults(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),))
        assert config.max_grid_points == MAX_GRID_POINTS
        assert config.min_trades_per_point == 10

    def test_no_seed_field_exists(self) -> None:
        """Determinism (design decision "Determinism"): no randomness
        anywhere in `rtb.optimization` orchestration."""
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),))
        assert not hasattr(config, "seed")
