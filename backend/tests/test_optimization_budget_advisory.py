import pytest

from rtb.optimization.budget_advisory import budget_advisory, render_budget_advisory
from rtb.optimization.errors import OptimizationError


def test_sample_and_render():
    result = budget_advisory([5] * 5, 25, seconds_per_pass=116)
    assert (result.combinations, result.points, result.selection, result.coverage) == (
        3125, 25, "sampled", .008
    )
    assert result.observations_per_level == (5,) * 5
    assert result.minimum_observations == 5
    assert result.recommended_budget == 150
    assert (result.alternative_combinations, result.alternative_budget,
            result.alternative_observations) == (243, 90, 30)
    assert result.duration_seconds == 2900
    assert "25 of 3,125" in render_budget_advisory(result)
    assert "48 min" in render_budget_advisory(result)


@pytest.mark.parametrize("levels,budget,total,points,minimum", [
    ([3, 5], 1000, 15, 15, 3), ([5], 1, 5, 1, .2),
    ([2, 5], 5, 10, 5, 1), ([5]*5, 1000, 3125, 1000, 200),
])
def test_cases(levels, budget, total, points, minimum):
    result = budget_advisory(levels, budget)
    assert (result.combinations, result.points, result.minimum_observations) == (
        total, points, minimum
    )
    assert result.selection == ("full" if total <= budget else "sampled")
    assert result.duration_seconds is None


@pytest.mark.parametrize("levels,budget,target,seconds", [
    ([], 1, 30, None), ([True], 1, 30, None), ([0], 1, 30, None),
    ([2], True, 30, None), ([2], 0, 30, None), ([2], 1001, 30, None),
    ([2], 1, True, None), ([2], 1, 0, None), ([2], 1, 30, -1),
    ([2], 1, 30, float('nan')),
])
def test_invalid(levels, budget, target, seconds):
    with pytest.raises(OptimizationError):
        budget_advisory(
            levels, budget, target_observations_per_level=target, seconds_per_pass=seconds
        )
