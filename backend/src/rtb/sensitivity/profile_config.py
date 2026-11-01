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
class DistributionCriterion:
    """Distribution gate v1; quantiles use empirical type 7."""

    version: str
    min_profitable_neighbor_fraction: float = 0.8
    min_median_retention: float = 0.5

    def __post_init__(self) -> None:
        if self.version != "distribution-v1":
            raise SensitivityError("unsupported sensitivity criterion version")
        for value in (self.min_profitable_neighbor_fraction, self.min_median_retention):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
                raise SensitivityError("sensitivity criterion thresholds must be within (0, 1]")


def distribution_statistics(result: object) -> tuple[float, float, float] | None:
    """Neighbour profitable fraction, median and P25; type-7 linear interpolation."""
    import math

    values = [point.net_profit for point in result.point_results[1:]]
    if not values or any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in values):
        return None
    values.sort()

    def quantile(p: float) -> float:
        position = (len(values) - 1) * p
        lower = int(position)
        upper = values[min(lower + 1, len(values) - 1)]
        weight = position - lower
        return (1 - weight) * values[lower] + weight * upper

    stats = sum(x > 0 for x in values) / len(values), quantile(0.5), quantile(0.25)
    return stats if all(math.isfinite(value) for value in stats) else None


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


@dataclass(frozen=True, slots=True)
class DistributionOatConfig(SensitivityConfig):
    criterion: DistributionCriterion = DistributionCriterion("distribution-v1")
    mode: str = "distribution-oat-v1"

    def __post_init__(self) -> None:
        SensitivityConfig.__post_init__(self)
        if (self.mode != "distribution-oat-v1"
                or not isinstance(self.criterion, DistributionCriterion)):
            raise SensitivityError("invalid distribution OAT declaration")


@dataclass(frozen=True, slots=True)
class DistributionPercentageOatConfig(PercentageOatConfig):
    criterion: DistributionCriterion = DistributionCriterion("distribution-v1")

    def __post_init__(self) -> None:
        PercentageOatConfig.__post_init__(self)
        if not isinstance(self.criterion, DistributionCriterion):
            raise SensitivityError("invalid distribution OAT declaration")


def parse_sensitivity_config(raw: Mapping[str, object]) -> SensitivityConfig | PercentageOatConfig:
    values = dict(raw)
    if "criterion" in values:
        try:
            criterion = DistributionCriterion(**values.pop("criterion"))
            if values.get("mode") == "distribution-oat-v1":
                values["perturbations"] = tuple(
                    ParameterPerturbation(**axis) for axis in values["perturbations"]
                )
                return DistributionOatConfig(**values, criterion=criterion)
            if values.get("mode") == MODE:
                values["perturbations"] = tuple(
                    parse_profile_axis(axis) for axis in values["perturbations"]
                )
                values["eligible_parameters"] = tuple(
                    EligibleParameter(**item) for item in values["eligible_parameters"]
                )
                return DistributionPercentageOatConfig(**values, criterion=criterion)
            raise SensitivityError("distribution criterion requires an explicit OAT mode")
        except (KeyError, TypeError, OptimizationError) as error:
            raise SensitivityError("invalid distribution criterion declaration") from error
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
