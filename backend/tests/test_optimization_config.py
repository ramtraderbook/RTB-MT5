"""Tests for `rtb.optimization.config` (change
`phase-9b-candidate-optimization`, PR1, task 1.3).

Mandatory RED tests: written before `rtb/optimization/config.py` existed.
Mirrors `test_sensitivity_config.py`'s structure -- fail-closed
`__post_init__` validation on both `OptimizationAxis` and
`OptimizationConfig`, plus the "no seed field" determinism assertion.
"""

from __future__ import annotations

import pytest

from rtb.optimization.config import (
    DEFAULT_GRID_POINTS,
    MAX_GRID_POINTS,
    OptimizationAxis,
    OptimizationConfig,
    PromotionPolicyV1,
)
from rtb.optimization.errors import OptimizationError
from rtb.serialization import canonical_config_json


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
    def test_empty_axes_define_a_fixed_native_selection_plan(self) -> None:
        config = OptimizationConfig(axes=())

        assert config.axes == ()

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
        assert config.max_grid_points == DEFAULT_GRID_POINTS
        assert config.min_trades_per_point == 10

    def test_the_default_is_not_the_ceiling(self) -> None:
        """The two are SEPARATE constants and must stay separate.

        While one served as both, raising the ceiling raised every
        undeclared config's budget with it -- a spec refused today at 101
        points would quietly start spending 101 real terminal backtests
        that nobody asked for. Each grid point is a full sequential
        backtest over the whole in-sample window, so the budget is
        measured in hours; a campaign that wants the bigger search says
        so explicitly.

        This test is the pin. If a later edit collapses them back into
        one constant, it fails here rather than in someone's afternoon."""
        assert DEFAULT_GRID_POINTS < MAX_GRID_POINTS
        assert DEFAULT_GRID_POINTS == 100
        assert MAX_GRID_POINTS == 2000

    def test_a_declared_budget_above_the_default_is_accepted(self) -> None:
        """The whole point of raising the ceiling: a four-axis design is
        ordinary and 100 does not hold one. 1400 points was refused
        outright before this change -- zero measurements, not a partial
        search."""
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0),), max_grid_points=1400
        )
        assert config.max_grid_points == 1400

    def test_no_seed_field_exists(self) -> None:
        """Determinism (design decision "Determinism"): no randomness
        anywhere in `rtb.optimization` orchestration."""
        config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0),))
        assert not hasattr(config, "seed")

    def test_policy_decimals_share_canonical_string_bytes(self) -> None:
        from_json_number = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0),),
            promotion_quantum="1e-6",
            promotion_plateau_radius=1,  # type: ignore[arg-type]
            promotion_plateau_epsilon="-0",
        )
        from_api_string = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0),),
            promotion_quantum="0.000001",
            promotion_plateau_radius="1",
            promotion_plateau_epsilon="0",
        )

        assert (
            from_json_number.promotion_quantum,
            from_json_number.promotion_plateau_radius,
            from_json_number.promotion_plateau_epsilon,
        ) == ("0.000001", "1", "0")
        assert canonical_config_json(from_json_number) == canonical_config_json(from_api_string)
        assert PromotionPolicyV1(
            quantum=from_json_number.promotion_quantum,
            normalization_bounds={"period": ("1", "10")},
            plateau_radius=from_json_number.promotion_plateau_radius,
            plateau_epsilon=from_json_number.promotion_plateau_epsilon,
            minimum_neighbours=0,
            shortlist_k=3,
            minimum_k=1,
            objective_name="objective",
        ).canonical_sha256() == PromotionPolicyV1(
            quantum=from_api_string.promotion_quantum,
            normalization_bounds={"period": ("1", "10")},
            plateau_radius=from_api_string.promotion_plateau_radius,
            plateau_epsilon=from_api_string.promotion_plateau_epsilon,
            minimum_neighbours=0,
            shortlist_k=3,
            minimum_k=1,
            objective_name="objective",
        ).canonical_sha256()

    def test_policy_decimal_canonicalization_never_rounds_large_values(self) -> None:
        """Canonical text must not depend on Decimal's ambient 28-digit
        context: policy values are immutable identity material, so two
        distinct declarations must never collapse into one config hash."""
        value = "123456789012345678901234567890123456789.2500"
        equivalent = "123456789012345678901234567890123456789.25"
        different = "123456789012345678901234567890123456789.26"

        def policy_hash(config: OptimizationConfig) -> str:
            return PromotionPolicyV1(
                quantum=config.promotion_quantum,
                normalization_bounds={"period": ("1", "10")},
                plateau_radius=config.promotion_plateau_radius,
                plateau_epsilon=config.promotion_plateau_epsilon,
                minimum_neighbours=0,
                shortlist_k=3,
                minimum_k=1,
                objective_name="objective",
            ).canonical_sha256()

        for field in (
            "promotion_quantum",
            "promotion_plateau_radius",
            "promotion_plateau_epsilon",
        ):
            first = OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),), **{field: value}
            )
            same = OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),), **{field: equivalent}
            )
            second = OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),), **{field: different}
            )

            assert getattr(first, field) == equivalent
            assert canonical_config_json(first) == canonical_config_json(same)
            assert canonical_config_json(first) != canonical_config_json(second)
            assert policy_hash(first) != policy_hash(second)

    def test_fractional_policy_radius_is_preserved_as_a_decimal_string(self) -> None:
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0),),
            promotion_plateau_radius="0.1500",
        )

        assert config.promotion_plateau_radius == "0.15"

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("promotion_quantum", True),
            ("promotion_plateau_radius", 1.0),
            ("promotion_plateau_epsilon", float("nan")),
            ("promotion_plateau_epsilon", float("inf")),
            ("promotion_plateau_radius", "not-a-decimal"),
        ],
    )
    def test_policy_decimals_reject_noncanonical_input(self, field: str, value: object) -> None:
        with pytest.raises(ValueError, match=field):
            OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1.0),),
                **{field: value},  # type: ignore[arg-type]
            )


class TestTheCeilingIsNotTheDefaultAndNotTheSensitivityOne:
    """Three numbers, two of them named `MAX_GRID_POINTS`.

    Every assertion here is a DECISION PIN, not a property: each one
    fails the moment somebody changes a number, which is the point. Do
    not update one by deleting it -- update it by stating what decided
    the new value.

    The confusion these pin has already cost real advice. An agent read
    a stale docstring, reported the optimization ceiling as 100, and told
    an operator to cut axes before pinning a campaign's robustness config
    -- when the actual remedy was to DECLARE `max_grid_points`. A four-
    axis grid at the default step count (`5 ** 4 = 625`) was described as
    impossible; it fits inside 2000 with room to spare.

    The same episode quoted an EVEN grid size, which this engine cannot
    produce at all: totals are `prod(2 * n_steps + 1)`, a product of odd
    factors. That figure came from a design's per-axis VALUE counts --
    the quantity `rtb.flow.validator.MAX_TOTAL_GRID_COMBINATIONS` bounds
    -- which is a different measure of a different thing. Two ceilings,
    two formulas, two parameterisations; comparing a number from one
    against the other is the mistake, and `MAX_GRID_POINTS`' own
    docstring records an earlier instance of it.
    """

    def test_the_optimization_ceiling_is_2000(self) -> None:
        assert MAX_GRID_POINTS == 2000

    def test_the_undeclared_default_stayed_at_the_old_ceiling(self) -> None:
        """Split from the ceiling on purpose (change `grid-ceiling-and-
        honest-count`): raising both together would have multiplied every
        undeclared config's real terminal time by twenty, with nobody
        having asked for it."""
        assert DEFAULT_GRID_POINTS == 100
        assert DEFAULT_GRID_POINTS < MAX_GRID_POINTS

    def test_the_sensitivity_ceiling_is_a_different_number_entirely(self) -> None:
        """Same NAME, different module, fortyfold apart -- and both are
        re-exported from their package `__init__`, so an unqualified
        import of either shadows the other. A figure quoted without its
        module is ambiguous by a factor of 40."""
        from rtb.sensitivity.config import MAX_GRID_POINTS as SENSITIVITY_CEILING

        assert SENSITIVITY_CEILING == 50
        assert SENSITIVITY_CEILING != MAX_GRID_POINTS

    def test_a_four_axis_grid_at_the_default_step_count_fits(self) -> None:
        """The case that motivated raising the ceiling, and the one the
        wrong figure declared impossible.

        Each axis contributes `2 * n_steps + 1` values, so a four-axis
        grid at the default `n_steps = 2` is `5 ** 4`. It is refused
        under 100 and admissible under 2000 -- but only for a config that
        DECLARES the budget, since the default is still 100.
        """
        four_axes_at_default = 5**4
        assert four_axes_at_default == 625
        assert four_axes_at_default > DEFAULT_GRID_POINTS
        assert four_axes_at_default <= MAX_GRID_POINTS
