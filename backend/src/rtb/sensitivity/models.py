"""Frozen, JSON-serializable sensitivity result models (change
`campaign-sensitivity`, PR1, task 1.3/3.3).

Mirrors `rtb.walkforward.models`'s determinism discipline: fixed
`to_dict()` key order, compact `to_json()` (`separators=(",", ":")`, no
`sort_keys` -- the order is already fixed by `to_dict()`'s own code).

`build_sensitivity_result()` is the pure aggregation builder (design
decision 3, "Default criterion"): `baseline_net_profit` is the baseline
grid point's (index 0) `net_profit`; `robust_point_fraction` is the
fraction of NON-baseline ("neighbor") points that are "robust" -- a
neighbor is robust iff its `net_profit > 0` AND it retains at least
`(1 - max_neighbor_profit_degradation)` of the baseline's net profit;
`neighbor_degradation_threshold` records the `max_neighbor_profit_
degradation` value actually used, so persisted evidence always matches
the threshold that was enforced (deviation documented in design:
consumed at AGGREGATION time, not left dormant); `worst_point_net_profit`
is the minimum `net_profit` across every point, baseline included.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

from rtb.sensitivity.errors import GridSpecError
from rtb.serialization import sanitize_non_finite

__all__ = [
    "GridPoint",
    "GridPointResult",
    "SensitivityResult",
    "build_sensitivity_result",
    "canonical_point_inputs_json",
    "sensitivity_stage",
]


def sensitivity_stage(point_index: int) -> str:
    """Canonical candidate-backtest stage for one sensitivity point."""
    return f"sensitivity:{point_index}"


def canonical_point_inputs_json(point: GridPoint) -> str:
    """Canonical JSON persisted and hashed for a point's exact inputs."""
    return json.dumps(dict(point.params), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class GridPoint:
    """One generated OAT grid point -- pure output of
    `rtb.sensitivity.grid.generate_perturbation_grid()`. `param_name`/
    `offset` are `None`/`0` for the baseline point (always index 0);
    `params` is the full perturbed parameter set to dispatch as the
    point's backtest `inputs=`."""

    index: int
    param_name: str | None
    offset: int
    params: Mapping[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "param_name": self.param_name,
            "offset": self.offset,
            "params": dict(self.params),
        }


@dataclass(frozen=True, slots=True)
class GridPointResult:
    """One grid point's backtest outcome -- derived from
    `rtb.tester.report.BacktestMetrics` plus the point's own identity
    (`index`/`param_name`/`offset`, carried over from the `GridPoint` it
    was dispatched for). `backtest_id` is optional only for pure analysis
    and legacy serialized results; every result submitted to the campaign
    gate must carry the durable backtest that produced its metrics."""

    index: int
    param_name: str | None
    offset: int
    net_profit: float
    profit_factor: float
    expected_payoff: float
    total_trades: int
    max_drawdown: float
    max_drawdown_percent: float
    backtest_id: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "param_name": self.param_name,
            "offset": self.offset,
            "net_profit": self.net_profit,
            "profit_factor": self.profit_factor,
            "expected_payoff": self.expected_payoff,
            "total_trades": self.total_trades,
            "max_drawdown": self.max_drawdown,
            "max_drawdown_percent": self.max_drawdown_percent,
            "backtest_id": self.backtest_id,
        }


@dataclass(frozen=True, slots=True)
class SensitivityResult:
    """The full aggregated sensitivity evaluation for one candidate --
    every grid point, every point's backtest outcome, the candidate's own
    `base_params` this grid was bound to, and the aggregate stability
    statistics the gate's criterion reads."""

    n_points: int
    base_params: Mapping[str, object]
    grid_points: tuple[GridPoint, ...]
    point_results: tuple[GridPointResult, ...]
    baseline_net_profit: float
    robust_point_fraction: float
    neighbor_degradation_threshold: float
    worst_point_net_profit: float

    def to_dict(self) -> dict[str, object]:
        return {
            "n_points": self.n_points,
            "base_params": dict(self.base_params),
            "grid_points": [point.to_dict() for point in self.grid_points],
            "point_results": [result.to_dict() for result in self.point_results],
            "baseline_net_profit": self.baseline_net_profit,
            "robust_point_fraction": self.robust_point_fraction,
            "neighbor_degradation_threshold": self.neighbor_degradation_threshold,
            "worst_point_net_profit": self.worst_point_net_profit,
        }

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization (byte-identical
        replay across two equal constructions).

        Sanitizes non-finite (NaN/inf) floats -- anywhere in the payload
        (`point_results`' `net_profit`/`profit_factor`/`expected_
        payoff`/`max_drawdown`/`max_drawdown_percent`, and the top-level
        `baseline_net_profit`/`worst_point_net_profit` aggregates
        directly derived from them) -- to JSON `null` BEFORE serializing
        with `allow_nan=False` (Judgment Day Phase-9 audit round 2, item
        CF2, mirroring `rtb.optimization.models.OptimizationResult.
        to_json()`'s identical treatment): these are ordinary
        `BacktestReport.metrics`-derived floats, never guaranteed finite
        by any upstream guard, so a corrupted/degenerate metric would
        otherwise persist a bare `NaN`/`Infinity` token (invalid strict
        JSON). Sanitizing FIRST makes `allow_nan=False` UNREACHABLE in
        normal operation -- a fail-loud tripwire, never a live raise
        path that could break a caller's own error-handling contract."""
        return json.dumps(
            sanitize_non_finite(self.to_dict()), allow_nan=False, separators=(",", ":")
        )


def build_sensitivity_result(
    base_params: Mapping[str, object],
    grid_points: tuple[GridPoint, ...],
    point_results: tuple[GridPointResult, ...],
    *,
    max_neighbor_profit_degradation: float,
) -> SensitivityResult:
    """Pure aggregation over `point_results` (see module docstring for
    the exact formulas) -- no DB access, no clock/random reads. Callers
    (the runner) are responsible for ensuring `point_results` is
    non-empty, fully populated, and index-0 is the baseline point, before
    calling this.

    Raises `GridSpecError` -- a typed, fail-closed error, NEVER a bare
    `ZeroDivisionError` -- if `point_results` is empty, if `grid_points`
    and `point_results` do not have the same length, or if they disagree
    at any POSITION on `index`/`param_name`/`offset`.

    THE POSITIONAL CHECK IS THE ONE THIS DOCSTRING USED TO PROMISE AND
    NOT PERFORM. It said the two tuples "MUST correspond point-for-point"
    while only their lengths were compared -- exactly the shape of claim
    this repository keeps getting wrong. Its walk-forward sibling has
    checked index and both dates at every position since FIX 5a; this now
    mirrors it properly rather than in name.

    WHAT EACH FAILURE ACTUALLY COSTS, measured by rendering it rather
    than reasoned about -- an earlier version of this docstring claimed
    all three produce "the wrong x-axis labels", and only one of them
    does:

    - a pure REORDERING renders CORRECTLY. `rtb.reporting.robustness`
      joins by `{point.index: point}` and looks up by the result's own
      index, so order does not enter. It is still refused, because two
      lists that disagree about which point is which are evidence the
      row was not written by this pipeline, and nothing downstream
      should have to guess which list to trust.
    - a disagreeing `param_name` produces a PHANTOM CURVE: the page
      groups by the result's name, finds no such key in the point's
      `params`, and draws a curve titled `threshold` whose every value
      is a dash.
    - a REPEATED INDEX is the one that prints a wrong number, and the
      positional loop cannot see it -- which is why the uniqueness check
      above it exists.

    Every SCORED number survives all three: they are computed from
    `point_results` alone, so the verdict, the robust fraction and every
    threshold comparison stay correct. That is exactly what makes this
    worth refusing -- a page wrong only about WHAT it measured, with
    every number on it right, is harder to catch than one that is
    obviously broken.

    The live runner cannot produce such a pair (it appends one
    `GridPointResult` per grid point, copying those three fields
    straight across), so this refuses nothing the pipeline writes. It
    guards the OTHER constructors: a hand-edited row, and
    `rtb.reporting.recall`, which rebuilds both tuples from two separate
    JSON columns."""
    if not point_results:
        raise GridSpecError(
            "build_sensitivity_result() requires at least one GridPointResult; "
            "got zero -- refusing to aggregate an empty grid"
        )
    if len(grid_points) != len(point_results):
        raise GridSpecError(
            f"build_sensitivity_result() requires grid_points and point_results "
            f"to correspond one-to-one; got {len(grid_points)} grid point(s) and "
            f"{len(point_results)} point result(s) -- refusing to aggregate a "
            "structurally inconsistent grid"
        )
    # UNIQUE INDICES FIRST, and this is the check that closes the
    # wrong-VALUE class -- measured, after a review round showed the
    # positional check below does not. `rtb.reporting.robustness` joins
    # the two lists with `{point.index: point}` and looks up by the
    # result's index, so a repeated index is LAST-WINS: a grid carrying
    # index 1 twice (offset -1 with period=8, offset +1 with period=12)
    # passes every positional comparison and then renders BOTH curve
    # points labelled 12. That is a parameter value the run never used,
    # printed on the axis a reader judges the shape by.
    #
    # `generate_perturbation_grid` increments a counter, so no grid it
    # builds can trip this.
    seen: set[int] = set()
    for point in grid_points:
        if point.index in seen:
            raise GridSpecError(
                f"build_sensitivity_result() requires grid point indices to be "
                f"unique; index {point.index} appears more than once -- refusing to "
                "aggregate a grid whose points cannot be told apart, because every "
                "consumer that joins the two lists by index would silently keep "
                "only the last one"
            )
        seen.add(point.index)
    for point, result in zip(grid_points, point_results, strict=True):
        if (
            point.index != result.index
            or point.param_name != result.param_name
            or point.offset != result.offset
        ):
            raise GridSpecError(
                f"build_sensitivity_result() requires grid_points[i] and "
                f"point_results[i] to agree on index/param_name/offset at every "
                f"position; got grid point {point.index} "
                f"({point.param_name!r}, offset {point.offset}) paired with point "
                f"result {result.index} ({result.param_name!r}, offset "
                f"{result.offset}) -- refusing to aggregate a positionally "
                "inconsistent grid, which would draw every degradation curve "
                "against the wrong parameter values while leaving each number on "
                "the page correct"
            )

    baseline_net_profit = point_results[0].net_profit
    neighbors = point_results[1:]
    if neighbors:
        threshold = (1.0 - max_neighbor_profit_degradation) * baseline_net_profit
        robust_count = sum(
            1 for result in neighbors if result.net_profit > 0 and result.net_profit >= threshold
        )
        robust_point_fraction = robust_count / len(neighbors)
    else:
        # Fail-closed sentinel (never load-bearing on its own -- a
        # SensitivityConfig always declares at least one perturbation
        # with n_steps >= 1, so a real grid always has neighbors; this
        # is defense-in-depth for a caller constructing point_results
        # directly, mirroring the fail-closed spirit of
        # WalkForwardResult's own 0.0 dominance sentinel).
        robust_point_fraction = 0.0

    worst_point_net_profit = min(result.net_profit for result in point_results)

    return SensitivityResult(
        n_points=len(point_results),
        base_params=base_params,
        grid_points=grid_points,
        point_results=point_results,
        baseline_net_profit=baseline_net_profit,
        robust_point_fraction=robust_point_fraction,
        neighbor_degradation_threshold=max_neighbor_profit_degradation,
        worst_point_net_profit=worst_point_net_profit,
    )
