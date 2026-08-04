"""Tests for `rtb.reporting.surface`.

A surface plot's whole value rests on one property: ADJACENT CELLS ARE
ADJACENT PARAMETER VALUES. Break it and the picture still renders, still
looks like a heatmap, and answers the opposite of the question it was
drawn for. So the ordering rule gets as much attention here as the
arithmetic.

The other failure mode is conflating DISCARDED with BAD. A point the
objective excluded for lack of evidence is not a point that lost money,
and a layout that colours both on one scale puts a cell nobody evaluated
in the middle of the ridge a reader is following.
"""

from __future__ import annotations

import pytest

from rtb.reporting.models import GridPoint, GridSummary, RunIdentity
from rtb.reporting.surface import (
    LAYOUT_MATRIX,
    LAYOUT_NONE,
    LAYOUT_SMALL_MULTIPLES,
    LAYOUT_STRIP,
    MAXIMUM_PANELS,
    build_surface,
)

IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")


def _point(
    label: str,
    parameters: dict[str, str],
    *,
    net: float = 10.0,
    score: float | None = 1.0,
    trades: int = 50,
    selected: bool = False,
) -> GridPoint:
    return GridPoint(
        label=label,
        parameters=tuple(parameters.items()),
        net_profit=net,
        profit_factor=None,
        trade_count=trades,
        max_drawdown=100.0,
        return_to_max_drawdown=net / 100.0,
        score=score,
        selected=selected,
    )


def _four_axis_points() -> list[GridPoint]:
    """A grid whose panel axes exceed the readable cap.

    Four axes with four values each. The two matrix axes leave two panel
    axes at four values apiece -- sixteen panels, past `MAXIMUM_PANELS`.
    """
    values = ("1", "2", "3", "4")
    return [
        _point(
            f"#{a}{b}{c}{d}",
            {"a": a, "b": b, "c": c, "d": d},
        )
        for a in values
        for b in values
        for c in values
        for d in values
    ]


def _summary(points, axes, kind: str = "optimization") -> GridSummary:
    return GridSummary(
        identity=IDENTITY,
        kind=kind,
        points=tuple(points),
        axis_names=tuple(axes),
        selected_label=None,
        unselectable_reason=None,
    )


# --------------------------------------------------------------------------
# the ordering property
# --------------------------------------------------------------------------


class TestAxisValuesAreOrderedNumerically:
    def test_a_numeric_axis_sorts_as_numbers_not_as_strings(self):
        """`100` must not land between `10` and `50`.

        Values arrive as strings, so a plain sort produces
        ["10", "100", "50"] -- which shuffles the heatmap's columns and
        destroys the one property a surface plot depends on. The picture
        still renders and still looks correct.
        """
        summary = _summary(
            [_point(f"#{index}", {"period": value}) for index, value in enumerate(
                ["50", "10", "100", "200"]
            )],
            ["period"],
        )
        surface = build_surface(summary)
        assert surface.column_values == ("10", "50", "100", "200")

    def test_a_mixed_axis_still_orders_deterministically(self):
        """A non-numeric value must not make the ordering arbitrary.

        Falling back to lexicographic keeps two runs of the same grid
        drawing the same page, which is the weaker guarantee but still a
        guarantee.
        """
        summary = _summary(
            [_point(f"#{i}", {"mode": v}) for i, v in enumerate(["fast", "10", "slow"])],
            ["mode"],
        )
        assert build_surface(summary).column_values == ("10", "fast", "slow")


# --------------------------------------------------------------------------
# layout selection
# --------------------------------------------------------------------------


class TestLayoutSelection:
    def test_two_axes_make_a_matrix(self):
        points = [
            _point(f"#{a}{b}", {"x": str(a), "y": str(b)})
            for a in (1, 2)
            for b in (1, 2, 3)
        ]
        surface = build_surface(_summary(points, ["x", "y"]))
        assert surface.layout == LAYOUT_MATRIX
        assert surface.row_axis == "x"
        assert surface.column_axis == "y"
        assert surface.row_values == ("1", "2")
        assert surface.column_values == ("1", "2", "3")
        assert len(surface.panels) == 1
        assert len(surface.panels[0].cells) == 6

    def test_one_axis_makes_a_strip_with_no_row_dimension(self):
        points = [_point(f"#{v}", {"x": str(v)}) for v in (1, 2, 3)]
        surface = build_surface(_summary(points, ["x"]))
        assert surface.layout == LAYOUT_STRIP
        assert surface.row_axis is None
        assert surface.row_values == ()
        assert surface.column_values == ("1", "2", "3")
        assert len(surface.panels[0].cells) == 3

    def test_no_axes_yields_no_layout_with_a_stated_reason(self):
        """A walk-forward fold's coordinate is its window, not a parameter.

        The aggregates and the medians are still reported: they do not
        depend on a layout, and a structure that cannot be drawn is not a
        structure that cannot be summarised.
        """
        points = [_point("fold 1", {}, net=5.0), _point("fold 2", {}, net=-5.0)]
        surface = build_surface(_summary(points, []))
        assert surface.layout == LAYOUT_NONE
        assert surface.unavailable_reason == "no_axes"
        assert surface.measured_count == 2
        assert surface.median_net_profit == pytest.approx(0.0)

    def test_three_axes_become_small_multiples(self):
        points = [
            _point(
                f"#{a}{b}{c}",
                {"panel": str(a), "x": str(b), "y": str(c)},
            )
            for a in (1, 2)
            for b in (1, 2, 3)
            for c in (1, 2, 3)
        ]
        surface = build_surface(_summary(points, ["panel", "x", "y"]))
        assert surface.layout == LAYOUT_SMALL_MULTIPLES
        # The two axes with the MOST distinct values become the matrix;
        # `panel` has two and is held fixed per panel.
        assert surface.panel_axes == ("panel",)
        assert surface.row_axis == "x"
        assert surface.column_axis == "y"
        assert len(surface.panels) == 2
        assert surface.panels[0].coordinates == (("panel", "1"),)

    def test_too_many_panels_is_declared_rather_than_truncated(self):
        """A partial set of panels presented as the whole surface is the
        exact failure the layout exists to prevent.

        Four axes of four values each: the two matrix axes leave two
        panel axes, so 4 x 4 = 16 panels -- past the readable cap. Every
        axis carries the SAME number of values on purpose, because the
        selection rule ranks by distinct-value count and a lopsided grid
        would be absorbed into the matrix instead of reaching the cap.
        """
        points = _four_axis_points()
        # The fixture's premise, ASSERTED rather than assumed: two panel
        # axes of four values each is sixteen panels, and sixteen must
        # actually exceed the cap for this test to be testing anything.
        assert 4 * 4 > MAXIMUM_PANELS
        surface = build_surface(_summary(points, ["a", "b", "c", "d"]))
        assert surface.layout == LAYOUT_NONE
        assert surface.unavailable_reason == "too_many_panels"
        assert surface.panels == ()

        # THE COUNT THE MESSAGE QUOTES, carried on the surface. The page
        # substitutes it into "would need {panels} panels", and deriving
        # it from `panels` instead reads 0 on precisely this branch --
        # a fabricated number on the sentence explaining the absence.
        assert surface.required_panel_count == 16
        assert surface.required_panel_count > MAXIMUM_PANELS
        assert len(surface.panels) != surface.required_panel_count

    def test_an_axis_no_point_carries_is_dropped(self):
        """It would draw a dimension of one empty value: a matrix of holes
        that says nothing and reads as a defect."""
        points = [_point(f"#{v}", {"x": str(v)}) for v in (1, 2)]
        surface = build_surface(_summary(points, ["x", "never_supplied"]))
        assert surface.layout == LAYOUT_STRIP
        assert surface.column_axis == "x"


# --------------------------------------------------------------------------
# discarded is not bad
# --------------------------------------------------------------------------


class TestDiscardedIsNotBad:
    def test_a_point_with_no_score_is_marked_discarded_and_still_measured(self):
        points = [
            _point("#0", {"x": "1"}, net=-40.0, score=None),
            _point("#1", {"x": "2"}, net=-40.0, score=0.5),
        ]
        surface = build_surface(_summary(points, ["x"]))
        cells = {cell.column_value: cell for cell in surface.panels[0].cells}
        assert cells["1"].discarded is True
        assert cells["1"].measured is True
        # THE NET IS STILL CARRIED. The objective set the point aside; it
        # did not fail to measure it, and a page that blanked the value
        # would erase most of a grid whose objective is selective.
        assert cells["1"].net_profit == pytest.approx(-40.0)
        assert cells["2"].discarded is False

    def test_the_discarded_count_counts_absent_scores_not_bad_ones(self):
        points = [
            _point("#0", {"x": "1"}, net=-40.0, score=None),
            _point("#1", {"x": "2"}, net=-40.0, score=-9.0),
            _point("#2", {"x": "3"}, net=10.0, score=1.0),
        ]
        surface = build_surface(_summary(points, ["x"]))
        assert surface.discarded_count == 1
        assert surface.profitable_count == 1

    def test_a_hole_in_the_grid_is_not_a_zero(self):
        """A ragged point list -- what `AllPointsUnprofitableError` carries
        -- leaves cells with no point at all."""
        points = [
            _point("#0", {"x": "1", "y": "1"}),
            _point("#1", {"x": "2", "y": "2"}),
        ]
        surface = build_surface(_summary(points, ["x", "y"]))
        holes = [cell for cell in surface.panels[0].cells if not cell.measured]
        assert len(holes) == 2
        assert all(cell.net_profit is None for cell in holes)


# --------------------------------------------------------------------------
# the overfitting reading
# --------------------------------------------------------------------------


class TestTheOverfittingReading:
    def test_the_median_is_reported_alongside_the_maximum(self):
        """A best point is a maximum over a sample; the median says what
        the family is worth."""
        nets = [-100.0, -50.0, -10.0, 5.0, 200.0]
        points = [
            _point(f"#{index}", {"x": str(index)}, net=net)
            for index, net in enumerate(nets)
        ]
        surface = build_surface(_summary(points, ["x"]))
        assert surface.median_net_profit == pytest.approx(-10.0)
        assert surface.profitable_count == 2
        assert surface.profitable_share_percent == pytest.approx(40.0)

    def test_the_search_cost_is_the_number_of_points_under_its_own_name(self):
        """Best-of-25 and best-of-3 are different claims about the same
        best, and the count is read for that rather than as progress."""
        points = [_point(f"#{i}", {"x": str(i)}) for i in range(25)]
        surface = build_surface(_summary(points, ["x"]))
        assert surface.search_cost == 25
        assert surface.search_cost == surface.measured_count

    def test_the_selection_denominator_is_smaller_than_the_search(self):
        """TWO DIFFERENT DENOMINATORS, and conflating them overstates the
        multiple-comparison problem on the panel built to expose it.

        Every point was MEASURED -- 25 backtests really ran -- but the
        objective scored only some of them, and the maximum was chosen
        from those. Saying the best came from 25 draws when it came from
        9 is an overclaim in the flattering direction.
        """
        points = [
            _point(f"#{index}", {"x": str(index)}, score=None if index % 3 else 1.0)
            for index in range(25)
        ]
        surface = build_surface(_summary(points, ["x"]))
        assert surface.search_cost == 25
        assert surface.discarded_count == 16
        assert surface.selectable_count == 9
        assert surface.selectable_count < surface.search_cost

    def test_the_median_score_ignores_unscored_points(self):
        points = [
            _point("#0", {"x": "1"}, score=None),
            _point("#1", {"x": "2"}, score=1.0),
            _point("#2", {"x": "3"}, score=3.0),
        ]
        surface = build_surface(_summary(points, ["x"]))
        assert surface.median_score == pytest.approx(2.0)

    def test_an_unscored_structure_reports_no_selection_at_all(self):
        """A walk-forward fold is not a rejected candidate.

        `grid_from_walk_forward` and `grid_from_sensitivity` set
        `score=None` on EVERY point, because neither structure has an
        objective. Counting those as excluded made a five-fold run whose
        every fold was profitable announce "5 corridas completas; 0
        seleccionables" and "Descartados: 5" -- five statements that a
        selection rejected everything, about a structure that selects
        nothing.

        `None` rather than zero: not applicable is not none-survived.
        """
        folds = [
            _point(f"fold {index}", {"x": str(index)}, net=100.0, score=None)
            for index in range(5)
        ]
        for kind in ("walk_forward", "sensitivity"):
            surface = build_surface(_summary(folds, ["x"], kind=kind))
            assert surface.scoring is False
            assert surface.selectable_count is None
            assert surface.excluded_count is None
            assert surface.profitable_count == 5

    def test_an_optimization_that_excluded_everything_still_says_zero(self):
        """The case the kind gate must NOT swallow.

        A grid whose every point the objective rejected looks identical,
        point for point, to a walk-forward run: nothing but `None`
        scores. The first genuinely has zero selectable points and that
        is the most important thing the page can say; only the KIND
        tells the two apart.
        """
        points = [
            _point(f"#{index}", {"x": str(index)}, net=-10.0, score=None)
            for index in range(5)
        ]
        surface = build_surface(_summary(points, ["x"], kind="optimization"))
        assert surface.scoring is True
        assert surface.selectable_count == 0
        assert surface.excluded_count == 5

    def test_a_grid_with_no_scored_point_has_no_median_score(self):
        points = [_point(f"#{i}", {"x": str(i)}, score=None) for i in range(3)]
        assert build_surface(_summary(points, ["x"])).median_score is None


# --------------------------------------------------------------------------
# aggregates
# --------------------------------------------------------------------------


class TestAxisAggregates:
    def test_the_aggregate_is_a_mean_and_not_a_sum(self):
        """A sum is a count in disguise: an axis value present in more
        points accumulates more of everything for arithmetic reasons."""
        points = [
            _point("#0", {"x": "1"}, net=10.0),
            _point("#1", {"x": "1"}, net=10.0),
            _point("#2", {"x": "1"}, net=10.0),
            _point("#3", {"x": "2"}, net=20.0),
        ]
        surface = build_surface(_summary(points, ["x"]))
        by_value = {a.value: a for a in surface.axis_aggregates}
        assert by_value["1"].mean_net_profit == pytest.approx(10.0)
        assert by_value["2"].mean_net_profit == pytest.approx(20.0)
        # The SUM would rank value 1 (30) above value 2 (20).
        assert by_value["2"].mean_net_profit > by_value["1"].mean_net_profit

    def test_positive_counts_travel_with_the_mean(self):
        points = [
            _point("#0", {"x": "1"}, net=100.0),
            _point("#1", {"x": "1"}, net=-10.0),
            _point("#2", {"x": "1"}, net=-10.0),
        ]
        surface = build_surface(_summary(points, ["x"]))
        aggregate = surface.axis_aggregates[0]
        assert aggregate.point_count == 3
        assert aggregate.positive_count == 1
        assert aggregate.mean_net_profit == pytest.approx(26.666667, abs=1e-5)
        # The median resists the single outlier the mean does not.
        assert aggregate.median_net_profit == pytest.approx(-10.0)

    def test_aggregates_exist_even_when_there_is_no_drawable_layout(self):
        surface = build_surface(_summary(_four_axis_points(), ["a", "b", "c", "d"]))
        assert surface.layout == LAYOUT_NONE
        assert surface.axis_aggregates


# --------------------------------------------------------------------------
# nothing is silently dropped
# --------------------------------------------------------------------------


class TestNothingIsSilentlyDropped:
    def test_a_point_missing_a_layout_axis_is_counted_as_unplaced(self):
        """A picture missing a point while claiming to be the whole
        surface is exactly what the layout exists to prevent."""
        points = [
            _point("#0", {"x": "1", "y": "1"}),
            _point("#1", {"x": "2"}),
        ]
        surface = build_surface(_summary(points, ["x", "y"]))
        assert surface.unplaced_count == 1
        assert surface.measured_count == 2

    def test_a_duplicate_coordinate_is_counted_rather_than_overwriting(self):
        points = [
            _point("#0", {"x": "1", "y": "1"}, net=5.0),
            _point("#1", {"x": "1", "y": "1"}, net=-5.0),
        ]
        surface = build_surface(_summary(points, ["x", "y"]))
        assert surface.unplaced_count == 1
        placed = [cell for cell in surface.panels[0].cells if cell.measured]
        assert len(placed) == 1
        assert placed[0].net_profit == pytest.approx(5.0)

    def test_an_empty_structure_produces_a_surface_rather_than_raising(self):
        surface = build_surface(_summary([], ["x"]))
        assert surface.layout == LAYOUT_NONE
        assert surface.measured_count == 0
        assert surface.profitable_share_percent is None
