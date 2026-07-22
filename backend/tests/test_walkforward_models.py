"""Tests for `rtb.walkforward.models` (change `campaign-walk-forward`,
PR1, task 2.7/3.3).

Mandatory RED tests: written before `rtb/walkforward/models.py`
existed. Covers `to_dict()` fixed key order, `to_json()` compact
byte-identical serialization, and `build_walk_forward_result()`'s
aggregation formulas -- INDEPENDENT hand-derived oracle values, not
golden-only (explicit lesson from the Monte-Carlo dropout bug: a
golden-only fixture can encode the SAME bug it is meant to catch).
"""

from __future__ import annotations

import pytest

from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.models import (
    FoldResult,
    FoldWindow,
    WalkForwardResult,
    build_walk_forward_result,
)


def _fold_result(index: int, net_profit: float, total_trades: int = 15) -> FoldResult:
    return FoldResult(
        index=index,
        from_date=f"2020-01-{index + 1:02d}",
        to_date=f"2020-02-{index + 1:02d}",
        net_profit=net_profit,
        profit_factor=1.5,
        expected_payoff=10.0,
        total_trades=total_trades,
        max_drawdown=100.0,
        max_drawdown_percent=5.0,
    )


def _matching_window(index: int) -> FoldWindow:
    """A `FoldWindow` whose `index`/`from_date`/`to_date` agree with
    `_fold_result(index, ...)`'s own -- FIX 5a requires
    `build_walk_forward_result()`'s two input tuples to correspond
    positionally, not merely by length."""
    return FoldWindow(
        index=index, from_date=f"2020-01-{index + 1:02d}", to_date=f"2020-02-{index + 1:02d}"
    )


class TestToDictFixedKeyOrder:
    def test_fold_window_to_dict_key_order(self) -> None:
        window = FoldWindow(index=0, from_date="2020-01-01", to_date="2020-02-05")
        assert list(window.to_dict().keys()) == ["index", "from_date", "to_date"]

    def test_fold_result_to_dict_key_order(self) -> None:
        result = _fold_result(0, 100.0)
        assert list(result.to_dict().keys()) == [
            "index",
            "from_date",
            "to_date",
            "net_profit",
            "profit_factor",
            "expected_payoff",
            "total_trades",
            "max_drawdown",
            "max_drawdown_percent",
        ]

    def test_walk_forward_result_to_dict_key_order(self) -> None:
        windows = (_matching_window(0),)
        results = (_fold_result(0, 100.0),)
        result = build_walk_forward_result(windows, results)
        assert list(result.to_dict().keys()) == [
            "n_folds",
            "fold_windows",
            "fold_results",
            "total_net_profit",
            "profitable_fold_fraction",
            "max_fold_profit_share",
            "worst_fold_net_profit",
        ]


class TestToJsonByteIdentical:
    def test_to_json_is_byte_identical_across_two_equal_constructions(self) -> None:
        windows = tuple(
            FoldWindow(index=i, from_date=f"2020-01-{i + 1:02d}", to_date=f"2020-02-{i + 1:02d}")
            for i in range(3)
        )
        results_a = tuple(_fold_result(i, 100.0 * (i + 1)) for i in range(3))
        results_b = tuple(_fold_result(i, 100.0 * (i + 1)) for i in range(3))

        result_a = build_walk_forward_result(windows, results_a)
        result_b = build_walk_forward_result(windows, results_b)

        assert result_a.to_json() == result_b.to_json()

    def test_to_json_uses_compact_separators(self) -> None:
        windows = (_matching_window(0),)
        results = (_fold_result(0, 100.0),)
        result = build_walk_forward_result(windows, results)
        json_text = result.to_json()
        assert ", " not in json_text
        assert ": " not in json_text


class TestAggregationHandDerivedOracle:
    """Independent hand-derived oracle cases (never golden-only) --
    the exact lesson from the Monte-Carlo dropout bug: compute the
    expected numbers BY HAND here, not by re-deriving them from the
    implementation under test."""

    def test_all_profitable_folds_equal_profit(self) -> None:
        # 5 folds, each net_profit=100 -> total=500, fraction=1.0,
        # dominance = 100 / 500 = 0.2, worst = 100.
        windows = tuple(_matching_window(i) for i in range(5))
        results = tuple(_fold_result(i, 100.0) for i in range(5))
        aggregate = build_walk_forward_result(windows, results)

        assert aggregate.total_net_profit == 500.0
        assert aggregate.profitable_fold_fraction == 1.0
        assert aggregate.max_fold_profit_share == 0.2
        assert aggregate.worst_fold_net_profit == 100.0

    def test_mixed_profitable_and_losing_folds(self) -> None:
        # profits: [300, -50, 200, -100, 50] -> total = 400
        # profitable folds: 300, 200, 50 -> 3/5 = 0.6
        # sum of positive = 300+200+50 = 550; max positive = 300
        # dominance = 300/550 = 0.545454...
        # worst = -100
        windows = tuple(_matching_window(i) for i in range(5))
        profits = [300.0, -50.0, 200.0, -100.0, 50.0]
        results = tuple(_fold_result(i, profit) for i, profit in enumerate(profits))
        aggregate = build_walk_forward_result(windows, results)

        assert aggregate.total_net_profit == 400.0
        assert aggregate.profitable_fold_fraction == 0.6
        assert abs(aggregate.max_fold_profit_share - (300.0 / 550.0)) < 1e-12
        assert aggregate.worst_fold_net_profit == -100.0

    def test_dominance_edge_case_one_fold_carries_the_whole_result(self) -> None:
        # profits: [1000, -10, -10, -10, -10] -> only 1 profitable fold.
        # fraction = 1/5 = 0.2; dominance = 1000/1000 = 1.0 (one lucky
        # window carries the ENTIRE positive result -- exactly the
        # failure mode design decision 2 targets).
        windows = tuple(_matching_window(i) for i in range(5))
        profits = [1000.0, -10.0, -10.0, -10.0, -10.0]
        results = tuple(_fold_result(i, profit) for i, profit in enumerate(profits))
        aggregate = build_walk_forward_result(windows, results)

        assert aggregate.profitable_fold_fraction == 0.2
        assert aggregate.max_fold_profit_share == 1.0
        assert aggregate.total_net_profit == 960.0

    def test_no_profitable_fold_zero_sentinel(self) -> None:
        windows = tuple(_matching_window(i) for i in range(3))
        results = tuple(_fold_result(i, -50.0) for i in range(3))
        aggregate = build_walk_forward_result(windows, results)

        assert aggregate.profitable_fold_fraction == 0.0
        assert aggregate.max_fold_profit_share == 0.0
        assert aggregate.total_net_profit == -150.0
        assert aggregate.worst_fold_net_profit == -50.0


class TestEmptyFoldResultsFailsClosed:
    """Fix 1: an empty `fold_results` tuple must raise a TYPED error
    (`FoldWindowError`), never a bare `ZeroDivisionError` from
    `len(profitable) / len(fold_results)`."""

    def test_empty_fold_results_raises_typed_error_not_zero_division(self) -> None:
        with pytest.raises(FoldWindowError):
            build_walk_forward_result((), ())

    def test_empty_fold_results_error_message_mentions_empty(self) -> None:
        with pytest.raises(FoldWindowError, match="zero"):
            build_walk_forward_result((), ())


class TestPositionalCorrespondenceRequired:
    """FIX 5a: equal LENGTH alone does not guarantee `fold_windows[i]`/
    `fold_results[i]` correspond positionally -- a mismatched
    index/from_date/to_date at any position must raise
    `FoldWindowError`."""

    def test_index_mismatch_at_a_position_rejected(self) -> None:
        windows = (
            _matching_window(0),
            FoldWindow(index=5, from_date="2020-01-02", to_date="2020-02-02"),
        )
        results = (_fold_result(0, 100.0), _fold_result(1, 90.0))
        with pytest.raises(FoldWindowError):
            build_walk_forward_result(windows, results)

    def test_from_date_mismatch_at_a_position_rejected(self) -> None:
        windows = (
            _matching_window(0),
            FoldWindow(index=1, from_date="1999-01-01", to_date="2020-02-02"),
        )
        results = (_fold_result(0, 100.0), _fold_result(1, 90.0))
        with pytest.raises(FoldWindowError):
            build_walk_forward_result(windows, results)

    def test_to_date_mismatch_at_a_position_rejected(self) -> None:
        windows = (
            _matching_window(0),
            FoldWindow(index=1, from_date="2020-01-02", to_date="1999-01-01"),
        )
        results = (_fold_result(0, 100.0), _fold_result(1, 90.0))
        with pytest.raises(FoldWindowError):
            build_walk_forward_result(windows, results)

    def test_fully_matching_windows_accepted(self) -> None:
        windows = tuple(_matching_window(i) for i in range(3))
        results = tuple(_fold_result(i, 100.0) for i in range(3))
        aggregate = build_walk_forward_result(windows, results)  # must not raise
        assert aggregate.n_folds == 3


class TestWalkForwardResultIsFrozen:
    def test_result_is_immutable(self) -> None:
        windows = (_matching_window(0),)
        results = (_fold_result(0, 100.0),)
        result = build_walk_forward_result(windows, results)
        assert isinstance(result, WalkForwardResult)
        try:
            result.total_net_profit = 0.0  # type: ignore[misc]
            raised = False
        except Exception:
            raised = True
        assert raised
