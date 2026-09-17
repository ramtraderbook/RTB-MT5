"""Per-point in-sample optimization runner (change
`phase-9b-candidate-optimization`, PR1).

`run_optimization()` loops the EXISTING Phase 2 `rtb.tester.backtest.
run_backtest()` once per generated `OptimizationGridPoint`, parses each
produced report with `rtb.tester.report.parse_report()`, and aggregates
the per-point `BacktestMetrics` into an `OptimizationResult` via
`rtb.optimization.models.build_optimization_result()`. It NEVER invokes
or depends on the native MT5 optimizer -- every point's varied `params`
are passed as `inputs=` to `run_backtest()`, exactly like
`rtb.sensitivity.runner.run_sensitivity()`.

`run_backtest_fn`/`parse_report_fn` are injectable (default: the real
`run_backtest`/`parse_report`) so tests can fake the tester entirely --
no real MT5 terminal is ever required to exercise this module's own test
suite.

**In-sample confinement is structural, not a runtime check**: `from_date`
and `to_date` are REQUIRED, no-default, keyword-only arguments -- this
function (and this whole package) never reads or references a
campaign's out-of-sample window bounds; the caller (the driver /
`rtb.campaign.optimization_gate`) is entirely responsible for binding
this call to the in-sample training window. OOS leakage through this
package is therefore impossible by construction, not merely refused at
runtime.

**Failure semantics are settled, not incidental** (mirrors
`rtb.sensitivity.runner.run_sensitivity()` verbatim): a per-point
`run_backtest()`/`parse_report()` failure raises
`OptimizationPointExecutionError` -- INCONCLUSIVE, an infrastructure
error, NOT a statistical criterion outcome -- so this function performs
NO database writes of any kind and mutates NO candidate/campaign state
on that path; whatever partial point-result list has been accumulated so
far is simply discarded when the exception propagates. A point with too
few trades or a non-positive/degenerate outcome is NOT an execution
failure here -- it is simply excluded from selection by the objective
(`build_optimization_result()` raises `NoSelectablePointError` only if
EVERY point ends up excluded).

`base_params` is a REQUIRED, no-default, keyword-only argument (Judgment
Day FIX-1, CRITICAL): the caller's OWN exact parameter mapping this grid
was generated from, threaded verbatim into `OptimizationResult.
base_params` -- NEVER reconstructed via arithmetic from a grid point's
own `params`/`offsets`. A prior version of this function reconstructed
`base_params` via `point.params[name] - offset*step` (inverting
`generate_optimization_grid()`'s own `base + offset*step` formula);
IEEE-754 float addition/subtraction is NOT an exact inverse for
non-dyadic floats (e.g. `base=0.1`, `step=0.7`), so that reconstruction
could silently produce a `base_params` that differed from the
candidate's own `params_json` at the bit level, failing
`rtb.campaign.optimization_gate.evaluate_optimization_gate()`'s
exact-equality evidence guard on an otherwise HONEST run. Mirrors
`rtb.sensitivity.runner.run_sensitivity()`'s own exact-read discipline
(`base_params = grid[0].params`) -- no arithmetic reconstruction,
anywhere, ever."""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from types import MappingProxyType

from rtb.optimization.config import OptimizationConfig
from rtb.optimization.errors import OptimizationGridError, OptimizationPointExecutionError
from rtb.optimization.models import (
    OptimizationGridPoint,
    OptimizationPointResult,
    OptimizationResult,
    build_optimization_result,
)
from rtb.optimization.objective import DEFAULT_OBJECTIVE_NAME, Objective, objective_from_config
from rtb.tester.backtest import run_backtest
from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.guard import ApprovedTarget
from rtb.tester.report import BacktestReport, parse_report

__all__ = ["run_optimization"]

RunBacktestFn = Callable[..., Path]
ParseReportFn = Callable[[Path], BacktestReport]

OnPointReportFn = Callable[[OptimizationGridPoint, BacktestReport], None]
"""An optional observer of each grid point's PARSED report.

Exists because `OptimizationPointResult` deliberately carries only the
three fields the objective needs, and the parsed report is dropped as
soon as a point is scored. That is right for the engine -- holding an
arbitrarily large grid's deal tables in memory is exactly the cost the
single-aggregate-page design avoids -- but it left the aggregate report
with no per-point detail at all.

An observer sees the report while it is still in hand and may keep
whatever fixed-size summary it wants.

IT CANNOT INFLUENCE THE GRID, and the claim is bounded by three
mechanisms rather than by good intentions. Its return value is ignored
and its exceptions are caught. It runs AFTER this point's
`OptimizationPointResult` is appended, so the recorded evidence is
already fixed. And the `OptimizationGridPoint` it receives is a COPY
whose `params`/`offsets` are read-only views -- without that third one
the claim was an overclaim, because `OptimizationGridPoint` is frozen
but its mappings are ordinary dicts ALIASED into `result.grid_points`,
which `optimization_gate` recomputes over and serializes as evidence.
`point.params[axis] = x` needs no bypass at all.
"""


def _observable(point: OptimizationGridPoint) -> OptimizationGridPoint:
    """The same grid point, safe to hand to third-party code.

    `OptimizationGridPoint` is a frozen dataclass, which stops an
    observer rebinding `point.params` -- and stops nothing else, because
    the mapping it is bound to is an ordinary `dict` created in
    `rtb.optimization.grid` and aliased, uncopied, into the `grid` tuple
    this function aggregates into `OptimizationResult.grid_points`.
    `rtb.campaign.optimization_gate` recomputes the grid and compares it
    for exact equality, then serializes it as the gate's evidence. So a
    plain `point.params[axis] = x` inside a reporting callback would
    corrupt a verdict's evidence, with no bypass and no warning.

    Copying first and wrapping in `MappingProxyType` closes it twice
    over: the write raises rather than succeeding, and what it would have
    written to is a copy this function never reads again.
    """
    return dataclasses.replace(
        point,
        offsets=MappingProxyType(dict(point.offsets)),
        params=MappingProxyType(dict(point.params)),
    )


def run_optimization(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    grid: tuple[OptimizationGridPoint, ...],
    config: OptimizationConfig,
    *,
    base_params: Mapping[str, object],
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    objective: Objective | None = None,
    objective_name: str = DEFAULT_OBJECTIVE_NAME,
    run_backtest_fn: RunBacktestFn = run_backtest,
    parse_report_fn: ParseReportFn = parse_report,
    on_point_report: OnPointReportFn | None = None,
    before_dispatch: Callable[[OptimizationGridPoint], None] | None = None,
    **backtest_kwargs: object,
) -> OptimizationResult:
    """Run ONE deterministic `run_backtest()` call per point in `grid`
    (dispatched in grid order, over the SAME `from_date`/`to_date`
    IN-SAMPLE window for every point -- OOS is NEVER referenced by this
    function or this package), parse each report, and aggregate/select
    the best point into an `OptimizationResult`.

    Each point's `params` (its own varied parameter set) is passed as
    `inputs=` to `run_backtest_fn()` -- never the native MT5 optimizer.

    Raises `OptimizationGridError` if `grid` is empty, or exceeds
    `config.max_grid_points` (a dispatch-time re-check -- a caller may
    pass a hand-built `grid` that bypasses `generate_optimization_grid()`
    itself).

    Raises `OptimizationPointExecutionError` if any point's
    `run_backtest_fn()` or `parse_report_fn()` call fails -- no partial
    grid is ever aggregated into a result, and this function performs no
    mutation of any kind.

    Raises `NoSelectablePointError` (via `build_optimization_result()`)
    if zero points are selectable under `objective` -- or its
    `AllPointsUnprofitableError` subclass when every point was measured
    (`config.min_trades_per_point` trades or more) and every one of them
    lost money, which is a REJECTION verdict rather than an inconclusive
    grid. `config.min_trades_per_point` is threaded into the builder for
    exactly that distinction; see `whole_grid_unprofitable()`.

    `base_params` is threaded VERBATIM into the returned `OptimizationResult.
    base_params` -- never reconstructed from `grid`/`config` (module
    docstring, Judgment Day FIX-1). Callers MUST pass the SAME exact
    mapping `grid` was generated from (`rtb.optimization.grid.
    generate_optimization_grid(base_params, config)`).

    `objective` defaults to `objective_from_config(config)` (the MAR-like
    `net_profit / max_drawdown` objective, fail-closed per
    `rtb.optimization.objective`'s own docstring) when omitted.

    `**backtest_kwargs` are forwarded verbatim to `run_backtest_fn()` for
    every point -- only `inputs` varies per point, taken from each
    `OptimizationGridPoint.params`. A caller-supplied `cwd` is EXCLUDED
    from that verbatim forwarding and replaced with a per-point
    subdirectory (`<cwd>/point_<index>`) instead, mirroring
    `rtb.sensitivity.runner.run_sensitivity()`'s own per-point job
    isolation exactly."""
    if not grid:
        raise OptimizationGridError(
            "run_optimization() requires at least one OptimizationGridPoint; got an "
            "empty `grid` tuple -- refusing to run zero points"
        )
    if len(grid) > config.max_grid_points:
        raise OptimizationGridError(
            f"run_optimization() received {len(grid)} grid point(s), exceeding "
            f"OptimizationConfig.max_grid_points ({config.max_grid_points!r}) -- "
            "refusing to dispatch any point. generate_optimization_grid() enforces "
            "this cap at grid-generation time, but a caller may pass a hand-built "
            "`grid` that bypasses it -- this re-check fail-closes at dispatch time "
            "too, before any backtest is run."
        )

    effective_objective = objective if objective is not None else objective_from_config(config)

    shared_cwd = backtest_kwargs.pop("cwd", None)

    point_results: list[OptimizationPointResult] = []
    for point in grid:
        point_kwargs: dict[str, object] = dict(backtest_kwargs)
        if shared_cwd is not None:
            point_kwargs["cwd"] = Path(shared_cwd) / f"point_{point.index}"
        try:
            if before_dispatch is not None:
                before_dispatch(point)
            report_path = run_backtest_fn(
                approved,
                ex5_path,
                symbol=symbol,
                period=period,
                from_date=from_date,
                to_date=to_date,
                inputs=point.params,
                **point_kwargs,
            )
            report = parse_report_fn(report_path)
        except (BacktestError, ReportParseError) as exc:
            raise OptimizationPointExecutionError(
                f"grid point {point.index} (offsets {dict(point.offsets)!r}) failed: {exc}"
            ) from exc

        point_results.append(
            OptimizationPointResult(
                index=point.index,
                offsets=point.offsets,
                net_profit=report.metrics.total_net_profit,
                max_drawdown=report.metrics.max_drawdown,
                total_trades=report.metrics.total_trades,
            )
        )

        if on_point_report is not None:
            # PURELY OBSERVATIONAL, and isolated. This exists so a caller
            # can keep a per-point summary for REPORTING; the scored
            # result is unchanged whether or not anyone is watching.
            #
            # DELIBERATELY AFTER THE APPEND, not before. `BacktestReport`
            # and `BacktestMetrics` are frozen, so an ordinary observer
            # cannot mutate what it is handed -- but reading the metrics
            # into the point result FIRST means the recorded evidence is
            # already fixed before any third-party code touches the
            # report at all, which does not depend on that frozenness
            # holding forever. The ordering is the guarantee; the
            # frozenness is a second lock on the same door.
            #
            # AND THE POINT IS HANDED OVER AS A COPY, because frozen does
            # not mean deeply immutable: `OptimizationGridPoint.params`
            # and `.offsets` are ordinary dicts, and the very same dict
            # objects are aliased into `grid` -> `result.grid_points`,
            # which `optimization_gate` recomputes over and serializes as
            # its evidence. `point.params[axis] = x` needs no bypass at
            # all, so without this an observer could rewrite the recorded
            # grid in place. `MappingProxyType` turns that into a
            # `TypeError` the wrapper below already catches, and the copy
            # underneath means even a proxy defeated by some future route
            # reaches no object this function will use again.
            #
            # Wrapped because an observer must never be able to fail a
            # grid: the measurement is taken and recorded by the time it
            # runs, and losing a whole optimization to a reporting
            # callback would be the worse trade by a wide margin.
            try:
                on_point_report(_observable(point), report)
            except Exception:
                logging.getLogger(__name__).warning(
                    "the per-point report observer raised for grid point %s; the "
                    "optimization is unaffected and that point will simply carry no "
                    "detail in the aggregate report",
                    point.index,
                    exc_info=True,
                )

    return build_optimization_result(
        base_params,
        grid,
        tuple(point_results),
        objective=effective_objective,
        objective_name=objective_name,
        # Passed UNCONDITIONALLY, including when the caller injected its
        # own `objective`. The floor is the CAMPAIGN's declared "enough
        # trades to judge one point", and `whole_grid_unprofitable()`'s
        # claim -- every measured point lost money -- is a statement
        # about the per-point metrics, never about which objective
        # excluded them. A custom objective changes what is SELECTABLE;
        # it cannot change whether the candidate made money.
        min_trades_per_point=config.min_trades_per_point,
    )
