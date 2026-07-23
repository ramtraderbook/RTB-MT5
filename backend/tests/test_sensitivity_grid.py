"""Tests for `rtb.sensitivity.grid.generate_perturbation_grid()` (change
`campaign-sensitivity`, PR1, tasks 2.2-2.8).

Mandatory RED tests: written before `rtb/sensitivity/grid.py` existed.
"""

from __future__ import annotations

import pytest

from rtb.sensitivity.config import MAX_GRID_POINTS, ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.errors import GridSpecError
from rtb.sensitivity.grid import generate_perturbation_grid


def _config(*perturbations: ParameterPerturbation, max_grid_points: int = MAX_GRID_POINTS):
    return SensitivityConfig(perturbations=perturbations, max_grid_points=max_grid_points)


class TestBaselineIncludedOnce:
    def test_baseline_is_index_zero_and_unperturbed(self) -> None:
        base_params = {"period": 14, "lots": 0.1}
        config = _config(ParameterPerturbation(name="period", step=1, n_steps=2))
        grid = generate_perturbation_grid(base_params, config)

        assert grid[0].index == 0
        assert grid[0].param_name is None
        assert grid[0].offset == 0
        assert grid[0].params == base_params

    def test_baseline_appears_exactly_once(self) -> None:
        base_params = {"period": 14}
        config = _config(ParameterPerturbation(name="period", step=1, n_steps=3))
        grid = generate_perturbation_grid(base_params, config)

        baseline_points = [p for p in grid if p.param_name is None]
        assert len(baseline_points) == 1
        assert baseline_points[0] is grid[0]


class TestOneAtATimeSingleParamDiffers:
    def test_every_non_baseline_point_differs_in_exactly_one_param(self) -> None:
        base_params = {"period": 14, "lots": 0.1, "threshold": 5}
        config = _config(
            ParameterPerturbation(name="period", step=1, n_steps=2),
            ParameterPerturbation(name="lots", step=0.1, n_steps=1),
        )
        grid = generate_perturbation_grid(base_params, config)

        for point in grid[1:]:
            differing = [
                key for key in base_params if point.params[key] != base_params[key]
            ]
            assert differing == [point.param_name]

    def test_offsets_ascend_in_declared_order_per_param(self) -> None:
        base_params = {"period": 14, "lots": 0.1}
        config = _config(
            ParameterPerturbation(name="period", step=1, n_steps=2),
            ParameterPerturbation(name="lots", step=0.1, n_steps=1),
        )
        grid = generate_perturbation_grid(base_params, config)

        period_points = [p for p in grid if p.param_name == "period"]
        lots_points = [p for p in grid if p.param_name == "lots"]
        assert [p.offset for p in period_points] == [-2, -1, 1, 2]
        assert [p.offset for p in lots_points] == [-1, 1]
        # period's points precede lots's points -- declared order.
        assert grid.index(period_points[0]) < grid.index(lots_points[0])


class TestCountFormula:
    def test_total_matches_linear_formula_not_cross_product(self) -> None:
        base_params = {"a": 1, "b": 2, "c": 3, "d": 4}
        config = _config(
            ParameterPerturbation(name="a", step=1, n_steps=2),
            ParameterPerturbation(name="b", step=1, n_steps=1),
            ParameterPerturbation(name="c", step=1, n_steps=3),
            ParameterPerturbation(name="d", step=1, n_steps=1),
        )
        grid = generate_perturbation_grid(base_params, config)

        expected_total = 1 + (2 * 2 + 2 * 1 + 2 * 3 + 2 * 1)
        assert len(grid) == expected_total
        # NEVER the cross-product S^P (5 values each ^ 4 params = 625).
        assert len(grid) != 5**4

    def test_single_param_two_steps_yields_five_points(self) -> None:
        grid = generate_perturbation_grid(
            {"period": 14}, _config(ParameterPerturbation(name="period", step=1, n_steps=2))
        )
        assert len(grid) == 5


class TestAbsentParamFailsClosed:
    def test_declared_param_absent_from_base_params_raises_zero_points(self) -> None:
        config = _config(ParameterPerturbation(name="missing", step=1, n_steps=2))
        with pytest.raises(GridSpecError, match="missing"):
            generate_perturbation_grid({"period": 14}, config)


class TestTypeAndBoundsFailClosed:
    def test_bool_base_value_rejected(self) -> None:
        config = _config(ParameterPerturbation(name="flag", step=1, n_steps=1))
        with pytest.raises(GridSpecError):
            generate_perturbation_grid({"flag": True}, config)

    def test_non_numeric_base_value_rejected(self) -> None:
        config = _config(ParameterPerturbation(name="mode", step=1, n_steps=1))
        with pytest.raises(GridSpecError):
            generate_perturbation_grid({"mode": "aggressive"}, config)

    def test_int_base_with_float_step_rejected(self) -> None:
        config = _config(ParameterPerturbation(name="period", step=0.5, n_steps=1))
        with pytest.raises(GridSpecError):
            generate_perturbation_grid({"period": 14}, config)

    def test_float_base_with_float_step_accepted(self) -> None:
        grid = generate_perturbation_grid(
            {"lots": 0.1}, _config(ParameterPerturbation(name="lots", step=0.05, n_steps=1))
        )
        assert len(grid) == 3

    def test_int_base_with_int_step_accepted(self) -> None:
        grid = generate_perturbation_grid(
            {"period": 14}, _config(ParameterPerturbation(name="period", step=1, n_steps=1))
        )
        assert len(grid) == 3

    def test_value_below_min_bound_rejected_no_clamping(self) -> None:
        config = _config(
            ParameterPerturbation(name="period", step=5, n_steps=2, min_value=10.0)
        )
        with pytest.raises(GridSpecError):
            generate_perturbation_grid({"period": 14.0}, config)

    def test_value_above_max_bound_rejected_no_clamping(self) -> None:
        config = _config(
            ParameterPerturbation(name="period", step=5, n_steps=2, max_value=20.0)
        )
        with pytest.raises(GridSpecError):
            generate_perturbation_grid({"period": 14.0}, config)

    def test_value_within_bounds_accepted(self) -> None:
        config = _config(
            ParameterPerturbation(name="period", step=1, n_steps=2, min_value=10.0, max_value=20.0)
        )
        grid = generate_perturbation_grid({"period": 14.0}, config)
        assert len(grid) == 5

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_base_value_refused(self, bad: float) -> None:
        # Judgment Day Phase-9 audit round 2, item RC2 (applying item
        # RC5's hardened treatment here too): the isinstance-numeric
        # check alone lets a NaN/inf base value through -- every
        # perturbed point's value would then also be non-finite.
        config = _config(ParameterPerturbation(name="period", step=1.0, n_steps=1))
        with pytest.raises(GridSpecError, match="finite"):
            generate_perturbation_grid({"period": bad}, config)

    def test_huge_int_base_value_refused_not_overflow_error(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC2/RC5: an `int` too
        # large for `math.isfinite()` to convert to `float` must raise
        # the typed `GridSpecError`, never an uncaught `OverflowError`.
        config = _config(ParameterPerturbation(name="period", step=1, n_steps=1))
        with pytest.raises(GridSpecError, match="finite"):
            generate_perturbation_grid({"period": 10**400}, config)

    def test_extreme_offset_overflow_to_non_finite_refused(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC2 (applying item
        # CF5/RC5's overflow guard here too): `base_value` and `step`
        # are each individually finite, but a ~1e308 `base_value` with
        # NO declared `min_value`/`max_value` bound to catch the
        # overflow would otherwise silently generate a non-finite grid
        # point value.
        config = _config(ParameterPerturbation(name="lots", step=1e308, n_steps=2))
        with pytest.raises(GridSpecError, match="non-finite"):
            generate_perturbation_grid({"lots": 1e308}, config)

    def test_extreme_offset_huge_int_overflow_refused_not_overflow_error(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC2/RC5: with an
        # `int` base AND `int` step (both individually well within
        # float64 range), the extreme offset arithmetic stays an EXACT,
        # non-overflowing Python `int` (e.g. `10**308 + 2*10**308 ==
        # 3*10**308`) that `math.isfinite()` alone cannot convert to
        # `float` without an uncaught `OverflowError`.
        config = _config(ParameterPerturbation(name="lots", step=10**308, n_steps=2))
        with pytest.raises(GridSpecError, match="non-finite"):
            generate_perturbation_grid({"lots": 10**308}, config)


class TestCapChecksBeforeAnyPoint:
    def test_formula_total_exceeding_cap_raises_zero_dispatchable(self) -> None:
        config = _config(
            ParameterPerturbation(name="a", step=1, n_steps=20),
            ParameterPerturbation(name="b", step=1, n_steps=20),
            max_grid_points=10,
        )
        with pytest.raises(GridSpecError, match="max_grid_points"):
            generate_perturbation_grid({"a": 1, "b": 1}, config)

    def test_cap_check_precedes_absent_param_check(self) -> None:
        # Even a MISSING param must not delay the cap failure -- the cap
        # check runs first, using only config, no base_params lookups.
        config = _config(
            ParameterPerturbation(name="missing_a", step=1, n_steps=20),
            ParameterPerturbation(name="missing_b", step=1, n_steps=20),
            max_grid_points=10,
        )
        with pytest.raises(GridSpecError, match="max_grid_points"):
            generate_perturbation_grid({}, config)


class TestDeterminism:
    def test_same_inputs_produce_byte_identical_grids(self) -> None:
        base_params = {"period": 14, "lots": 0.1}
        config = _config(
            ParameterPerturbation(name="period", step=1, n_steps=2),
            ParameterPerturbation(name="lots", step=0.05, n_steps=1),
        )
        grid_a = generate_perturbation_grid(base_params, config)
        grid_b = generate_perturbation_grid(base_params, config)

        assert grid_a == grid_b
        assert [p.to_dict() for p in grid_a] == [p.to_dict() for p in grid_b]


class TestNoRoundingOfPerturbedValues:
    """Task 3.5 note: float perturbed values are NOT quantized -- the
    exact `base + offset*step` float arithmetic result is preserved,
    even when it produces an ugly binary-float artifact."""

    def test_perturbed_float_value_is_not_rounded(self) -> None:
        config = _config(ParameterPerturbation(name="lots", step=0.1, n_steps=1))
        grid = generate_perturbation_grid({"lots": 0.1}, config)
        plus_one = next(p for p in grid if p.offset == 1)
        assert plus_one.params["lots"] == 0.1 + 1 * 0.1
