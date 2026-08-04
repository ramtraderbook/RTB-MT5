"""The optimization grid, arranged so a ridge can be told from a spike.

A grid page that lists its points answers "which point scored highest".
That is the one question a grid does NOT need help with -- the runner
already picked the maximum, and reading a ranked list only confirms it.
The question a list cannot answer is whether the winner sits on a RIDGE
its neighbours support or on a lucky cell surrounded by losses, and that
one is answerable at a glance the moment the points are laid out on
their own axes instead of in measurement order.

So this module reshapes a `GridSummary`'s flat point list into the
geometry the grid actually has:

- TWO AXES -> a `matrix`: one axis per dimension, one cell per point. A
  ridge reads as a consistent row or column; noise reads as isolated
  patches.
- ONE AXIS -> a `strip`, the same thing with a single row.
- THREE OR MORE -> `small_multiples`: one matrix per combination of the
  remaining axes. Chosen over parallel coordinates because it keeps the
  primitive the reader has already learned two panels earlier -- the
  neighbour relation stays SPATIAL, which is the whole reason the matrix
  works. Parallel coordinates re-encode a neighbour as a line's slope,
  which answers "are these points similar" rather than "is this point's
  neighbourhood good", and the second question is the one the page
  exists for.

## Discarded is not the same as bad, and the page must not paint them alike

A point whose `score` is `None` was EXCLUDED by the objective -- too few
trades to be evidence, a degenerate drawdown, a non-finite score. It was
measured and then set aside. A point with a low score was measured and
was bad. `SurfaceCell` therefore carries `discarded` as its own flag,
and the renderer spends a SECOND, independent mark on it -- a hatch and a
dashed outline over the fill -- rather than folding exclusion into the
colour scale. Two facts, two marks: the fill still reports the measured
result, because the objective setting a point aside does not unmeasure
it.

## Aggregates answer the ridge question numerically

For each value of each axis, `AxisAggregate` reports how many points
sharing it finished positive and their MEAN net across the other axes.
The mean rather than the sum, because a sum is a count in disguise: an
axis value present in more points accumulates more of everything and
looks better for a reason that has nothing to do with the parameter.

## Everything here is pure

No clock, no filesystem, no I/O -- the same contract as
`rtb.reporting.analysis`. The renderer draws what this returns; it
derives nothing of its own, so what a golden file pins is what the page
shows.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from rtb.reporting.models import GridPoint, GridSummary

__all__ = [
    "LAYOUT_MATRIX",
    "LAYOUT_NONE",
    "LAYOUT_SMALL_MULTIPLES",
    "LAYOUT_STRIP",
    "MAXIMUM_PANELS",
    "SCORING_KINDS",
    "AxisAggregate",
    "GridSurface",
    "SurfaceCell",
    "SurfacePanel",
    "build_surface",
]

LAYOUT_MATRIX = "matrix"
LAYOUT_STRIP = "strip"
LAYOUT_SMALL_MULTIPLES = "small_multiples"
LAYOUT_NONE = "none"

SCORING_KINDS: frozenset[str] = frozenset({"optimization"})
"""The structure kinds whose points carry an OBJECTIVE SCORE.

A `None` score means two completely different things depending on the
structure, and nothing in a `GridPoint` distinguishes them:

- in an OPTIMIZATION grid it means the objective measured this point and
  EXCLUDED it -- too few trades, a degenerate drawdown, a non-finite
  score. That is a fact worth reporting, and the surface reports it.
- in a WALK-FORWARD or SENSITIVITY structure it means there is no
  objective at all. `grid_from_walk_forward()` and
  `grid_from_sensitivity()` set `score=None` on every point because a
  fold is not a candidate and a sweep does not select.

Counting the second case as "discarded" produced a headline reading
"5 corridas completas; 0 seleccionables" and "Descartados: 5" over a
walk-forward whose every fold was profitable -- five statements that a
selection excluded everything, about a structure that selects nothing.
So the KIND decides whether the selection reading applies, and where it
does not the counts are `None` rather than zero: not applicable is not
the same as none survived.
"""

MAXIMUM_PANELS = 12
"""How many small multiples are worth drawing.

Past this the panels are too small to read and the page becomes a wall
that says less than the ranked table below it. When the cap is exceeded
the layout is `none` and the reason is REPORTED -- never a silently
truncated set of panels, which would read as the whole surface while
showing part of it.
"""


@dataclass(frozen=True, slots=True)
class SurfaceCell:
    """One position in a laid-out grid.

    `measured` distinguishes a cell the grid contains a point for from a
    hole -- a cross-product grid has none, but this module also lays out
    the partial point list an `AllPointsUnprofitableError` carries, and a
    hole drawn as a zero would read as a measured breakeven.
    """

    row_value: str | None
    column_value: str | None
    point_label: str | None
    score: float | None
    net_profit: float | None
    trade_count: int | None
    selected: bool
    measured: bool
    discarded: bool


@dataclass(frozen=True, slots=True)
class SurfacePanel:
    """One matrix. `coordinates` are the axes this panel holds FIXED --
    empty for a single-matrix layout, one entry per remaining axis for a
    small-multiples one."""

    coordinates: tuple[tuple[str, str], ...]
    cells: tuple[SurfaceCell, ...]


@dataclass(frozen=True, slots=True)
class AxisAggregate:
    """One value of one axis, summarised across every other axis.

    `mean_net_profit` is the reading that reveals a consistent ridge; a
    SUM would rank a value that appears in more points higher for
    arithmetic reasons alone. `median_net_profit` sits beside it because
    a single catastrophic point drags a mean and leaves a median alone,
    and the gap between the two is itself information about the axis.
    """

    axis: str
    value: str
    point_count: int
    positive_count: int
    mean_net_profit: float | None
    median_net_profit: float | None
    mean_score: float | None


@dataclass(frozen=True, slots=True)
class GridSurface:
    """A whole grid, laid out, plus the summary statistics a maximum
    hides.

    `median_score` and `median_net_profit` are here because the headline
    of every optimization is its BEST point, and a best point is a
    maximum over a sample -- the more points searched, the higher it goes
    for free. The median says what the parameter family is worth on
    average; `search_cost` says how many draws the maximum was taken
    over. Together they are the overfitting reading, and neither is
    derivable from the winner.
    """

    scoring: bool
    """Whether this structure's points are SCORED by an objective.

    Derived from the kind, not from the data, and that is load-bearing:
    an optimization grid in which every point was excluded looks
    identical, point for point, to a walk-forward run -- both carry
    nothing but `None` scores. The first genuinely has zero selectable
    points and must say so; the second has no such concept. Only the
    kind can tell them apart.
    """

    layout: str
    row_axis: str | None
    column_axis: str | None
    panel_axes: tuple[str, ...]
    row_values: tuple[str, ...]
    column_values: tuple[str, ...]
    panels: tuple[SurfacePanel, ...]
    axis_aggregates: tuple[AxisAggregate, ...]
    measured_count: int
    profitable_count: int
    discarded_count: int
    unplaced_count: int
    """Points the layout could not position.

    Reported rather than dropped. A point missing one of the axes chosen
    for the layout, or colliding with a coordinate already taken, is not
    drawn -- and a picture missing a point while claiming to be the whole
    surface is exactly the failure the layout exists to prevent.
    """

    required_panel_count: int
    """How many small multiples the chosen axes WOULD need.

    Carried because the too-many-panels message quotes it, and an earlier
    revision let the page substitute `panels.length` instead -- which is
    zero on exactly that branch, so the sentence read "would need 0
    panels and the readable maximum is 12". A fabricated number on the
    line explaining why a picture is missing.

    `1` for a single-matrix layout and `0` when no layout was attempted
    at all.
    """

    median_score: float | None
    median_net_profit: float | None
    unavailable_reason: str | None
    """Why there is no layout, as a KEY rather than prose.

    `"no_axes"` (a walk-forward run: a fold's coordinate is its window,
    not a parameter) or `"too_many_panels"`. Every user-visible sentence
    in this package lives in `rtb.reporting.copy_es`; the same rule
    `IntegrityReport` states for its own kinds.
    """

    @property
    def search_cost(self) -> int:
        """How many points were MEASURED -- the size of the search.

        A synonym for `measured_count`, and it exists under its own name
        because the two are read for opposite purposes: one is progress,
        the other is the size of the multiple-comparison problem. Best of
        3 and best of 25 are different claims about the same best.

        NOT the number the maximum was SELECTED from, and an earlier
        docstring said it was. The objective excludes points, so on the
        reference grid 25 were measured and only 9 were selectable --
        stating the larger number as the selection denominator overstates
        the very quantity this panel exists to expose, on the panel built
        to expose it. `selectable_count` is that number.
        """
        return self.measured_count

    @property
    def selectable_count(self) -> int | None:
        """How many points the objective actually scored.

        The denominator the maximum was chosen from. Reported beside
        `search_cost` rather than instead of it: the two answer different
        questions -- how much was spent searching, and how much of that
        search produced a candidate.

        `None` for a structure that HAS no objective. A walk-forward run
        would otherwise report every one of its folds as unselectable,
        which is a statement about a selection that never happened.
        """
        if not self.scoring:
            return None
        return self.measured_count - self.discarded_count

    @property
    def excluded_count(self) -> int | None:
        """Points the objective measured and set aside.

        `discarded_count` is the raw tally of absent scores and is what
        the LAYOUT keys its hatching on -- a cell with no score cannot be
        coloured on a score scale whatever the reason. This is the same
        number as a CLAIM about the objective, so it is `None` where
        there is no objective to have excluded anything.
        """
        return self.discarded_count if self.scoring else None

    @property
    def profitable_share_percent(self) -> float | None:
        if not self.measured_count:
            return None
        return 100.0 * self.profitable_count / self.measured_count


def build_surface(summary: GridSummary) -> GridSurface:
    """Lay `summary`'s points out on their own axes.

    PURE. Never raises for a shape it cannot draw: an undrawable grid
    yields `layout="none"` with a stated reason, because the aggregates
    and the medians are still worth reporting for a structure whose
    geometry is not a grid at all.
    """
    points = summary.points
    axes = _usable_axes(summary)
    scoring = summary.kind in SCORING_KINDS

    aggregates = _aggregates(points, axes)
    statistics_fields = _population(points)

    if not axes:
        return _flat(
            summary, aggregates, statistics_fields, reason="no_axes", scoring=scoring
        )

    row_axis, column_axis, panel_axes = _choose_axes(points, axes)
    panel_values = [(_values_of(points, axis), axis) for axis in panel_axes]
    panel_count = math.prod(len(values) for values, _ in panel_values) if panel_values else 1
    if panel_count > MAXIMUM_PANELS:
        # The count travels with the refusal: the message names how many
        # panels the chosen axes would need, and it is the one number
        # this branch has and the page does not.
        return _flat(
            summary,
            aggregates,
            statistics_fields,
            reason="too_many_panels",
            required_panel_count=panel_count,
            scoring=scoring,
        )

    row_values = _values_of(points, row_axis) if row_axis else ("",)
    column_values = _values_of(points, column_axis) if column_axis else ("",)

    placed: dict[tuple[tuple[str, str], ...], GridPoint] = {}
    unplaced = 0
    for point in points:
        key = _placement_key(point, panel_axes, row_axis, column_axis)
        if key is None or key in placed:
            unplaced += 1
            continue
        placed[key] = point

    panels: list[SurfacePanel] = []
    for combination in _combinations(panel_values):
        cells: list[SurfaceCell] = []
        for row_value in row_values:
            for column_value in column_values:
                key = _cell_key(combination, row_axis, row_value, column_axis, column_value)
                cells.append(_cell(placed.get(key), row_axis, row_value, column_axis, column_value))
        panels.append(SurfacePanel(coordinates=combination, cells=tuple(cells)))

    return GridSurface(
        scoring=scoring,
        layout=_layout_for(row_axis, panel_axes),
        row_axis=row_axis,
        column_axis=column_axis,
        panel_axes=tuple(panel_axes),
        row_values=row_values if row_axis else (),
        column_values=column_values if column_axis else (),
        panels=tuple(panels),
        axis_aggregates=aggregates,
        unplaced_count=unplaced,
        required_panel_count=panel_count,
        unavailable_reason=None,
        **statistics_fields,
    )


# --------------------------------------------------------------------------
# axis selection
# --------------------------------------------------------------------------


def _usable_axes(summary: GridSummary) -> tuple[str, ...]:
    """The declared axes that at least one point actually carries a
    coordinate for.

    An axis no point supplies would produce a dimension of one empty
    value and a matrix of holes, which says nothing and looks like a
    defect. Filtered here rather than guarded at each use.
    """
    present = {name for point in summary.points for name, _ in point.parameters}
    return tuple(axis for axis in summary.axis_names if axis in present)


def _choose_axes(
    points: Sequence[GridPoint], axes: Sequence[str]
) -> tuple[str | None, str | None, tuple[str, ...]]:
    """Which axes become the rows and columns, and which become panels.

    With one axis there is no row dimension: a strip is a single row of
    columns, so `row_axis` is `None` and the axis becomes the columns --
    the orientation a reader scans first.

    With three or more, the two axes carrying the MOST distinct values
    become the matrix, because those are the ones a heatmap can show
    structure on; an axis with two values contributes two panels and no
    picture. Ties break by DECLARED ORDER, so the choice is deterministic
    and a re-run of the same grid draws the same page.
    """
    if len(axes) == 1:
        return None, axes[0], ()
    if len(axes) == 2:
        return axes[0], axes[1], ()

    ranked = sorted(
        range(len(axes)),
        key=lambda position: (-len(_values_of(points, axes[position])), position),
    )
    chosen = sorted(ranked[:2])
    row_axis = axes[chosen[0]]
    column_axis = axes[chosen[1]]
    panel_axes = tuple(axis for axis in axes if axis not in (row_axis, column_axis))
    return row_axis, column_axis, panel_axes


def _layout_for(row_axis: str | None, panel_axes: Sequence[str]) -> str:
    if panel_axes:
        return LAYOUT_SMALL_MULTIPLES
    return LAYOUT_MATRIX if row_axis else LAYOUT_STRIP


def _values_of(points: Sequence[GridPoint], axis: str) -> tuple[str, ...]:
    """Every distinct value of `axis`, NUMERICALLY ordered where it can
    be.

    A parameter axis is almost always numeric, and its values arrive as
    strings, so a plain lexicographic sort puts `100` between `10` and
    `50` -- which silently shuffles a heatmap's rows and destroys the one
    property a surface plot depends on: that adjacent cells are adjacent
    parameter values. Falls back to lexicographic only when some value is
    not a number, so a mixed axis is still ordered deterministically.
    """
    seen: list[str] = []
    for point in points:
        for name, value in point.parameters:
            if name == axis and value not in seen:
                seen.append(value)
    numbers = [_as_number(value) for value in seen]
    if all(number is not None for number in numbers):
        return tuple(sorted(seen, key=lambda value: (_as_number(value), value)))  # type: ignore[arg-type,return-value]
    return tuple(sorted(seen))


def _as_number(value: str) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


# --------------------------------------------------------------------------
# placement
# --------------------------------------------------------------------------


def _coordinate(point: GridPoint, axis: str) -> str | None:
    for name, value in point.parameters:
        if name == axis:
            return value
    return None


def _placement_key(
    point: GridPoint,
    panel_axes: Sequence[str],
    row_axis: str | None,
    column_axis: str | None,
) -> tuple[tuple[str, str], ...] | None:
    parts: list[tuple[str, str]] = []
    for axis in (*panel_axes, *(axis for axis in (row_axis, column_axis) if axis)):
        value = _coordinate(point, axis)
        if value is None:
            return None
        parts.append((axis, value))
    return tuple(parts)


def _cell_key(
    combination: tuple[tuple[str, str], ...],
    row_axis: str | None,
    row_value: str,
    column_axis: str | None,
    column_value: str,
) -> tuple[tuple[str, str], ...]:
    parts = list(combination)
    if row_axis:
        parts.append((row_axis, row_value))
    if column_axis:
        parts.append((column_axis, column_value))
    return tuple(parts)


def _cell(
    point: GridPoint | None,
    row_axis: str | None,
    row_value: str,
    column_axis: str | None,
    column_value: str,
) -> SurfaceCell:
    if point is None:
        return SurfaceCell(
            row_value=row_value if row_axis else None,
            column_value=column_value if column_axis else None,
            point_label=None,
            score=None,
            net_profit=None,
            trade_count=None,
            selected=False,
            measured=False,
            discarded=False,
        )
    return SurfaceCell(
        row_value=row_value if row_axis else None,
        column_value=column_value if column_axis else None,
        point_label=point.label,
        score=point.score,
        net_profit=point.net_profit,
        trade_count=point.trade_count,
        selected=point.selected,
        measured=True,
        # MEASURED WITH NO SCORE IS THE DISCARDED CASE. The objective saw
        # this point and set it aside -- too few trades, a degenerate
        # drawdown, a non-finite score -- so it carries a net result and
        # no score, and the renderer must not colour it on the score
        # scale it has no place on.
        discarded=point.score is None,
    )


def _combinations(
    panel_values: Sequence[tuple[tuple[str, ...], str]],
) -> list[tuple[tuple[str, str], ...]]:
    """Every combination of the panel axes' values, in declared order.

    Written out rather than `itertools.product` because the axis NAME has
    to travel with each value: a panel's caption names the parameters it
    holds fixed, and pairing values back to names afterwards is how the
    two get transposed.
    """
    combinations: list[tuple[tuple[str, str], ...]] = [()]
    for values, axis in panel_values:
        combinations = [
            (*prefix, (axis, value)) for prefix in combinations for value in values
        ]
    return combinations


# --------------------------------------------------------------------------
# aggregates and population statistics
# --------------------------------------------------------------------------


def _aggregates(
    points: Sequence[GridPoint], axes: Sequence[str]
) -> tuple[AxisAggregate, ...]:
    aggregates: list[AxisAggregate] = []
    for axis in axes:
        for value in _values_of(points, axis):
            matching = [point for point in points if _coordinate(point, axis) == value]
            nets = [point.net_profit for point in matching if math.isfinite(point.net_profit)]
            scores = [
                point.score
                for point in matching
                if point.score is not None and math.isfinite(point.score)
            ]
            aggregates.append(
                AxisAggregate(
                    axis=axis,
                    value=value,
                    point_count=len(matching),
                    positive_count=sum(1 for net in nets if net > 0.0),
                    mean_net_profit=statistics.fmean(nets) if nets else None,
                    median_net_profit=statistics.median(nets) if nets else None,
                    mean_score=statistics.fmean(scores) if scores else None,
                )
            )
    return tuple(aggregates)


def _population(points: Sequence[GridPoint]) -> dict[str, object]:
    """The counts and medians every layout reports, drawable or not."""
    nets = [point.net_profit for point in points if math.isfinite(point.net_profit)]
    scores = [
        point.score
        for point in points
        if point.score is not None and math.isfinite(point.score)
    ]
    return {
        "measured_count": len(points),
        "profitable_count": sum(1 for net in nets if net > 0.0),
        # DISCARDED IS AN ABSENT SCORE, not a bad one. A point the
        # objective excluded carries `None`, and counting it among the
        # losers would turn "we did not evaluate this" into "this lost".
        "discarded_count": sum(1 for point in points if point.score is None),
        "median_score": statistics.median(scores) if scores else None,
        "median_net_profit": statistics.median(nets) if nets else None,
    }


def _flat(
    summary: GridSummary,
    aggregates: tuple[AxisAggregate, ...],
    statistics_fields: dict[str, object],
    *,
    reason: str,
    required_panel_count: int = 0,
    scoring: bool = False,
) -> GridSurface:
    """A surface with no drawable layout, carrying every number that does
    not depend on one."""
    return GridSurface(
        scoring=scoring,
        layout=LAYOUT_NONE,
        row_axis=None,
        column_axis=None,
        panel_axes=(),
        row_values=(),
        column_values=(),
        panels=(),
        axis_aggregates=aggregates,
        unplaced_count=0,
        required_panel_count=required_panel_count,
        unavailable_reason=reason,
        **statistics_fields,  # type: ignore[arg-type]
    )
