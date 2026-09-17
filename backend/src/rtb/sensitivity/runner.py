"""Per-point sensitivity runner (change `campaign-sensitivity`, PR2,
task 7.1).

`run_sensitivity()` loops the EXISTING Phase 2 `rtb.tester.backtest.
run_backtest()` once per generated `GridPoint`, parses each produced
report with `rtb.tester.report.parse_report()`, and aggregates the
per-point `BacktestMetrics` into a `SensitivityResult` via
`rtb.sensitivity.models.build_sensitivity_result()`. It NEVER invokes or
depends on the native MT5 optimizer -- every point's perturbed `params`
are passed as `inputs=` to `run_backtest()`, which builds the `.set` via
the existing `write_ea_set_file()`.

`run_backtest_fn`/`parse_report_fn` are injectable (default: the real
`run_backtest`/`parse_report`) so tests can fake the tester entirely,
mirroring `rtb.walkforward.runner`'s fake-tester pattern -- no real MT5
terminal is ever required to exercise this module's own test suite.

The runner owns no database dependency. Callers may supply load/persist
callbacks that turn each completed point into durable evidence. A retry
loads completed points in grid order and dispatches only the missing
ones. Execution and trade-count failures remain inconclusive and no
aggregate result escapes, while already committed point evidence stays
available for the next attempt.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

from rtb.sensitivity.config import SensitivityConfig
from rtb.sensitivity.errors import (
    GridPointExecutionError,
    GridSpecError,
    InsufficientPointTradesError,
)
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    SensitivityResult,
    build_sensitivity_result,
)
from rtb.tester.backtest import run_backtest
from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.guard import ApprovedTarget
from rtb.tester.report import BacktestReport, parse_report

__all__ = ["run_sensitivity"]

RunBacktestFn = Callable[..., Path]
ParseReportFn = Callable[[Path], BacktestReport]
LoadPointResultFn = Callable[[GridPoint], GridPointResult | None]
PersistPointReportFn = Callable[[GridPoint, BacktestReport], int]


def run_sensitivity(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    grid: tuple[GridPoint, ...],
    config: SensitivityConfig,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    run_backtest_fn: RunBacktestFn = run_backtest,
    parse_report_fn: ParseReportFn = parse_report,
    load_point_result_fn: LoadPointResultFn | None = None,
    persist_point_report_fn: PersistPointReportFn | None = None,
    before_dispatch: Callable[[GridPoint], None] | None = None,
    **backtest_kwargs: object,
) -> SensitivityResult:
    """Run one deterministic `run_backtest()` call per point in `grid`
    (dispatched in grid order, over the SAME `from_date`/`to_date`
    in-sample window for every point -- OOS is never touched), parse
    each report, and aggregate the results into a `SensitivityResult`.

    Each point's `params` (its own perturbed parameter set) is passed as
    `inputs=` to `run_backtest_fn()` -- never the native MT5 optimizer.

    Raises `GridPointExecutionError` if any point's `run_backtest_fn()`
    or `parse_report_fn()` call fails. No partial aggregate escapes.

    `load_point_result_fn` may return a previously persisted result for a
    point; its grid identity and trade floor are revalidated before reuse.
    `persist_point_report_fn` receives each newly parsed valid report and
    returns the durable `backtest_id` recorded in `GridPointResult`.

    Raises `InsufficientPointTradesError` if any point's parsed
    `total_trades` is below `config.min_trades_per_point`.

    `**backtest_kwargs` are forwarded verbatim to `run_backtest_fn()` for
    every point (e.g. `deposit`, `currency`, `leverage`, `model`,
    `timeout`, `portable`) -- only `inputs` varies per point, taken from
    each `GridPoint.params`. A caller-supplied `cwd` is deliberately
    EXCLUDED from that verbatim forwarding and replaced with a per-point
    subdirectory (`<cwd>/point_<index>`) instead: forwarding one shared
    `cwd` to every point would make all N points share one job
    directory, so each point's report would silently overwrite the
    previous point's, losing every per-point artifact but the last (the
    walk-forward round-1 fix, applied here from the start)."""
    if not grid:
        raise GridSpecError(
            "run_sensitivity() requires at least one GridPoint; got an empty "
            "`grid` tuple -- refusing to run zero points"
        )
    if len(grid) > config.max_grid_points:
        raise GridSpecError(
            f"run_sensitivity() received {len(grid)} grid point(s), exceeding "
            f"SensitivityConfig.max_grid_points ({config.max_grid_points!r}) -- "
            "refusing to dispatch any point. `generate_perturbation_grid()` "
            "enforces this cap at grid-generation time, but a caller may pass a "
            "hand-built `grid` that bypasses it -- this re-check fail-closes at "
            "dispatch time too, before any backtest is run."
        )
    if grid[0].param_name is not None:
        raise GridSpecError(
            f"run_sensitivity() requires grid[0] to be the baseline point "
            f"(param_name is None) -- got param_name={grid[0].param_name!r} at index "
            f"{grid[0].index!r} -- refusing to treat a non-baseline point as the base "
            "params for this run (FIX 7, fails fast BEFORE any backtest is dispatched; "
            "the sensitivity gate's own evidence guard would otherwise only catch this "
            "downstream, after every point's backtest already ran)"
        )

    shared_cwd = backtest_kwargs.pop("cwd", None)

    point_results: list[GridPointResult] = []
    for point in grid:
        persisted = load_point_result_fn(point) if load_point_result_fn is not None else None
        if persisted is not None:
            if (
                persisted.index != point.index
                or persisted.param_name != point.param_name
                or persisted.offset != point.offset
            ):
                raise GridSpecError(
                    f"persisted sensitivity result for point {point.index!r} does not "
                    "match that grid point's index/param_name/offset"
                )
            if persisted.total_trades < config.min_trades_per_point:
                raise InsufficientPointTradesError(
                    f"persisted grid point {point.index} produced "
                    f"{persisted.total_trades} trade(s), need >= "
                    f"{config.min_trades_per_point}"
                )
            point_results.append(persisted)
            continue

        point_kwargs = dict(backtest_kwargs)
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
            raise GridPointExecutionError(
                f"grid point {point.index} ({point.param_name!r}, offset "
                f"{point.offset!r}) failed: {exc}"
            ) from exc

        if report.metrics.total_trades < config.min_trades_per_point:
            raise InsufficientPointTradesError(
                f"grid point {point.index} ({point.param_name!r}, offset "
                f"{point.offset!r}) produced {report.metrics.total_trades} "
                f"trade(s), need >= {config.min_trades_per_point}"
            )

        backtest_id = (
            persist_point_report_fn(point, report)
            if persist_point_report_fn is not None
            else None
        )
        point_results.append(
            GridPointResult(
                index=point.index,
                param_name=point.param_name,
                offset=point.offset,
                net_profit=report.metrics.total_net_profit,
                profit_factor=report.metrics.profit_factor,
                expected_payoff=report.metrics.expected_payoff,
                total_trades=report.metrics.total_trades,
                max_drawdown=report.metrics.max_drawdown,
                max_drawdown_percent=report.metrics.max_drawdown_percent,
                backtest_id=backtest_id,
            )
        )

    base_params = grid[0].params
    return build_sensitivity_result(
        base_params,
        grid,
        tuple(point_results),
        max_neighbor_profit_degradation=config.max_neighbor_profit_degradation,
    )
