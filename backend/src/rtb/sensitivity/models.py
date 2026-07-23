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
import math
from collections.abc import Mapping
from dataclasses import dataclass

from rtb.sensitivity.errors import GridSpecError

__all__ = [
    "GridPoint",
    "GridPointResult",
    "SensitivityResult",
    "build_sensitivity_result",
]


# TODO(Judgment Day Phase-9 audit round 2, item RC2/NICE-optional): this
# helper is byte-identical across 6 modules (this file, campaign/
# walk_forward_gate.py, campaign/sensitivity_gate.py, campaign/
# optimization_gate.py, optimization/models.py, robustness/models.py). Left
# as local per-module duplication, matching this codebase's existing
# convention of duplicating small helpers across layer boundaries (e.g.
# compile.py's own copy of guard.py's realpath confinement check) rather
# than introducing a new shared leaf module at this stage.
def _sanitize_non_finite(value: object) -> object:
    """Recursively replace any non-finite (NaN/inf) float, anywhere in a
    JSON-serializable value (nested dicts/lists), with `None` (Judgment
    Day Phase-9 audit round 2, item CF2, mirroring `rtb.optimization.
    models.OptimizationResult.to_json()`'s identical treatment) -- used
    before `to_json()`'s own `json.dumps(..., allow_nan=False)` call
    below, so that flag is a fail-loud tripwire that can never actually
    fire in normal operation."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _sanitize_non_finite(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_non_finite(v) for v in value]
    return value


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
    was dispatched for)."""

    index: int
    param_name: str | None
    offset: int
    net_profit: float
    profit_factor: float
    expected_payoff: float
    total_trades: int
    max_drawdown: float
    max_drawdown_percent: float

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
            _sanitize_non_finite(self.to_dict()), allow_nan=False, separators=(",", ":")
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
    `ZeroDivisionError` -- if `point_results` is empty, or if
    `grid_points` and `point_results` do not have the same length
    (mirrors `rtb.walkforward.models.build_walk_forward_result()`'s
    length-correspondence hardening: the two tuples MUST correspond
    point-for-point, or a caller could construct a `SensitivityResult`
    whose persisted `grid_points_json` and `grid_metrics_json` disagree
    structurally)."""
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
