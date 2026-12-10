"""Read-only grid budget estimates; the target is a heuristic, not a standard."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from rtb.optimization.errors import OptimizationError


@dataclass(frozen=True, slots=True)
class BudgetAdvisory:
    combinations: int
    points: int
    selection: str
    coverage: float
    observations_per_level: tuple[float, ...]
    minimum_observations: float
    target: int
    recommended_budget: int
    alternative_combinations: int
    alternative_budget: int
    alternative_observations: float
    seconds_per_pass: float | None
    duration_seconds: float | None


def budget_advisory(
    level_counts: Sequence[int], budget: int, *, target_observations_per_level: int = 30,
    seconds_per_pass: float | None = None,
) -> BudgetAdvisory:
    """Estimate marginal averages, not guaranteed sampled hits or statistical sufficiency."""
    if not isinstance(level_counts, (list, tuple)) or not level_counts or any(
        type(level) is not int or level < 1 for level in level_counts
    ):
        raise OptimizationError("level counts must be nonempty positive integers")
    if type(budget) is not int or not 1 <= budget <= 1000:
        raise OptimizationError("budget must be an integer within [1,1000]")
    if type(target_observations_per_level) is not int or target_observations_per_level < 1:
        raise OptimizationError("target must be a positive integer")
    if seconds_per_pass is not None and (
        type(seconds_per_pass) not in (int, float)
        or not math.isfinite(seconds_per_pass) or seconds_per_pass <= 0
    ):
        raise OptimizationError("seconds per pass must be finite and positive")
    total = math.prod(level_counts)
    points = min(total, budget)
    observations = tuple(points / level for level in level_counts)
    alternative = 3 ** len(level_counts)
    alternative_budget = min(alternative, 3 * target_observations_per_level)
    return BudgetAdvisory(
        total, points, "full" if points == total else "sampled", points / total,
        observations, min(observations), target_observations_per_level,
        min(total, max(level_counts) * target_observations_per_level),
        alternative, alternative_budget, alternative_budget / 3,
        seconds_per_pass, points * seconds_per_pass if seconds_per_pass is not None else None,
    )


def render_budget_advisory(advisory: BudgetAdvisory) -> str:
    """Render estimates in doctor operator language."""
    average = sum(advisory.observations_per_level) / len(advisory.observations_per_level)
    lines = [
        "Optimization budget advisory (marginal averages, not guaranteed hits):",
        f"{advisory.points:,} of {advisory.combinations:,} possible combinations "
        f"({advisory.coverage:.1%}) - {advisory.selection}",
        f"Observations per level: {average:g} average (minimum expected "
        f"{advisory.minimum_observations:g})",
        f"Suggested for ~{advisory.target} per level: {advisory.recommended_budget:,} passes",
        f"With 3 levels per axis: {advisory.alternative_combinations:,} combinations; "
        f"{advisory.alternative_budget:,} passes ~ {advisory.alternative_observations:g} per level",
    ]
    if advisory.duration_seconds is not None:
        minutes = round(advisory.duration_seconds / 60)
        hours, minutes = divmod(minutes, 60)
        duration = f"{hours} h {minutes} min" if hours else f"{minutes} min"
        lines.append(f"Estimated duration: ~{duration} ({advisory.seconds_per_pass:g} s per pass)")
    return "\n".join(lines)
