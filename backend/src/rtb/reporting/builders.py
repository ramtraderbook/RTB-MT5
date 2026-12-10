"""Adapters from each engine's own result type into one `GridSummary`.

An optimization grid, a set of walk-forward folds and a sensitivity
sweep are three different value types produced by three different
packages, but they pose the operator ONE question: which points were
measured, what did each score, and how stable is the answer across them.
So they render through one page, and these three functions are the only
place that knows how each engine spells its result.

## Why the adapters live here and not in the engines

Direction of dependency. `rtb.reporting` may import `rtb.optimization`,
`rtb.walkforward` and `rtb.sensitivity`; none of those three may import
`rtb.reporting`. Putting a `to_grid_summary()` method on each result
type would invert that and drag the whole presentation layer -- assets,
copy, HTML -- into three engine packages whose jobs are measurement and
have nothing to do with how a page looks.

## What is deliberately absent

None of the three engine results retains a parsed `BacktestReport` per
point; each keeps the scored metrics and discards the deals. So a grid
page carries per-point METRICS and no per-point trade list, curve or
integrity pass, and this module does not invent one. Retaining every
point's full report would mean holding an arbitrarily large grid's deal
tables in memory -- the exact cost the one-aggregate-page design exists
to avoid.

`profit_factor` is `None` for every optimization point, and that is the
data rather than an omission: `rtb.optimization.models.
OptimizationPointResult` carries `net_profit`, `max_drawdown` and
`total_trades` and no profit factor. Walk-forward folds and sensitivity
points do carry one, so theirs is populated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from rtb.analytics.performance import return_to_max_drawdown
from rtb.optimization.models import OptimizationResult
from rtb.reporting.models import GridPoint, GridSummary, RunIdentity
from rtb.sensitivity.models import SensitivityResult
from rtb.walkforward.models import WalkForwardResult

__all__ = [
    "grid_from_optimization",
    "grid_from_staged_evidence",
    "grid_from_sensitivity",
    "grid_from_unselectable_points",
    "grid_from_walk_forward",
]


def _ratio(net_profit: float, max_drawdown: float) -> float | None:
    """`return_to_max_drawdown()`, degrading to `None` instead of
    raising.

    That function refuses a negative or non-finite drawdown, which is the
    right behaviour for the operator metric table where a miscomputed
    ratio would be read as real. Here the value is one cell of one row in
    a table of many, so a bad input costs that cell rather than the whole
    report -- and `None` renders as an explicit em dash, not as a zero.
    """
    try:
        return return_to_max_drawdown(net_profit=net_profit, max_drawdown=max_drawdown)
    except Exception:
        return None


def _coordinates(params: Mapping[str, object], axes: Sequence[str]) -> tuple[tuple[str, str], ...]:
    return tuple((axis, str(params[axis])) for axis in axes if axis in params)


_DETAIL_FIELDS: tuple[str, ...] = (
    "profit_factor",
    "expected_payoff",
    "win_rate_percent",
    "max_stagnation_days",
    # Carried so the INDEX row for an optimization can show the selected
    # point's drawdown percentage. The point result itself has only the
    # absolute figure, and turning that into a percentage needs the
    # account level, which lives in the parsed report the observer kept
    # and nowhere in the grid.
    "max_drawdown_percent",
    "gross_profit",
    "gross_loss",
)


def _detail(summaries: Mapping[int, object] | None, index: int) -> dict[str, object]:
    """The per-point detail columns for one point, or all-absent.

    Read by NAME off whatever the caller kept, so this does not import
    `rtb.analytics.performance` merely to type an argument it only ever
    reads attributes from. A summary missing a field contributes `None`
    for it rather than raising: the columns are independent, and one
    absent field must not blank the other five.
    """
    if not summaries:
        return {}
    summary = summaries.get(index)
    if summary is None:
        return {}
    return {field: getattr(summary, field, None) for field in _DETAIL_FIELDS}


def grid_from_optimization(
    result: OptimizationResult,
    identity: RunIdentity,
    *,
    unselectable_reason: str | None = None,
    point_summaries: Mapping[int, object] | None = None,
) -> GridSummary:
    """One optimization grid as a single aggregate report.

    Axis names come from `base_params` rather than from any one point, so
    the column set is the grid's declared parameter family and stays
    stable even if a point happens to omit a key.

    `point_summaries` maps a point's `index` to the
    `rtb.analytics.performance.PerformanceSummary` a caller kept while
    the grid ran (see `rtb.optimization.runner.OnPointReportFn`). Absent,
    every per-point detail column renders as an explicit dash -- the
    honest rendering of "not kept", which is not the same as "measured
    and zero".
    """
    axes = tuple(result.base_params.keys())
    selected_label = None
    points: list[GridPoint] = []
    for position, point_result in enumerate(result.point_results):
        grid_point = result.grid_points[position]
        is_selected = point_result.index == result.best_index
        label = f"#{point_result.index}"
        if is_selected:
            selected_label = label
        # Built as ONE dict rather than as explicit kwargs plus a `**`
        # splat, and that is a fix rather than a style choice. The splat
        # form raised `TypeError: got multiple values for keyword
        # argument 'profit_factor'` on every point that HAD a summary --
        # `profit_factor` is both a field this builder sets from the
        # point result and a field the kept summary supplies. The
        # exception then vanished into `_emit_optimization_grid`'s
        # `except Exception`, so the aggregate page was silently never
        # written on exactly the runs the detail exists for.
        #
        # A merged dict makes the collision impossible to reintroduce by
        # adding a field to `_DETAIL_FIELDS`: the summary's value wins
        # where both sides have one, which is the right precedence
        # because the summary MEASURED it and the grid's own result does
        # not carry it at all.
        fields: dict[str, object] = {
            "label": label,
            "parameters": _coordinates(grid_point.params, axes),
            "net_profit": point_result.net_profit,
            "profit_factor": None,
            "trade_count": point_result.total_trades,
            "max_drawdown": point_result.max_drawdown,
            "return_to_max_drawdown": _ratio(
                point_result.net_profit, point_result.max_drawdown
            ),
            "score": result.scores[position] if position < len(result.scores) else None,
            "selected": is_selected,
        }
        fields.update(_detail(point_summaries, point_result.index))
        points.append(GridPoint(**fields))  # type: ignore[arg-type]
    return GridSummary(
        identity=identity,
        kind="optimization",
        points=tuple(points),
        axis_names=axes,
        selected_label=selected_label,
        unselectable_reason=unselectable_reason,
    )


def grid_from_staged_evidence(
    *,
    base_params: Mapping[str, object],
    evidence: Sequence[Mapping[str, object]],
    winner_ordinal: int,
    identity: RunIdentity,
    profile_evidence_json: str | None = None,
) -> GridSummary:
    """Build an optimization report from already-authenticated staged evidence.

    The staged result is a digest-only gate input. Its authenticated plan,
    dispatches, and outcomes retain the measured point fields this report
    needs; callers must authenticate that chain before passing it here.
    """
    axes = tuple(base_params.keys())
    points: list[GridPoint] = []
    selected_label = None
    for item in evidence:
        ordinal = int(item["ordinal"])
        selected = ordinal == winner_ordinal
        label = f"#{ordinal}"
        if selected:
            selected_label = label
        parameters = item["parameters"]
        if not isinstance(parameters, Mapping):
            raise ValueError("staged point parameters are malformed")
        net_profit = float(item["net_profit"])
        max_drawdown = float(item["max_drawdown"])
        points.append(
            GridPoint(
                label=label,
                parameters=_coordinates(parameters, axes),
                net_profit=net_profit,
                profit_factor=None,
                trade_count=int(item["total_trades"]),
                max_drawdown=max_drawdown,
                return_to_max_drawdown=_ratio(net_profit, max_drawdown),
                score=float(item["objective"]) if item["selectable"] is True else None,
                selected=selected,
            )
        )
    if selected_label is None:
        raise ValueError("staged evidence does not contain the selected winner")
    return GridSummary(
        identity=identity,
        kind="optimization",
        points=tuple(points),
        axis_names=axes,
        selected_label=selected_label,
        unselectable_reason=None,
        profile_evidence_json=profile_evidence_json,
    )


def grid_from_unselectable_points(
    point_results: Sequence[object],
    grid: Sequence[object],
    base_params: Mapping[str, object],
    identity: RunIdentity,
    *,
    min_trades_per_point: int | None = None,
) -> GridSummary:
    """The aggregate report for a grid in which NO point was selectable.

    Built from `AllPointsUnprofitableError.point_results` rather than
    from an `OptimizationResult`, because on this path no result was ever
    constructed -- the builder raised instead. That is precisely why this
    function exists: without it the only outcome the aggregate page
    devotes a whole branch to explaining, a grid whose every measured
    point lost money, produced no page at all.

    `unselectable_reason` is a KEY, not prose, for the same reason
    `rtb.reporting.integrity` emits kinds: the sentence belongs in
    `rtb.reporting.copy_es`. The rendering layer resolves it and falls
    back to showing the key itself if the copy dictionary has drifted,
    which is visible rather than silent.

    `min_trades_per_point` is accepted for the caller's own logging and
    is deliberately NOT carried onto the summary: an earlier revision
    stored it in an `unselectable_detail` field that no renderer read and
    no caller populated. A field nothing consumes reads as data and is
    not.
    """
    axes = tuple(base_params.keys())
    points: list[GridPoint] = []
    for position, point_result in enumerate(point_results):
        params: Mapping[str, object] = {}
        if position < len(grid):
            params = getattr(grid[position], "params", {}) or {}
        points.append(
            GridPoint(
                label=f"#{getattr(point_result, 'index', position)}",
                parameters=_coordinates(params, axes),
                net_profit=point_result.net_profit,  # type: ignore[attr-defined]
                profit_factor=None,
                trade_count=point_result.total_trades,  # type: ignore[attr-defined]
                max_drawdown=point_result.max_drawdown,  # type: ignore[attr-defined]
                return_to_max_drawdown=_ratio(
                    point_result.net_profit,  # type: ignore[attr-defined]
                    point_result.max_drawdown,  # type: ignore[attr-defined]
                ),
                score=None,
                selected=False,
            )
        )
    return GridSummary(
        identity=identity,
        kind="optimization",
        points=tuple(points),
        axis_names=axes,
        selected_label=None,
        unselectable_reason="all_points_unprofitable",
    )


def grid_from_walk_forward(result: WalkForwardResult, identity: RunIdentity) -> GridSummary:
    """One walk-forward run as a single aggregate report.

    A fold's coordinate is its WINDOW, not a parameter, so `axis_names`
    is empty and each point carries `window_from`/`window_to`. Nothing is
    marked selected: walk-forward does not choose a fold, it measures
    stability across all of them, and highlighting one would suggest a
    selection the engine never made.
    """
    points = tuple(
        GridPoint(
            label=f"fold {fold.index}",
            parameters=(),
            net_profit=fold.net_profit,
            profit_factor=fold.profit_factor,
            expected_payoff=fold.expected_payoff,
            trade_count=fold.total_trades,
            max_drawdown=fold.max_drawdown,
            return_to_max_drawdown=_ratio(fold.net_profit, fold.max_drawdown),
            score=None,
            selected=False,
            window_from=fold.from_date,
            window_to=fold.to_date,
        )
        for fold in result.fold_results
    )
    return GridSummary(
        identity=identity,
        kind="walk_forward",
        points=points,
        axis_names=(),
        selected_label=None,
        unselectable_reason=None,
    )


def grid_from_sensitivity(result: SensitivityResult, identity: RunIdentity) -> GridSummary:
    """One sensitivity sweep as a single aggregate report.

    A sweep is one-at-a-time, so each point varies a single named
    parameter. `axis_names` is therefore the set of parameters actually
    swept, in first-seen order -- not `base_params`' full key set, which
    would draw an empty column for every parameter the sweep held fixed.

    The BASELINE point (`param_name is None`) is marked selected. It is
    not a winner -- nothing is selected by a sweep -- it is the reference
    every other point is a deviation from, and it is the row an operator
    needs to find first.
    """
    axes: list[str] = []
    for point in result.grid_points:
        if point.param_name and point.param_name not in axes:
            axes.append(point.param_name)

    points: list[GridPoint] = []
    selected_label = None
    for position, point_result in enumerate(result.point_results):
        grid_point = result.grid_points[position]
        is_baseline = point_result.param_name is None
        label = (
            "base"
            if is_baseline
            else f"{point_result.param_name} {point_result.offset:+d}"
        )
        if is_baseline:
            selected_label = label
        points.append(
            GridPoint(
                label=label,
                parameters=_coordinates(grid_point.params, tuple(axes)),
                net_profit=point_result.net_profit,
                profit_factor=point_result.profit_factor,
                expected_payoff=point_result.expected_payoff,
                trade_count=point_result.total_trades,
                max_drawdown=point_result.max_drawdown,
                return_to_max_drawdown=_ratio(
                    point_result.net_profit, point_result.max_drawdown
                ),
                score=None,
                selected=is_baseline,
            )
        )
    return GridSummary(
        identity=identity,
        kind="sensitivity",
        points=tuple(points),
        axis_names=tuple(axes),
        selected_label=selected_label,
        unselectable_reason=None,
    )
