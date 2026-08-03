"""End-to-end research pipeline orchestration (PR6, Phase 2).

`run_research_pipeline()` composes the four Phase 2 building blocks —
`guard.approve()` -> `compile.compile_ea()` -> `backtest.run_backtest()`
-> `report.parse_report()` — into a single call. It is a THIN
orchestration wrapper and introduces NO new spawn path of its own: it
imports no `subprocess`/`os.system`/`os.startfile`/... and contains no
research-terminal or MetaEditor executable-name literal (standing
structural no-unguarded-spawn gate,
`backend/tests/test_tester_structural_guard.py`). Every actual process
launch still goes exclusively through `rtb.tester.process.launch()`,
reached transitively via `compile_ea()`/`run_backtest()`, both
completely unmodified by this PR — this module adds zero new
authorization logic, it only sequences the existing guarded calls.

## Fail-closed composition

`guard.approve()` runs FIRST, before anything is compiled or launched.
A caller targeting an unknown or non-research (`audit_readonly`)
`terminal_id` gets a `GuardRefusal` immediately from `approve()` itself
— `compile_ea()` and `run_backtest()` are never reached, and neither
MetaEditor nor a research terminal is ever spawned for that call (spec
`tester-launch-guard`, requirement "Single choke point, no bypass").
This mirrors exactly what a caller who wired the four calls together by
hand would get; `run_research_pipeline()` exists purely for
convenience, not as an alternate/looser authorization path.

## Operator reporting

`report_sink` (change `backtest-reporting`) is an OPTIONAL injectable
seam, defaulting to `None`. Supplied, it receives the parsed report and
writes the operator's metric block plus a self-contained HTML page; left
alone, nothing about this function changes. It is wired HERE rather than
in `run_backtest()` because this is where a complete, parsed result
exists and where a human is waiting for one -- `run_backtest()` returns
a path and is called once per grid point by an optimization, hundreds of
times per run.

Each stage's own typed failure (`GuardRefusal`, `CompileError`,
`BacktestError`, `ReportParseError`) propagates unchanged — this module
never catches, swallows, or converts one of these into a
partial/default result.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date
from pathlib import Path

from rtb.tester.backtest import run_backtest
from rtb.tester.compile import compile_ea
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, approve
from rtb.tester.process import DEFAULT_JOBS_ROOT, ProcessRunner
from rtb.tester.report import BacktestReport, parse_report

__all__ = ["run_research_pipeline"]


def run_research_pipeline(
    registry: object,
    terminal_id: str,
    mq5_path: str | Path,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    inputs: Mapping[str, object] | None = None,
    deposit: float = 10000.0,
    currency: str = "USD",
    leverage: int = 100,
    model: int = 1,
    symbol_suffix: str = "",
    compile_runner: ProcessRunner | None = None,
    backtest_runner: ProcessRunner | None = None,
    research_prefix: str = DEFAULT_RESEARCH_PREFIX,
    jobs_root: str | Path = DEFAULT_JOBS_ROOT,
    compile_timeout: float = 120,
    backtest_timeout: float = 300,
    report_sink: object | None = None,
    report_identity: object | None = None,
) -> BacktestReport:
    """Run ONE full research-terminal pipeline for `terminal_id` on
    `registry`: approve -> compile `mq5_path` -> backtest the resulting
    `.ex5` on `symbol`/`period` -> parse the produced report.

    Fails closed at the guard: `guard.approve(registry, terminal_id,
    research_prefix=research_prefix)` is called first. Any terminal
    that is unknown, unregistered, or not `research`-mode (including
    every `audit_readonly` demo/real terminal) raises `GuardRefusal`
    here, before `compile_ea()`/`run_backtest()` are ever called and
    before any process is spawned — the exact same fail-closed
    guarantee `guard.approve()` provides standalone (spec
    `tester-launch-guard`).

    `compile_runner`/`backtest_runner` are separate `ProcessRunner`
    injection seams (one per stage) so tests can supply independent
    fakes for MetaEditor vs. the research terminal itself, exactly as
    `compile_ea()`/`run_backtest()` already allow individually.

    Returns the parsed `BacktestReport` on success. Propagates
    `GuardRefusal`, `CompileError`, `BacktestError`, or
    `ReportParseError` unchanged on failure — never a partial or
    default-filled result.
    """
    approved = approve(registry, terminal_id, research_prefix=research_prefix)

    ex5_path = compile_ea(
        approved,
        mq5_path,
        runner=compile_runner,
        research_prefix=research_prefix,
        jobs_root=jobs_root,
        timeout=compile_timeout,
    )

    report_path = run_backtest(
        approved,
        ex5_path,
        symbol=symbol,
        period=period,
        from_date=from_date,
        to_date=to_date,
        inputs=inputs,
        deposit=deposit,
        currency=currency,
        leverage=leverage,
        model=model,
        symbol_suffix=symbol_suffix,
        runner=backtest_runner,
        research_prefix=research_prefix,
        jobs_root=jobs_root,
        timeout=backtest_timeout,
    )

    report = parse_report(report_path)
    _emit_operator_report(report, report_sink, report_identity)
    return report


def _emit_operator_report(
    report: BacktestReport, sink: object | None, identity: object | None
) -> None:
    """Emit the operator report for this run, when a sink was supplied.

    NO-OP WITHOUT A SINK. With `report_sink` left at its `None` default
    this returns immediately, so this function's presence changes
    nothing for any existing caller: the return value, the signature's
    required arguments and every failure path are untouched.

    DUCK-TYPED, NEVER IMPORTED AT MODULE LEVEL. `rtb.reporting` reaches
    `rtb.analytics`, which eagerly loads `pandas` and `numpy`, and this
    module is re-exported by the `rtb.tester` facade -- so a module-level
    import would make `import rtb.tester` pull that whole stack in for
    every caller that only wanted `run_backtest`. The same reasoning
    `rtb.tester.performance`'s own docstring records for why IT is not
    re-exported from the facade.

    A REPORTING FAILURE NEVER FAILS THE RUN. The measurement is already
    complete and parsed by the time this is called; letting a rendering
    error propagate would convert a successful pipeline run into a raised
    exception, discarding a real result over a presentation problem.
    """
    if sink is None:
        return
    try:
        from rtb.reporting import RunIdentity

        sink.emit_backtest(report, identity if identity is not None else RunIdentity())
    except Exception:
        logging.getLogger(__name__).exception(
            "operator report generation failed for this research pipeline run"
        )
