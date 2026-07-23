"""Tests for `rtb.optimization.objective` (change
`phase-9b-candidate-optimization`, PR1, tasks 1.11-1.13).

Mandatory RED tests: written before `rtb/optimization/objective.py`
existed. Spec `in-sample-optimization`, requirement "Injectable
Risk-Adjusted Objective With Fail-Closed Selection"."""

from __future__ import annotations

import math

import pytest

from rtb.optimization.errors import NoSelectablePointError, OptimizationGridError
from rtb.optimization.models import (
    OptimizationGridPoint,
    OptimizationPointResult,
    build_optimization_result,
)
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


class TestCustomObjectiveNonFiniteScoreNeverSelectable:
    """Judgment Day FIX-5: `build_optimization_result()` must guard
    against a NON-finite score from a caller-INJECTED custom objective
    -- one that does NOT share `mar_objective()`'s own `math.isfinite()`
    discipline -- treating it as NOT selectable, mirroring the default
    objective's own fail-closed guard, rather than letting a NaN reach
    `max()`/`min()` and raise an unhandled `ValueError`."""

    def _grid_and_results(self, n: int = 3) -> tuple:
        grid = tuple(
            OptimizationGridPoint(index=i, offsets={"period": i - 1}, params={"period": 14 + i})
            for i in range(n)
        )
        point_results = tuple(
            OptimizationPointResult(
                index=i, offsets={"period": i - 1}, net_profit=100.0, max_drawdown=10.0,
                total_trades=20,
            )
            for i in range(n)
        )
        return grid, point_results

    def test_nan_custom_objective_score_excluded_raises_no_selectable_point_error(self) -> None:
        grid, point_results = self._grid_and_results()

        def _nan_objective(result: OptimizationPointResult) -> float | None:
            return float("nan")

        with pytest.raises(NoSelectablePointError):
            build_optimization_result(
                {"period": 14}, grid, point_results,
                objective=_nan_objective, objective_name="nan_custom",
            )

    def test_nan_for_only_the_would_be_best_point_falls_back_to_next_finite_score(self) -> None:
        grid, point_results = self._grid_and_results()

        def _mixed_objective(result: OptimizationPointResult) -> float | None:
            # Index 1 would otherwise win (highest raw score) but reports
            # NaN -- it must be excluded, never crash `max()`/`min()`,
            # and never be silently "selected".
            if result.index == 1:
                return float("nan")
            return float(result.index)

        result = build_optimization_result(
            {"period": 14}, grid, point_results,
            objective=_mixed_objective, objective_name="mixed_custom",
        )
        assert result.best_index == 2
        assert result.best_score == 2.0
        # The raw NaN score is still preserved in the persisted record.
        assert math.isnan(result.scores[1])

    def test_infinite_custom_objective_score_also_excluded(self) -> None:
        grid, point_results = self._grid_and_results()

        def _inf_objective(result: OptimizationPointResult) -> float | None:
            return float("inf") if result.index == 0 else float(result.index)

        result = build_optimization_result(
            {"period": 14}, grid, point_results,
            objective=_inf_objective, objective_name="inf_custom",
        )
        assert result.best_index == 2
        assert math.isinf(result.scores[0])

    def test_huge_int_custom_objective_score_excluded_not_overflow_error(self) -> None:
        """Judgment Day Phase-9 audit round 2, item P2 (last `isfinite`
        sibling to RC5): a caller-INJECTED custom objective returning a
        Python `int` outside the float64 range (e.g. `10**400`) must be
        treated as NOT selectable, never let an uncaught `OverflowError`
        from bare `math.isfinite()` escape `build_optimization_result()`."""
        grid, point_results = self._grid_and_results()

        def _huge_int_objective(result: OptimizationPointResult) -> float | None:
            if result.index == 0:
                return 10**400
            return float(result.index)

        result = build_optimization_result(
            {"period": 14}, grid, point_results,
            objective=_huge_int_objective, objective_name="huge_int_custom",
        )
        assert result.best_index == 2
        assert result.scores[0] == 10**400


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


class TestPointIdentityCrossCheck:
    """Judgment Day Phase-9 consolidated audit, item 3: `grid_points`
    and `point_results` must correspond one-to-one BY IDENTITY
    (`index`/`offsets`), not merely by length -- selection indexes
    `grid_points[best_index]` positionally while the SCORE comes from
    `point_results`, so a permuted `point_results` sequence would
    otherwise silently select the wrong grid point's params for a given
    position's score."""

    @staticmethod
    def _grid() -> tuple[OptimizationGridPoint, ...]:
        return (
            OptimizationGridPoint(index=0, offsets={"period": -1}, params={"period": 13.0}),
            OptimizationGridPoint(index=1, offsets={"period": 0}, params={"period": 14.0}),
            OptimizationGridPoint(index=2, offsets={"period": 1}, params={"period": 15.0}),
        )

    @staticmethod
    def _honest_results() -> tuple[OptimizationPointResult, ...]:
        # Offsets MUST match `_grid()`'s own per-point offsets (unlike
        # `_point()`'s fixed `{"period": 0}` default) -- this class
        # exercises the identity cross-check itself, so the "honest"
        # fixture must be genuinely position-aligned by identity.
        return (
            OptimizationPointResult(
                index=0, offsets={"period": -1}, net_profit=50.0, max_drawdown=10.0,
                total_trades=20,
            ),
            OptimizationPointResult(
                index=1, offsets={"period": 0}, net_profit=75.0, max_drawdown=10.0,
                total_trades=20,
            ),
            OptimizationPointResult(
                index=2, offsets={"period": 1}, net_profit=100.0, max_drawdown=10.0,
                total_trades=20,
            ),
        )

    def test_permuted_point_results_raises(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        grid = self._grid()
        honest = self._honest_results()
        permuted = (honest[2], honest[0], honest[1])

        with pytest.raises(OptimizationGridError, match="point_results"):
            build_optimization_result(
                {"period": 14.0}, grid, permuted, objective=objective, objective_name="mar"
            )

    def test_honest_matching_identity_still_succeeds(self) -> None:
        objective = mar_objective(min_trades_per_point=10)
        grid = self._grid()
        honest = self._honest_results()

        result = build_optimization_result(
            {"period": 14.0}, grid, honest, objective=objective, objective_name="mar"
        )

        assert result.best_index == 2
