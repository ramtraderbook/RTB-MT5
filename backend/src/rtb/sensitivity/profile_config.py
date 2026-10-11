"""Separate opt-in OAT declaration; historical dataclasses/canonical bytes stay intact."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from rtb.optimization.errors import OptimizationError
from rtb.optimization.profile_config import (
    AutomaticProfileConfig,
    EligibleParameter,
    PercentAxis,
    parse_profile_axis,
)
from rtb.sensitivity.config import (
    DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION,
    DEFAULT_MIN_ROBUST_POINT_FRACTION,
    ParameterPerturbation,
    SensitivityConfig,
)
from rtb.sensitivity.errors import SensitivityError

MODE = "percentage-oat-v1"


@dataclass(frozen=True, slots=True)
class PercentageOatConfig:
    perturbations: tuple[PercentAxis, ...]
    eligible_parameters: tuple[EligibleParameter, ...]
    strategy_id: str
    strategy_revision: str
    mode: str = MODE
    max_grid_points: int = 50
    min_trades_per_point: int = 10
    min_robust_point_fraction: float = DEFAULT_MIN_ROBUST_POINT_FRACTION
    max_neighbor_profit_degradation: float = DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION

    def __post_init__(self) -> None:
        if self.mode != MODE or not isinstance(self.perturbations, tuple) or not all(
            isinstance(axis, PercentAxis) for axis in self.perturbations
        ):
            raise SensitivityError("percentage OAT requires explicit typed percent axes")
        try:
            AutomaticProfileConfig(
                self.perturbations, self.eligible_parameters, self.strategy_id,
                self.strategy_revision, 1,
            )
        except OptimizationError as error:
            raise SensitivityError(str(error)) from error
        if any(type(item.baseline) is not (int if item.numeric_type == "int" else float)
               for item in self.eligible_parameters):
            raise SensitivityError("declared OAT baseline does not match its numeric type")
        # Reuse native threshold/cap validation, not an altered execution spec.
        SensitivityConfig(
            tuple(ParameterPerturbation(axis.name, 1) for axis in self.perturbations),
            self.max_grid_points, self.min_trades_per_point,
            self.min_robust_point_fraction, self.max_neighbor_profit_degradation,
        )


def parse_sensitivity_config(raw: Mapping[str, object]) -> SensitivityConfig | PercentageOatConfig:
    values = dict(raw)
    if "mode" not in values:
        values["perturbations"] = tuple(
            ParameterPerturbation(**axis) for axis in values["perturbations"]
        )
        return SensitivityConfig(**values)
    if values["mode"] != MODE:
        raise SensitivityError("unsupported sensitivity profile mode")
    try:
        values["perturbations"] = tuple(
            parse_profile_axis(axis) for axis in values["perturbations"]
        )
        values["eligible_parameters"] = tuple(
            EligibleParameter(**item) for item in values["eligible_parameters"]
        )
        return PercentageOatConfig(**values)
    except (KeyError, TypeError, OptimizationError) as error:
        raise SensitivityError("percentage OAT declaration is incomplete or invalid") from error
