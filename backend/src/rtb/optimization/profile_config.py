"""Closed opt-in configuration; legacy dataclasses and JSON remain untouched.

Strategy/revision is a caller-approved reference, not an inferred approval verdict.
T0 supports absolute axes only. Percentage modes require the separate T1 contract.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, fields

from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import OptimizationError

MODE = "automatic-profile-v1"


def finite_number(value: object) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True, slots=True)
class EligibleParameter:
    name: str
    numeric_type: str
    baseline: int | float
    min_value: int | float
    max_value: int | float
    unit: str = "unspecified"

    def __post_init__(self) -> None:
        if (not isinstance(self.name, str) or not self.name
                or self.numeric_type not in ("int", "real")):
            raise OptimizationError("eligible name/type is invalid")
        if not isinstance(self.unit, str) or not self.unit:
            raise OptimizationError("eligible unit must be explicit or unspecified")
        if not all(finite_number(v) for v in (self.baseline, self.min_value, self.max_value)):
            raise OptimizationError("eligible baseline/bounds must be finite non-bool numbers")
        if self.numeric_type == "int" and any(
            type(v) is not int for v in (self.baseline, self.min_value, self.max_value)
        ):
            raise OptimizationError("integer eligibility requires integer baseline/bounds")
        if not self.min_value <= self.baseline <= self.max_value:
            raise OptimizationError("eligible baseline is outside legal bounds")


@dataclass(frozen=True, slots=True)
class AutomaticProfileConfig:
    axes: tuple[OptimizationAxis, ...]
    eligible_parameters: tuple[EligibleParameter, ...]
    strategy_id: str
    strategy_revision: str
    max_grid_points: int
    mode: str = MODE
    seed_label: str = "0"
    min_trades_per_point: int = 10
    promotion_shortlist_k: int = 3
    promotion_minimum_k: int = 1
    promotion_quantum: str = "0.000001"
    promotion_plateau_radius: str = "1"
    promotion_plateau_epsilon: str = "0"
    promotion_minimum_neighbours: int = 0

    def __post_init__(self) -> None:
        if self.mode != MODE:
            raise OptimizationError("unsupported optimization profile mode; percent unavailable")
        if type(self.max_grid_points) is not int or not 1 <= self.max_grid_points <= 1000:
            raise OptimizationError("automatic profile requires explicit budget within [1,1000]")
        for value in (self.strategy_id, self.strategy_revision, self.seed_label):
            if not isinstance(value, str) or not value:
                raise OptimizationError("strategy/revision/seed must be nonempty strings")
        if not isinstance(self.axes, tuple) or not all(
            isinstance(axis, OptimizationAxis) for axis in self.axes
        ):
            raise OptimizationError("automatic profile requires absolute axes; percent unavailable")
        if not isinstance(self.eligible_parameters, tuple) or not all(
            isinstance(item, EligibleParameter) for item in self.eligible_parameters
        ):
            raise OptimizationError("eligible allowlist must be a frozen typed tuple")
        names = [item.name for item in self.eligible_parameters]
        if len(names) != len(set(names)) or any(axis.name not in names for axis in self.axes):
            raise OptimizationError("axes must belong to the unique eligible allowlist")
        # Reuse all existing promotion/default validation without extending old fields.
        legacy = OptimizationConfig(
            self.axes, max_grid_points=max(2, self.max_grid_points),
            **{field.name: getattr(self, field.name) for field in fields(OptimizationConfig)
               if field.name not in ("axes", "max_grid_points")},
        )
        for name in ("promotion_quantum", "promotion_plateau_radius", "promotion_plateau_epsilon"):
            object.__setattr__(self, name, getattr(legacy, name))


def parse_optimization_config(
    raw: Mapping[str, object],
) -> OptimizationConfig | AutomaticProfileConfig:
    """Omitted mode retains the exact historical constructor and field set."""
    values = dict(raw)
    if "mode" not in values:
        values["axes"] = tuple(OptimizationAxis(**axis) for axis in values["axes"])
        return OptimizationConfig(**values)
    if values["mode"] != MODE:
        raise OptimizationError("unsupported optimization mode; percent unavailable until T1")
    try:
        values["axes"] = tuple(OptimizationAxis(**axis) for axis in values["axes"])
        values["eligible_parameters"] = tuple(
            EligibleParameter(**item) for item in values["eligible_parameters"]
        )
        return AutomaticProfileConfig(**values)
    except (KeyError, TypeError) as error:
        raise OptimizationError("automatic profile declaration is incomplete or unknown") from error
