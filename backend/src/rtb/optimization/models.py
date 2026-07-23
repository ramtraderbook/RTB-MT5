"""Frozen, JSON-serializable optimization result models (change
`phase-9b-candidate-optimization`, PR1).

Mirrors `rtb.sensitivity.models`'s determinism discipline: fixed
`to_dict()` key order, compact `to_json()` (`separators=(",", ":")`, no
`sort_keys` -- the order is already fixed by `to_dict()`'s own code).

`build_optimization_result()` is the pure aggregation builder (design
decision "Objective"): scores every point with the injected `objective`,
selects the best SELECTABLE point (highest score; ties broken by the
LOWEST grid index -- deterministic, no dependence on dict/set
iteration order), and raises `NoSelectablePointError` if zero points are
selectable. Unlike `rtb.sensitivity.models.build_sensitivity_result()`
(which always aggregates every point into one stability statistic),
this builder's whole job is SELECTION, not aggregation of a shared
statistic -- there is no baseline point to distinguish (the cross-product
grid has no single "index 0 is baseline" point the way the OAT grid
does)."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from rtb.optimization.errors import NoSelectablePointError, OptimizationGridError

__all__ = [
    "OptimizationGridPoint",
    "OptimizationPointResult",
    "OptimizationResult",
    "build_optimization_result",
]


# TODO(Judgment Day Phase-9 audit round 2, item RC2/NICE-optional): this
# helper is byte-identical across 6 modules (this file, campaign/
# walk_forward_gate.py, campaign/sensitivity_gate.py, campaign/
# optimization_gate.py, sensitivity/models.py, robustness/models.py). Left
# as local per-module duplication, matching this codebase's existing
# convention of duplicating small helpers across layer boundaries (e.g.
# compile.py's own copy of guard.py's realpath confinement check) rather
# than introducing a new shared leaf module at this stage.
def _sanitize_non_finite(value: object) -> object:
    """Recursively replace any non-finite (NaN/inf) float, anywhere in a
    JSON-serializable value (nested dicts/lists), with `None` (Judgment
    Day Phase-9 consolidated audit ROUND 2 item R3 / ROUND 3 item P2 /
    round 2 item CF5, mirroring the identical helper in `rtb.campaign.
    optimization_gate`) -- used before `to_json()`'s own `json.dumps(...,
    allow_nan=False)` call below, so that flag is a fail-loud tripwire
    that can never actually fire in normal operation."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _sanitize_non_finite(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_non_finite(v) for v in value]
    return value


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE
    float (Judgment Day Phase-9 audit round 2, item P2 -- mirrors
    `rtb.optimization.grid._is_finite_number()`/`rtb.storage.campaigns
    ._is_finite_number()`'s own convention). Guards `math.isfinite()`
    against a value it cannot convert -- a caller-INJECTED custom
    `objective` returning a Python `int` too large for a float (outside
    the ~1.8e308 float64 range) raises an UNCAUGHT `OverflowError` from
    bare `math.isfinite()` instead of `build_optimization_result()`
    simply treating that point as not selectable."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


@dataclass(frozen=True, slots=True)
class OptimizationGridPoint:
    """One generated cross-product grid point -- pure output of
    `rtb.optimization.grid.generate_optimization_grid()`. `offsets` maps
    every declared axis name to its own per-axis offset (`-n_steps..
    +n_steps`, 0 included) for this point; `params` is the full varied
    parameter set to dispatch as the point's backtest `inputs=`."""

    index: int
    offsets: Mapping[str, int]
    params: Mapping[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "offsets": dict(self.offsets),
            "params": dict(self.params),
        }


@dataclass(frozen=True, slots=True)
class OptimizationPointResult:
    """One grid point's backtest outcome -- derived from
    `rtb.tester.report.BacktestMetrics` plus the point's own identity
    (`index`/`offsets`, carried over from the `OptimizationGridPoint` it
    was dispatched for). Only the three fields the objective needs
    (`net_profit`/`max_drawdown`/`total_trades`) are captured -- design
    decision "Per-point metrics from `BacktestReport.metrics`"."""

    index: int
    offsets: Mapping[str, int]
    net_profit: float
    max_drawdown: float
    total_trades: int

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "offsets": dict(self.offsets),
            "net_profit": self.net_profit,
            "max_drawdown": self.max_drawdown,
            "total_trades": self.total_trades,
        }


@dataclass(frozen=True, slots=True)
class OptimizationResult:
    """The full aggregated optimization evaluation for one candidate --
    every grid point, every point's backtest outcome, every point's
    objective score (`None` for a non-selectable point), the candidate's
    own `base_params` this grid was bound to, and the selected best
    point."""

    n_points: int
    base_params: Mapping[str, object]
    grid_points: tuple[OptimizationGridPoint, ...]
    point_results: tuple[OptimizationPointResult, ...]
    scores: tuple[float | None, ...]
    best_index: int
    best_params: Mapping[str, object]
    best_score: float
    objective_name: str

    def to_dict(self) -> dict[str, object]:
        return {
            "n_points": self.n_points,
            "base_params": dict(self.base_params),
            "grid_points": [point.to_dict() for point in self.grid_points],
            "point_results": [result.to_dict() for result in self.point_results],
            "scores": list(self.scores),
            "best_index": self.best_index,
            "best_params": dict(self.best_params),
            "best_score": self.best_score,
            "objective_name": self.objective_name,
        }

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization (byte-identical
        replay across two equal constructions).

        Sanitizes non-finite (NaN/inf) floats -- RECURSIVELY, anywhere
        in the payload: `point_results`' `net_profit`/`max_drawdown`,
        `scores` entries, `best_score`, and (item CF5) `grid_points`'/
        `base_params`'/`best_params`' own `params`/`offsets` dict values
        (caller-declared axis names, unknown ahead of time, so a
        field-by-field sanitizer cannot cover them the way it does the
        other fixed-shape fields) -- to JSON `null` BEFORE serializing
        with `allow_nan=False` (Judgment Day Phase-9 consolidated audit
        ROUND 2 item R3 / ROUND 3 item P2 / round 2 item CF5, sibling of
        item 8's `_scores_json` treatment in `rtb.campaign.
        optimization_gate`) -- these are ordinary, never-guaranteed-
        finite floats (backtest metrics, or grid values that could
        overflow for an extreme axis), so a corrupted/degenerate value
        would otherwise persist a bare `NaN`/`Infinity` token (invalid
        strict JSON, no RFC 8259 parser accepts it). Sanitizing FIRST
        makes `allow_nan=False` UNREACHABLE in normal operation -- a
        fail-loud tripwire, never a live raise path that could break a
        caller's own error-handling contract (mirrors the caller-side-
        guard lesson `rtb.analytics.baseline.BaselineComparison.
        to_json()`'s own docstring documents: that sibling method
        deliberately does NOT flip `allow_nan=False` on an UN-sanitized
        payload, precisely because doing so there converted a
        correctly-handled outcome into an uncaught crash; sanitizing
        here first avoids that exact trap)."""
        payload = _sanitize_non_finite(self.to_dict())
        return json.dumps(payload, allow_nan=False, separators=(",", ":"))


def build_optimization_result(
    base_params: Mapping[str, object],
    grid_points: tuple[OptimizationGridPoint, ...],
    point_results: tuple[OptimizationPointResult, ...],
    *,
    objective: Callable[[OptimizationPointResult], float | None],
    objective_name: str,
) -> OptimizationResult:
    """Pure aggregation/selection over `point_results` -- no DB access,
    no clock/random reads. Callers (the runner) are responsible for
    ensuring `point_results` is non-empty and fully populated before
    calling this.

    Raises `OptimizationGridError` -- a typed, fail-closed error -- if
    `point_results` is empty, if `grid_points` and `point_results` do not
    have the same length (mirrors `rtb.sensitivity.models.
    build_sensitivity_result()`'s length-correspondence hardening), or if
    any `point_results[i]` does not carry the SAME `index`/`offsets`
    identity as `grid_points[i]` (Judgment Day Phase-9 consolidated
    audit, item 3): selection below indexes `grid_points[best_index]`
    positionally while its SCORE comes from the caller-supplied
    `point_results` tuple -- a length match alone does not guarantee the
    two sequences are actually POSITION-aligned to the same points; a
    permuted or mislabeled `point_results` could otherwise silently
    select the wrong grid point's params for the right point's score.
    This guard certifies SELECTION consistency ONLY -- it cannot verify
    METRIC provenance (that `point_results[i]`'s `net_profit`/
    `max_drawdown`/`total_trades` genuinely came from backtesting
    `grid_points[i]`'s own `params`, which would require re-running the
    backtest itself, not merely comparing already-supplied data). The
    sole production caller of this function (`rtb.orchestrator.driver.
    _step_backtested()`, via `rtb.optimization.runner.run_optimization()`)
    is trusted to construct `point_results` in the SAME order it
    dispatched `grid_points`; `rtb.campaign.optimization_gate`'s own
    aggregate-recompute guard independently re-derives this same result
    from a caller-supplied `OptimizationResult` before ever trusting it.

    Raises `NoSelectablePointError` if every point's `objective(result)`
    is `None` -- zero selectable points, no best point can be chosen.

    Otherwise selects the highest-scoring SELECTABLE point; ties are
    broken by the LOWEST grid index (deterministic tie-break, design
    decision "Objective").

    A non-finite score (`NaN`/`inf`/`-inf`) from ANY `objective` --
    including a caller-INJECTED custom one, which does not share
    `rtb.optimization.objective.mar_objective()`'s own
    `math.isfinite()` guard -- is treated as NOT selectable (Judgment
    Day FIX-5), mirroring the default objective's own fail-closed
    discipline: without this guard, a `NaN` score could reach `max()`/
    `min()` below and, depending on tuple iteration order, either be
    silently "selected" as best or make the subsequent `score ==
    best_score` tie-break match ZERO points (`NaN != NaN`), raising an
    unhandled `ValueError` from `min()` on an empty sequence instead of
    failing closed. The raw (possibly non-finite) score is still
    preserved in `scores` for the persisted evidence record -- only
    SELECTION excludes it."""
    if not point_results:
        raise OptimizationGridError(
            "build_optimization_result() requires at least one OptimizationPointResult; "
            "got zero -- refusing to aggregate an empty grid"
        )
    if len(grid_points) != len(point_results):
        raise OptimizationGridError(
            f"build_optimization_result() requires grid_points and point_results to "
            f"correspond one-to-one; got {len(grid_points)} grid point(s) and "
            f"{len(point_results)} point result(s) -- refusing to aggregate a "
            "structurally inconsistent grid"
        )

    for position, (grid_point, point_result) in enumerate(
        zip(grid_points, point_results, strict=True)
    ):
        if (
            point_result.index != grid_point.index
            or dict(point_result.offsets) != dict(grid_point.offsets)
        ):
            raise OptimizationGridError(
                f"build_optimization_result(): point_results[{position}] "
                f"(index={point_result.index!r}, offsets={dict(point_result.offsets)!r}) does "
                f"not match grid_points[{position}] (index={grid_point.index!r}, "
                f"offsets={dict(grid_point.offsets)!r}) -- refusing to aggregate a "
                "permuted or mislabeled point_results sequence (this would otherwise "
                "select a DIFFERENT grid point's params for this position's score)"
            )

    scores: tuple[float | None, ...] = tuple(objective(result) for result in point_results)
    selectable = [
        (index, score)
        for index, score in enumerate(scores)
        if score is not None and _is_finite_number(score)
    ]
    if not selectable:
        raise NoSelectablePointError(
            "build_optimization_result(): zero selectable grid points -- every point "
            "was excluded by the objective (degenerate max_drawdown, non-positive "
            "net_profit, insufficient trades, or a non-finite score)"
        )

    best_score = max(score for _, score in selectable)
    best_index = min(index for index, score in selectable if score == best_score)
    best_params = grid_points[best_index].params

    return OptimizationResult(
        n_points=len(point_results),
        base_params=base_params,
        grid_points=grid_points,
        point_results=point_results,
        scores=scores,
        best_index=best_index,
        best_params=best_params,
        best_score=best_score,
        objective_name=objective_name,
    )
