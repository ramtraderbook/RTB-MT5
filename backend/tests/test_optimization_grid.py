"""Tests for `rtb.optimization.grid.generate_optimization_grid()`
(change `phase-9b-candidate-optimization`, PR1, tasks 1.5-1.8).

Mandatory RED tests: written before `rtb/optimization/grid.py` existed.
Mirrors `test_sensitivity_grid.py`'s structure, adapted for the
CROSS-PRODUCT shape (spec `in-sample-optimization`, requirement
"Caller-Declared Axes Build a Full Cross-Product Grid" and "Hard
Grid-Point Ceiling Fails Closed Before Any Backtest")."""

from __future__ import annotations

import pytest

from rtb.optimization.config import (
    MAX_GRID_POINTS,
    OptimizationAxis,
    OptimizationConfig,
)
from rtb.optimization.errors import OptimizationGridError
from rtb.optimization.grid import generate_optimization_grid


class TestCrossProductShape:
    def test_zero_axes_yield_one_base_parameter_point(self) -> None:
        base_params = {"fixed_stop": 6, "target_r": 3}
        grid = generate_optimization_grid(base_params, OptimizationConfig(axes=()))

        assert len(grid) == 1
        assert grid[0].index == 0
        assert grid[0].offsets == {}
        assert grid[0].params == base_params

    def test_two_axes_cross_product(self) -> None:
        config = OptimizationConfig(
            axes=(
                OptimizationAxis(name="a", step=1.0, n_steps=1),  # 3 offsets: -1,0,1
                OptimizationAxis(name="b", step=2.0, n_steps=2),  # 5 offsets: -2..2
            )
        )
        grid = generate_optimization_grid({"a": 10.0, "b": 100.0}, config)

        assert len(grid) == 3 * 5
        assert [point.index for point in grid] == list(range(len(grid)))
        offset_pairs = {(point.offsets["a"], point.offsets["b"]) for point in grid}
        assert offset_pairs == {(a, b) for a in (-1, 0, 1) for b in (-2, -1, 0, 1, 2)}

    def test_single_axis_grid_has_2n_plus_1_points(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0, n_steps=2),))
        grid = generate_optimization_grid({"period": 14.0}, config)
        assert len(grid) == 5


class TestCeilingCheckedBeforeGeneration:
    def test_oversize_cross_product_raises_before_any_point_generated(self) -> None:
        config = OptimizationConfig(
            axes=(
                OptimizationAxis(name="a", step=1.0, n_steps=3),  # 7
                OptimizationAxis(name="b", step=1.0, n_steps=3),  # 7 -> 49 total
            ),
            max_grid_points=40,
        )
        with pytest.raises(OptimizationGridError, match="max_grid_points"):
            generate_optimization_grid({"a": 10.0, "b": 10.0}, config)

    def test_a_four_axis_grid_above_the_old_ceiling_actually_generates(self) -> None:
        """The motivating case for raising `MAX_GRID_POINTS` to 2000,
        pinned at the GENERATOR rather than only at the config.

        A four-axis design at the default `n_steps = 2` is `5**4 = 625`
        points. That was refused outright under the old ceiling of 100 —
        the generator raises, it never truncates, so the operator got
        zero measurements rather than a partial search. Nothing else in
        the suite builds a grid above 100, so a regression that
        re-tightened this check would keep every other test green while
        silently restoring the refusal the raise exists to remove.

        The count is asserted exactly, and 625 is a product of four odd
        factors — which is also the shape that makes an even total like
        1400 unreachable, whatever a design's per-axis value counts
        suggest."""
        config = OptimizationConfig(
            axes=(
                OptimizationAxis(name="a", step=1.0),
                OptimizationAxis(name="b", step=1.0),
                OptimizationAxis(name="c", step=1.0),
                OptimizationAxis(name="d", step=1.0),
            ),
            max_grid_points=1000,
        )
        grid = generate_optimization_grid(
            {"a": 10.0, "b": 20.0, "c": 30.0, "d": 40.0}, config
        )
        assert len(grid) == 625
        # Every point is distinct: a cross product that silently collapsed
        # duplicates would still satisfy a bare length check on a
        # generator that had started truncating.
        assert len({tuple(sorted(point.params.items())) for point in grid}) == 625

    def test_the_ceiling_still_refuses_above_the_declared_budget(self) -> None:
        """The raise did not relax the check, only the number it is
        compared against. `7**4 = 2401` exceeds even the new
        `MAX_GRID_POINTS`, so a config cannot declare a budget that
        admits it."""
        config = OptimizationConfig(
            axes=tuple(
                OptimizationAxis(name=name, step=1.0, n_steps=3)
                for name in ("a", "b", "c", "d")
            ),
            max_grid_points=MAX_GRID_POINTS,
        )
        with pytest.raises(OptimizationGridError, match="max_grid_points"):
            generate_optimization_grid(
                {"a": 10.0, "b": 20.0, "c": 30.0, "d": 40.0}, config
            )

    def test_at_ceiling_proceeds(self) -> None:
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="a", step=1.0, n_steps=1),),  # 3 points
            max_grid_points=3,
        )
        grid = generate_optimization_grid({"a": 10.0}, config)
        assert len(grid) == 3


class TestPerAxisPreflightRefusals:
    def test_missing_axis_name_refused(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="missing", step=1.0),))
        with pytest.raises(OptimizationGridError, match="missing"):
            generate_optimization_grid({"period": 14.0}, config)

    def test_non_numeric_base_value_refused(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),))
        with pytest.raises(OptimizationGridError, match="numeric"):
            generate_optimization_grid({"period": "14"}, config)

    def test_bool_base_value_refused(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),))
        with pytest.raises(OptimizationGridError, match="numeric"):
            generate_optimization_grid({"period": True}, config)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_base_value_refused(self, bad: float) -> None:
        # Judgment Day Phase-9 consolidated audit, item 2e: the
        # isinstance-numeric check alone lets a NaN/inf base value
        # through (both are real `float` instances) -- every generated
        # point's value would then also be non-finite.
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),))
        with pytest.raises(OptimizationGridError, match="finite"):
            generate_optimization_grid({"period": bad}, config)

    def test_huge_int_base_value_refused_not_overflow_error(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC5 (MUST): an `int`
        # too large for `math.isfinite()` to convert to `float` must
        # raise the typed `OptimizationGridError`, never an uncaught
        # `OverflowError` (confirmed: `math.isfinite(10**400)` itself
        # raises `OverflowError: int too large to convert to float`).
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
        with pytest.raises(OptimizationGridError, match="finite"):
            generate_optimization_grid({"period": 10**400}, config)

    def test_extreme_offset_overflow_to_non_finite_refused(self) -> None:
        # Judgment Day Phase-9 audit round 2, item CF5: `base_value` and
        # `axis.step` are each individually finite, but a ~1e308
        # `base_value` with NO declared `min_value`/`max_value` bound to
        # catch the overflow would otherwise silently generate a
        # non-finite grid point value.
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="lots", step=1e308, n_steps=2),)
        )
        with pytest.raises(OptimizationGridError, match="non-finite"):
            generate_optimization_grid({"lots": 1e308}, config)

    def test_extreme_offset_huge_int_overflow_refused_not_overflow_error(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC5 (MUST): with an
        # `int` base AND `int` step (both individually well within
        # float64 range), the EXTREME offset arithmetic
        # (`base + n_steps*step`) stays an EXACT, non-overflowing Python
        # `int` (e.g. `10**308 + 2*10**308 == 3*10**308`) -- unlike the
        # float-`1e308` sibling test above, this value never naturally
        # becomes `inf`, so `math.isfinite()` alone raises an uncaught
        # `OverflowError` on it instead of returning `False`. Must still
        # raise the typed `OptimizationGridError`.
        config = OptimizationConfig(axes=(OptimizationAxis(name="lots", step=10**308, n_steps=2),))
        with pytest.raises(OptimizationGridError, match="non-finite"):
            generate_optimization_grid({"lots": 10**308}, config)

    def test_int_base_with_float_step_refused(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=0.5),))
        with pytest.raises(OptimizationGridError, match="float"):
            generate_optimization_grid({"period": 14}, config)

    def test_extreme_offset_below_min_value_refused(self) -> None:
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="lots", step=1.0, n_steps=2, min_value=0.0),)
        )
        with pytest.raises(OptimizationGridError, match="min_value"):
            generate_optimization_grid({"lots": 1.0}, config)

    def test_extreme_offset_above_max_value_refused(self) -> None:
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="lots", step=1.0, n_steps=2, max_value=2.0),)
        )
        with pytest.raises(OptimizationGridError, match="max_value"):
            generate_optimization_grid({"lots": 1.0}, config)

    def test_no_clamping_ever(self) -> None:
        """A bound violation always raises -- the value is never
        silently clamped back into range."""
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="lots", step=1.0, n_steps=1, min_value=0.5),)
        )
        with pytest.raises(OptimizationGridError):
            generate_optimization_grid({"lots": 1.0}, config)


class TestDeterministicOrder:
    def test_offsets_ascending_zero_included(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0, n_steps=2),))
        grid = generate_optimization_grid({"period": 14.0}, config)
        assert [point.offsets["period"] for point in grid] == [-2, -1, 0, 1, 2]

    def test_axes_iterated_in_declared_order_index_is_enumeration_order(self) -> None:
        config = OptimizationConfig(
            axes=(
                OptimizationAxis(name="a", step=1.0, n_steps=1),
                OptimizationAxis(name="b", step=1.0, n_steps=1),
            )
        )
        grid = generate_optimization_grid({"a": 10.0, "b": 20.0}, config)
        expected_order = [
            (a, b) for a in (-1, 0, 1) for b in (-1, 0, 1)
        ]
        actual_order = [(point.offsets["a"], point.offsets["b"]) for point in grid]
        assert actual_order == expected_order
        assert [point.index for point in grid] == list(range(len(grid)))

    def test_two_calls_produce_byte_identical_grids(self) -> None:
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0, n_steps=2),))
        grid_a = generate_optimization_grid({"period": 14.0}, config)
        grid_b = generate_optimization_grid({"period": 14.0}, config)
        assert [p.to_dict() for p in grid_a] == [p.to_dict() for p in grid_b]
