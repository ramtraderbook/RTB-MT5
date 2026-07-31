"""Tests for `rtb.sensitivity.config` (change `campaign-sensitivity`,
PR1, task 2.1).

Mandatory RED tests: written before `rtb/sensitivity/config.py` existed.
One rejection test per `__post_init__` branch, mirroring
`test_walkforward_config.py`'s validation coverage style.
"""

from __future__ import annotations

import pytest

from rtb.sensitivity.config import (
    DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION,
    DEFAULT_MIN_ROBUST_POINT_FRACTION,
    MAX_GRID_POINTS,
    ParameterPerturbation,
    SensitivityConfig,
)
from rtb.sensitivity.errors import SensitivityError


def _perturbation(name: str = "period", step: float = 1, n_steps: int = 2) -> ParameterPerturbation:
    return ParameterPerturbation(name=name, step=step, n_steps=n_steps)


class TestPerturbationsNonEmptyUnique:
    def test_empty_perturbations_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="perturbations"):
            SensitivityConfig(perturbations=())

    def test_duplicate_perturbation_names_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="unique"):
            SensitivityConfig(
                perturbations=(_perturbation(name="period"), _perturbation(name="period"))
            )

    def test_distinct_names_accepted(self) -> None:
        config = SensitivityConfig(
            perturbations=(_perturbation(name="period"), _perturbation(name="lots"))
        )
        assert len(config.perturbations) == 2


class TestMaxGridPointsBounds:
    def test_below_two_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="max_grid_points"):
            SensitivityConfig(perturbations=(_perturbation(),), max_grid_points=1)

    def test_above_ceiling_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="max_grid_points"):
            SensitivityConfig(perturbations=(_perturbation(),), max_grid_points=MAX_GRID_POINTS + 1)

    def test_at_lower_bound_accepted(self) -> None:
        config = SensitivityConfig(perturbations=(_perturbation(),), max_grid_points=2)
        assert config.max_grid_points == 2

    def test_at_ceiling_accepted(self) -> None:
        config = SensitivityConfig(
            perturbations=(_perturbation(),), max_grid_points=MAX_GRID_POINTS
        )
        assert config.max_grid_points == MAX_GRID_POINTS

    @pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
    def test_non_int_rejected(self, bad: object) -> None:
        # Judgment Day Phase-9 audit round 2, item CF4: bool-/int-type-
        # required in addition to the [2, MAX_GRID_POINTS] range check,
        # sibling of `rtb.optimization.config`'s identical hardening.
        with pytest.raises(SensitivityError, match="max_grid_points"):
            SensitivityConfig(perturbations=(_perturbation(),), max_grid_points=bad)


class TestMinTradesPerPoint:
    def test_below_one_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_trades_per_point"):
            SensitivityConfig(perturbations=(_perturbation(),), min_trades_per_point=0)

    def test_negative_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_trades_per_point"):
            SensitivityConfig(perturbations=(_perturbation(),), min_trades_per_point=-1)

    def test_at_lower_bound_accepted(self) -> None:
        config = SensitivityConfig(perturbations=(_perturbation(),), min_trades_per_point=1)
        assert config.min_trades_per_point == 1

    @pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
    def test_non_int_rejected(self, bad: object) -> None:
        # Judgment Day Phase-9 audit round 2, item CF4: a bare `< 1`
        # check lets `float('nan')` silently construct here (`nan < 1`
        # is `False`), disabling the evidence floor entirely -- sibling
        # of `rtb.optimization.config`'s identical hardening.
        with pytest.raises(SensitivityError, match="min_trades_per_point"):
            SensitivityConfig(perturbations=(_perturbation(),), min_trades_per_point=bad)


class TestMinRobustPointFraction:
    def test_zero_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_robust_point_fraction"):
            SensitivityConfig(perturbations=(_perturbation(),), min_robust_point_fraction=0.0)

    def test_negative_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_robust_point_fraction"):
            SensitivityConfig(perturbations=(_perturbation(),), min_robust_point_fraction=-0.1)

    def test_above_one_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_robust_point_fraction"):
            SensitivityConfig(perturbations=(_perturbation(),), min_robust_point_fraction=1.1)

    def test_at_upper_bound_accepted(self) -> None:
        config = SensitivityConfig(perturbations=(_perturbation(),), min_robust_point_fraction=1.0)
        assert config.min_robust_point_fraction == 1.0

    @pytest.mark.parametrize("bad", [None, "0.7", float("nan")])
    def test_non_numeric_rejected_as_a_typed_error(self, bad: object) -> None:
        """`None` reached a bare `0.0 < config.x <= 1.0` and raised an
        UNCAUGHT `TypeError`, not this module's own `SensitivityError`.
        Through `POST /campaigns` that escaped pydantic's
        `ValueError`-only conversion as an unhandled 500 -- the same class
        `rtb.robustness.config` already closed for every `MonteCarloConfig`
        numeric field. What is pinned here is the EXCEPTION TYPE, not just
        the refusal: `pytest.raises(SensitivityError)` fails on a
        `TypeError`, so the regression cannot come back silently.

        `float('nan')` is included because it is rejected by the RANGE arm
        rather than the type guard (`0.0 < nan <= 1.0` is `False`) -- it
        pins that the guard did not displace the check already covering
        it."""
        with pytest.raises(SensitivityError, match="min_robust_point_fraction"):
            SensitivityConfig(perturbations=(_perturbation(),), min_robust_point_fraction=bad)

    def test_bool_rejected_even_though_it_satisfies_the_range(self) -> None:
        """`True` is the case a range-only check cannot catch: `0.0 < True
        <= 1.0` is `True`, so before the type guard a boolean CONSTRUCTED
        successfully and became a 1.0 threshold nobody declared. Same
        bool-is-not-a-number discipline `max_grid_points`/
        `min_trades_per_point` above already carry."""
        with pytest.raises(SensitivityError, match="min_robust_point_fraction"):
            SensitivityConfig(perturbations=(_perturbation(),), min_robust_point_fraction=True)


class TestMaxNeighborProfitDegradation:
    def test_zero_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="max_neighbor_profit_degradation"):
            SensitivityConfig(
                perturbations=(_perturbation(),), max_neighbor_profit_degradation=0.0
            )

    def test_negative_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="max_neighbor_profit_degradation"):
            SensitivityConfig(
                perturbations=(_perturbation(),), max_neighbor_profit_degradation=-0.5
            )

    def test_above_one_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="max_neighbor_profit_degradation"):
            SensitivityConfig(
                perturbations=(_perturbation(),), max_neighbor_profit_degradation=1.5
            )

    def test_at_upper_bound_accepted(self) -> None:
        config = SensitivityConfig(
            perturbations=(_perturbation(),), max_neighbor_profit_degradation=1.0
        )
        assert config.max_neighbor_profit_degradation == 1.0

    @pytest.mark.parametrize("bad", [None, "0.5", float("nan")])
    def test_non_numeric_rejected_as_a_typed_error(self, bad: object) -> None:
        """Sibling of `TestMinRobustPointFraction`'s identical test -- see
        that docstring for the failure this pins."""
        with pytest.raises(SensitivityError, match="max_neighbor_profit_degradation"):
            SensitivityConfig(
                perturbations=(_perturbation(),), max_neighbor_profit_degradation=bad
            )

    def test_bool_rejected_even_though_it_satisfies_the_range(self) -> None:
        """Sibling of `TestMinRobustPointFraction`'s identical test."""
        with pytest.raises(SensitivityError, match="max_neighbor_profit_degradation"):
            SensitivityConfig(
                perturbations=(_perturbation(),), max_neighbor_profit_degradation=True
            )


class TestParameterPerturbationStep:
    def test_step_zero_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step=0)

    def test_step_negative_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step=-1)

    def test_step_nan_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step=float("nan"))

    def test_step_infinite_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step=float("inf"))

    def test_huge_int_step_rejected_not_overflow_error(self) -> None:
        # Judgment Day Phase-9 audit round 2, item RC5 follow-up
        # (sibling of `rtb.optimization.config`'s identical hardening):
        # an `int` too large for `math.isfinite()` to convert to
        # `float` must raise the typed `SensitivityError`, never an
        # uncaught `OverflowError`.
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step=10**400)

    def test_step_non_numeric_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step="1")  # type: ignore[arg-type]

    def test_step_bool_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="step"):
            ParameterPerturbation(name="period", step=True)


class TestParameterPerturbationNSteps:
    def test_n_steps_below_one_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="n_steps"):
            ParameterPerturbation(name="period", step=1, n_steps=0)

    def test_n_steps_negative_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="n_steps"):
            ParameterPerturbation(name="period", step=1, n_steps=-1)

    def test_n_steps_at_lower_bound_accepted(self) -> None:
        perturbation = ParameterPerturbation(name="period", step=1, n_steps=1)
        assert perturbation.n_steps == 1

    @pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
    def test_n_steps_non_int_rejected(self, bad: object) -> None:
        # Judgment Day Phase-9 audit round 2, item CF4: a bare `< 1`
        # check lets `float('nan')` silently construct here (`nan < 1`
        # is `False`), which later crashes as an uncaught `TypeError`
        # from `range(-n_steps, ...)` in `generate_perturbation_grid()`
        # -- sibling of `rtb.optimization.config`'s identical hardening.
        with pytest.raises(SensitivityError, match="n_steps"):
            ParameterPerturbation(name="period", step=1, n_steps=bad)  # type: ignore[arg-type]


class TestParameterPerturbationBounds:
    """Judgment Day Phase-9 audit round 2, item CF4: `min_value`/
    `max_value` had NO validation at all before this fix -- sibling of
    `rtb.optimization.config.OptimizationAxis`'s own `min_value`/
    `max_value` hardening (item 2d, round 1), never previously applied
    to `ParameterPerturbation`'s identical pair of fields, even though
    `rtb.sensitivity.grid.generate_perturbation_grid()` reads them the
    exact same way `rtb.optimization.grid` reads `OptimizationAxis`'s."""

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_non_finite_bound_rejected(self, bound_name: str) -> None:
        with pytest.raises(SensitivityError, match=bound_name):
            ParameterPerturbation(name="period", step=1, **{bound_name: float("nan")})

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_infinite_bound_rejected(self, bound_name: str) -> None:
        with pytest.raises(SensitivityError, match=bound_name):
            ParameterPerturbation(name="period", step=1, **{bound_name: float("inf")})

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_huge_int_bound_rejected_not_overflow_error(self, bound_name: str) -> None:
        # Judgment Day Phase-9 audit round 2, item RC5 follow-up: same
        # `OverflowError` guard as `step` above, applied to the bound.
        with pytest.raises(SensitivityError, match=bound_name):
            ParameterPerturbation(name="period", step=1, **{bound_name: 10**400})

    @pytest.mark.parametrize("bound_name", ["min_value", "max_value"])
    def test_bool_bound_rejected(self, bound_name: str) -> None:
        with pytest.raises(SensitivityError, match=bound_name):
            ParameterPerturbation(name="period", step=1, **{bound_name: True})

    def test_none_bounds_still_accepted(self) -> None:
        perturbation = ParameterPerturbation(name="period", step=1)
        assert perturbation.min_value is None
        assert perturbation.max_value is None


class TestDefaults:
    def test_default_construction_matches_design_defaults(self) -> None:
        config = SensitivityConfig(perturbations=(_perturbation(),))
        assert config.max_grid_points == MAX_GRID_POINTS
        assert config.min_trades_per_point == 10
        assert config.min_robust_point_fraction == DEFAULT_MIN_ROBUST_POINT_FRACTION
        assert config.max_neighbor_profit_degradation == DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION

    def test_field_defaults_come_from_the_single_source_of_truth_constants(self) -> None:
        assert DEFAULT_MIN_ROBUST_POINT_FRACTION == 0.7
        assert DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION == 0.5
        config = SensitivityConfig(perturbations=(_perturbation(),))
        assert config.min_robust_point_fraction == DEFAULT_MIN_ROBUST_POINT_FRACTION
        assert config.max_neighbor_profit_degradation == DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION

    def test_no_seed_field_exists(self) -> None:
        assert not hasattr(SensitivityConfig(perturbations=(_perturbation(),)), "seed")

    def test_config_is_frozen(self) -> None:
        config = SensitivityConfig(perturbations=(_perturbation(),))
        with pytest.raises(Exception):  # noqa: B017 -- FrozenInstanceError, dataclass-generic
            config.max_grid_points = 10  # type: ignore[misc]

    def test_perturbation_is_frozen(self) -> None:
        perturbation = _perturbation()
        with pytest.raises(Exception):  # noqa: B017
            perturbation.step = 2  # type: ignore[misc]
