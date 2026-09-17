"""Per-fold walk-forward runner (change `campaign-walk-forward`, PR2,
task 7.1).

`run_walk_forward()` loops the EXISTING Phase 2 `rtb.tester.backtest.
run_backtest()` once per generated `FoldWindow`, parses each produced
report with `rtb.tester.report.parse_report()`, and aggregates the
per-fold `BacktestMetrics` into a `WalkForwardResult` via
`rtb.walkforward.models.build_walk_forward_result()`. It NEVER invokes
or depends on the native MT5 optimizer (spec `walk-forward-robustness`,
requirement "Deterministic Orchestration Over Independently
Deterministic Per-Fold Backtests" -- "the orchestrator MUST NOT depend
on, invoke, or require the native MT5 optimizer").

`run_backtest_fn`/`parse_report_fn` are injectable (default: the real
`run_backtest`/`parse_report`) so tests can fake the tester entirely,
mirroring the Phase 2 fake-tester pattern -- no real MT5 terminal is
ever required to exercise this module's own test suite.

**Failure semantics are settled, not incidental** (design decision 3):
a per-fold `run_backtest()`/`parse_report()` failure raises
`FoldExecutionError`; a fold whose parsed report has fewer than
`config.min_trades_per_fold` trades raises `InsufficientFoldTradesError`.
Both are INCONCLUSIVE -- an infrastructure/degenerate-data condition,
NOT a statistical criterion FAIL -- so this function performs NO
database writes of any kind and mutates NO candidate/campaign state on
either path; whatever partial `FoldResult` list has been accumulated so
far is simply discarded when the exception propagates. The caller
(this candidate's `OUT_OF_SAMPLE_PASSED` state) is therefore left
exactly as it was BEFORE this call, retry-safe by construction (there
is nothing here to roll back -- no write ever happened).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path

from rtb.tester.backtest import run_backtest
from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.guard import ApprovedTarget
from rtb.tester.report import BacktestReport, parse_report
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import (
    FoldExecutionError,
    FoldWindowError,
    InsufficientFoldTradesError,
)
from rtb.walkforward.models import (
    FoldResult,
    FoldWindow,
    WalkForwardResult,
    build_walk_forward_result,
)

__all__ = ["run_walk_forward"]

RunBacktestFn = Callable[..., Path]
ParseReportFn = Callable[[Path], BacktestReport]


def _parse_date(text: str) -> date:
    return date.fromisoformat(text)


def run_walk_forward(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    windows: tuple[FoldWindow, ...],
    config: WalkForwardConfig,
    *,
    symbol: str,
    period: str,
    inputs: Mapping[str, object] | None = None,
    run_backtest_fn: RunBacktestFn = run_backtest,
    parse_report_fn: ParseReportFn = parse_report,
    before_dispatch: Callable[[FoldWindow], None] | None = None,
    **backtest_kwargs: object,
) -> WalkForwardResult:
    """Run one deterministic `run_backtest()` call per fold in `windows`
    (dispatched in fold order), parse each report, and aggregate the
    results into a `WalkForwardResult`.

    Raises `FoldWindowError` if `windows` is empty -- a typed, fail-closed
    error, NEVER a bare `ZeroDivisionError` from the aggregation step
    (spec `walk-forward-robustness`, requirement "Degenerate fold input
    fails closed with a typed error").

    Raises `FoldExecutionError` if any fold's `run_backtest_fn()` or
    `parse_report_fn()` call fails -- no partial fold set is ever
    aggregated into a result, and this function performs no mutation of
    any kind (spec `walk-forward-robustness`, scenario "A per-fold
    backtest failure raises without mutation and is retry-safe").

    Raises `InsufficientFoldTradesError` if any fold's parsed
    `total_trades` is below `config.min_trades_per_fold` (spec scenario
    "A fold with insufficient trades raises without mutation").

    `**backtest_kwargs` are forwarded verbatim to `run_backtest_fn()`
    for every fold (e.g. `deposit`, `currency`, `leverage`, `model`,
    `timeout`, `portable`) -- only `from_date`/`to_date` vary per fold,
    taken from each `FoldWindow`. A caller-supplied `cwd` is deliberately
    EXCLUDED from that verbatim forwarding and replaced with a per-fold
    subdirectory (`<cwd>/fold_<index>`) instead: forwarding one shared
    `cwd` to every fold would make all N folds share one job directory,
    so each fold's report would silently overwrite the previous fold's,
    losing every per-fold artifact but the last."""
    if not windows:
        raise FoldWindowError(
            "run_walk_forward() requires at least one fold window; got an empty "
            "`windows` tuple -- refusing to run zero folds"
        )

    shared_cwd = backtest_kwargs.pop("cwd", None)

    fold_results: list[FoldResult] = []
    for window in windows:
        fold_kwargs = dict(backtest_kwargs)
        if shared_cwd is not None:
            fold_kwargs["cwd"] = Path(shared_cwd) / f"fold_{window.index}"
        try:
            if before_dispatch is not None:
                before_dispatch(window)
            report_path = run_backtest_fn(
                approved,
                ex5_path,
                symbol=symbol,
                period=period,
                from_date=_parse_date(window.from_date),
                to_date=_parse_date(window.to_date),
                inputs=inputs,
                **fold_kwargs,
            )
            report = parse_report_fn(report_path)
        except (BacktestError, ReportParseError) as exc:
            raise FoldExecutionError(
                f"fold {window.index} ({window.from_date}..{window.to_date}) failed: {exc}"
            ) from exc

        if report.metrics.total_trades < config.min_trades_per_fold:
            raise InsufficientFoldTradesError(
                f"fold {window.index} ({window.from_date}..{window.to_date}) produced "
                f"{report.metrics.total_trades} trade(s), need >= "
                f"{config.min_trades_per_fold}"
            )

        fold_results.append(
            FoldResult(
                index=window.index,
                from_date=window.from_date,
                to_date=window.to_date,
                net_profit=report.metrics.total_net_profit,
                profit_factor=report.metrics.profit_factor,
                expected_payoff=report.metrics.expected_payoff,
                total_trades=report.metrics.total_trades,
                max_drawdown=report.metrics.max_drawdown,
                max_drawdown_percent=report.metrics.max_drawdown_percent,
            )
        )

    return build_walk_forward_result(windows, tuple(fold_results))
