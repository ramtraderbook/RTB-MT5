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
