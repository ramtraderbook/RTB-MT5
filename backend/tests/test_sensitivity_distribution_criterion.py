"""Each distribution-v1 rule decides on its own, through the public gate factory."""

from __future__ import annotations

import pytest

from rtb.campaign.sensitivity_gate import sensitivity_criterion_from_config
from rtb.sensitivity.models import GridPoint, GridPointResult, build_sensitivity_result
from rtb.sensitivity.profile_config import parse_sensitivity_config


def _config(**criterion: float):
    return parse_sensitivity_config({
        "mode": "distribution-oat-v1",
        "perturbations": [{"name": "period", "step": 1.0, "n_steps": 1}],
        "criterion": {"version": "distribution-v1", **criterion},
    })


def _result(baseline: float, neighbours: list[float]):
    points = [GridPoint(0, None, 0, {"period": 10})]
    points += [GridPoint(i, "period", i, {"period": 10 + i}) for i in range(1, len(neighbours) + 1)]
    results = [
        GridPointResult(index=p.index, param_name=p.param_name, offset=p.offset,
                        net_profit=net, profit_factor=1.1, expected_payoff=1.0,
                        total_trades=100, max_drawdown=10.0, max_drawdown_percent=1.0)
        for p, net in zip(points, [baseline, *neighbours], strict=True)
    ]
    return build_sensitivity_result(base_params={"period": 10}, grid_points=tuple(points),
                                    point_results=tuple(results),
                                    max_neighbor_profit_degradation=0.5)


@pytest.mark.parametrize("neighbours,expected", [
    # Profitable fraction alone fails: 7/9 = 0.78 < 0.8, median 100, P25 100.
    ([100.0] * 7 + [-10.0] * 2, False),
    ([100.0] * 8 + [-10.0], True),
    # Median alone fails: everything profitable, median 49.9 < 50.
    ([49.9] * 5, False),
    ([50.0] * 5, True),
])
def test_default_rules_decide_independently(neighbours, expected):
    assert sensitivity_criterion_from_config(_config())(_result(100.0, neighbours)) is expected


def test_p25_rule_decides_alone_when_fraction_threshold_is_lower():
    # With the default 0.8 fraction a non-positive P25 is already implied by a
    # failing fraction, so the P25 rule is isolated with a declared 0.6 fraction.
    config = _config(min_profitable_neighbor_fraction=0.6)
    assert sensitivity_criterion_from_config(config)(
        _result(100.0, [0.0, 0.0, 100.0, 100.0, 100.0])) is False
    assert sensitivity_criterion_from_config(config)(
        _result(100.0, [0.1, 0.1, 100.0, 100.0, 100.0])) is True


def test_worst_neighbour_is_not_a_veto():
    shape = [1651.97] + [3166.70] * 17
    assert sensitivity_criterion_from_config(_config())(_result(3537.85, shape)) is True


@pytest.mark.parametrize("criterion", [
    {"version": "distribution-v2"},
    {"version": "distribution-v1", "min_median_retention": 1.5},
    {"version": "distribution-v1", "min_profitable_neighbor_fraction": 0},
    {"version": "distribution-v1", "unknown": 1},
])
def test_malformed_declarations_refuse(criterion):
    from rtb.sensitivity.errors import SensitivityError

    with pytest.raises(SensitivityError):
        parse_sensitivity_config({
            "mode": "distribution-oat-v1",
            "perturbations": [{"name": "period", "step": 1.0, "n_steps": 1}],
            "criterion": criterion,
        })
