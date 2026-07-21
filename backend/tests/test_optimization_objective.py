"""Tests for `rtb.optimization.objective` (change
`phase-9b-candidate-optimization`, PR1, tasks 1.11-1.13).

Mandatory RED tests: written before `rtb/optimization/objective.py`
existed. Spec `in-sample-optimization`, requirement "Injectable
Risk-Adjusted Objective With Fail-Closed Selection"."""

from __future__ import annotations

import math

from rtb.optimization.models import OptimizationPointResult
from rtb.optimization.objective import mar_objective


def _point(
    *, index: int = 0, net_profit: float = 100.0, max_drawdown: float = 10.0, total_trades: int = 20
) -> OptimizationPointResult:
    return OptimizationPointResult(
        index=index,
        offsets={"period": 0},
        net_profit=net_profit,
        max_drawdown=max_drawdown,
        total_trades=total_trades,
    )


class TestDegeneratePointExcluded:
    def test_zero_max_drawdown_never_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        result = _point(max_drawdown=0.0)
        assert objective(result) is None

    def test_zero_max_drawdown_never_divides(self) -> None:
        """The objective must not raise `ZeroDivisionError` -- it fails
        closed to `None` instead of dividing by zero."""
        objective = mar_objective(min_trades_per_point=10)
        result = _point(max_drawdown=0.0, net_profit=100.0)
        assert objective(result) is None  # would raise if it ever divided

    def test_negative_max_drawdown_never_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        assert objective(_point(max_drawdown=-5.0)) is None


class TestOtherFailClosedGuards:
    def test_non_positive_net_profit_never_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        assert objective(_point(net_profit=0.0)) is None
        assert objective(_point(net_profit=-50.0)) is None

    def test_below_min_trades_never_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        assert objective(_point(total_trades=5)) is None

    def test_at_min_trades_is_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        assert objective(_point(total_trades=10)) is not None

    def test_non_finite_score_never_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        # An absurdly tiny max_drawdown could overflow net_profit/max_drawdown
        # to inf under real floats; simulate directly via a degenerate ratio.
        result = _point(net_profit=1e308, max_drawdown=1e-308)
        score = objective(result)
        assert score is None or math.isfinite(score)


class TestBestSelectablePointWins:
    def test_highest_score_wins_among_selectable(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        low = _point(index=0, net_profit=50.0, max_drawdown=10.0)  # score 5.0
        high = _point(index=1, net_profit=200.0, max_drawdown=10.0)  # score 20.0
        assert objective(high) > objective(low)

    def test_score_matches_net_profit_over_max_drawdown(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        result = _point(net_profit=100.0, max_drawdown=25.0)
        assert objective(result) == 4.0
