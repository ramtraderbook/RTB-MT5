"""Tests for `rtb.sensitivity.models` (change `campaign-sensitivity`,
PR1, task 2.9/3.3).

Mandatory RED tests: written before `rtb/sensitivity/models.py` existed.
Covers `to_dict()` fixed key order, `to_json()` compact byte-identical
serialization, and `build_sensitivity_result()`'s aggregation formulas
-- INDEPENDENT hand-derived oracle values, not golden-only (the
Monte-Carlo dropout lesson: a golden-only fixture can encode the SAME
bug it is meant to catch).
"""

from __future__ import annotations

import pytest

from rtb.sensitivity.errors import GridSpecError
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    SensitivityResult,
    build_sensitivity_result,
)


def _point(index: int, param_name: str | None, offset: int, **params: object) -> GridPoint:
    return GridPoint(index=index, param_name=param_name, offset=offset, params=params)


def _point_result(
    index: int, param_name: str | None, offset: int, net_profit: float, total_trades: int = 15
) -> GridPointResult:
    return GridPointResult(
        index=index,
        param_name=param_name,
        offset=offset,
        net_profit=net_profit,
        profit_factor=1.5,
        expected_payoff=10.0,
        total_trades=total_trades,
        max_drawdown=100.0,
        max_drawdown_percent=5.0,
    )


class TestToDictFixedKeyOrder:
    def test_grid_point_to_dict_key_order(self) -> None:
        point = _point(0, None, 0, period=14)
        assert list(point.to_dict().keys()) == ["index", "param_name", "offset", "params"]

    def test_grid_point_result_to_dict_key_order(self) -> None:
        result = _point_result(0, None, 0, 100.0)
        assert list(result.to_dict().keys()) == [
            "index",
            "param_name",
            "offset",
            "net_profit",
            "profit_factor",
            "expected_payoff",
            "total_trades",
            "max_drawdown",
            "max_drawdown_percent",
        ]

    def test_sensitivity_result_to_dict_key_order(self) -> None:
        base_params = {"period": 14}
        points = (_point(0, None, 0, **base_params),)
        results = (_point_result(0, None, 0, 100.0),)
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert list(aggregate.to_dict().keys()) == [
            "n_points",
            "base_params",
            "grid_points",
            "point_results",
            "baseline_net_profit",
            "robust_point_fraction",
            "neighbor_degradation_threshold",
            "worst_point_net_profit",
        ]


class TestToJsonByteIdentical:
    def test_to_json_is_byte_identical_across_two_equal_constructions(self) -> None:
        base_params = {"period": 14}
        points = (
            _point(0, None, 0, **base_params),
            _point(1, "period", -1, period=13),
            _point(2, "period", 1, period=15),
        )
        results_a = (
            _point_result(0, None, 0, 100.0),
            _point_result(1, "period", -1, 80.0),
            _point_result(2, "period", 1, 90.0),
        )
        results_b = (
            _point_result(0, None, 0, 100.0),
            _point_result(1, "period", -1, 80.0),
            _point_result(2, "period", 1, 90.0),
        )

        result_a = build_sensitivity_result(
            base_params, points, results_a, max_neighbor_profit_degradation=0.5
        )
        result_b = build_sensitivity_result(
            base_params, points, results_b, max_neighbor_profit_degradation=0.5
        )

        assert result_a.to_json() == result_b.to_json()

    def test_to_json_uses_compact_separators(self) -> None:
        base_params = {"period": 14}
        points = (_point(0, None, 0, **base_params),)
        results = (_point_result(0, None, 0, 100.0),)
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        json_text = aggregate.to_json()
        assert ", " not in json_text
        assert ": " not in json_text


class TestBuildSensitivityResultRejectsLengthMismatch:
    def test_grid_points_point_results_length_mismatch_rejected(self) -> None:
        base_params = {"period": 14}
        points = (_point(0, None, 0, **base_params), _point(1, "period", 1, period=15))
        results = (_point_result(0, None, 0, 100.0),)

        with pytest.raises(GridSpecError, match="grid_points"):
            build_sensitivity_result(
                base_params, points, results, max_neighbor_profit_degradation=0.5
            )

    def test_empty_point_results_rejected(self) -> None:
        with pytest.raises(GridSpecError):
            build_sensitivity_result({}, (), (), max_neighbor_profit_degradation=0.5)


class TestAggregationHandDerivedOracle:
    """Independent hand-derived oracle cases (never golden-only)."""

    def test_all_neighbors_robust(self) -> None:
        # baseline=100; neighbors [90, 95, 110, 120] -- all > 0 and each
        # retains >= 50% of baseline (>= 50.0). fraction = 4/4 = 1.0.
        base_params = {"period": 14}
        points = (
            _point(0, None, 0, **base_params),
            _point(1, "period", -2, period=12),
            _point(2, "period", -1, period=13),
            _point(3, "period", 1, period=15),
            _point(4, "period", 2, period=16),
        )
        results = (
            _point_result(0, None, 0, 100.0),
            _point_result(1, "period", -2, 90.0),
            _point_result(2, "period", -1, 95.0),
            _point_result(3, "period", 1, 110.0),
            _point_result(4, "period", 2, 120.0),
        )
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert aggregate.baseline_net_profit == 100.0
        assert aggregate.robust_point_fraction == 1.0
        assert aggregate.worst_point_net_profit == 90.0
        assert aggregate.neighbor_degradation_threshold == 0.5

    def test_isolated_peak_fails_most_neighbors(self) -> None:
        # baseline=100; neighbors [-10, -10, -10, 500] -- only the
        # isolated 500 is profitable AND above threshold (50.0).
        # fraction = 1/4 = 0.25.
        base_params = {"period": 14}
        points = (_point(0, None, 0, **base_params),) + tuple(
            _point(i, "period", i, period=14 + i) for i in range(1, 5)
        )
        results = (
            _point_result(0, None, 0, 100.0),
            _point_result(1, "period", 1, -10.0),
            _point_result(2, "period", 2, -10.0),
            _point_result(3, "period", 3, -10.0),
            _point_result(4, "period", 4, 500.0),
        )
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert aggregate.robust_point_fraction == 0.25
        assert aggregate.worst_point_net_profit == -10.0

    def test_plateau_all_at_exact_degradation_threshold_passes(self) -> None:
        # baseline=100; degradation=0.5 -> threshold=50.0 exactly;
        # neighbors profitable and == 50.0 exactly count as robust (>=).
        base_params = {"period": 14}
        points = (_point(0, None, 0, **base_params),) + tuple(
            _point(i, "period", i, period=14 + i) for i in range(1, 3)
        )
        results = (
            _point_result(0, None, 0, 100.0),
            _point_result(1, "period", 1, 50.0),
            _point_result(2, "period", 2, 50.0),
        )
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert aggregate.robust_point_fraction == 1.0

    def test_just_below_degradation_threshold_fails(self) -> None:
        base_params = {"period": 14}
        points = (
            _point(0, None, 0, **base_params),
            _point(1, "period", 1, period=15),
        )
        results = (
            _point_result(0, None, 0, 100.0),
            _point_result(1, "period", 1, 49.99),
        )
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert aggregate.robust_point_fraction == 0.0

    def test_negative_neighbor_never_robust_even_if_small_loss(self) -> None:
        # net_profit must be > 0 REGARDLESS of the degradation threshold
        # -- a small loss is never "robust".
        base_params = {"period": 14}
        points = (
            _point(0, None, 0, **base_params),
            _point(1, "period", 1, period=15),
        )
        results = (
            _point_result(0, None, 0, 10.0),
            _point_result(1, "period", 1, -1.0),
        )
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.9
        )
        assert aggregate.robust_point_fraction == 0.0

    def test_worst_point_includes_baseline(self) -> None:
        base_params = {"period": 14}
        points = (
            _point(0, None, 0, **base_params),
            _point(1, "period", 1, period=15),
        )
        results = (
            _point_result(0, None, 0, 5.0),
            _point_result(1, "period", 1, 100.0),
        )
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert aggregate.worst_point_net_profit == 5.0


class TestSensitivityResultIsFrozen:
    def test_result_is_immutable(self) -> None:
        base_params = {"period": 14}
        points = (_point(0, None, 0, **base_params),)
        results = (_point_result(0, None, 0, 100.0),)
        aggregate = build_sensitivity_result(
            base_params, points, results, max_neighbor_profit_degradation=0.5
        )
        assert isinstance(aggregate, SensitivityResult)
        with pytest.raises(Exception):  # noqa: B017
            aggregate.baseline_net_profit = 0.0  # type: ignore[misc]
