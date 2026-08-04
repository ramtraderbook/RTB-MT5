"""Operator reporting: the CLI metric block and the self-contained HTML
page produced after a backtest.

## What this package is for

The pipeline this repository builds is a GATE MACHINE designed for
unattended operation, so every stage reduces a full measurement to
PASS/FAIL and discards the rest -- `make_real_smoke_fn` parses a complete
`BacktestReport` and keeps `total_trades`. That is correct for System A,
which decides without a human. It also means a session relaying pipeline
output verbatim reports verdicts and never numbers, and the operator
protocol (`CLAUDE.md`, "Every backtest reports its numbers, unprompted")
had to be satisfied by hand at the adapter seam, every time, from memory.

This package makes it a capability of the program instead:

- `format_measurement()` -- the operator's metric table plus the derived
  analysis, for the terminal;
- `render_backtest_page()` -- a self-contained HTML page with curves,
  breakdowns and the full trade list;
- `render_grid_page()` -- ONE aggregate page for a whole structure of
  backtests (an optimization grid, walk-forward folds, a sensitivity
  sweep), never one page per point;
- `ReportWriter` -- the injectable seam that wires the two into the call
  sites where a human expects a result.

The terminal block and the page are NOT the same content in two fonts.
The block is the fast read where the run happened; the page is the rich
artefact, and it carries more.

## The link is a two-step contract, and the first step is all the program can do

The program CANNOT produce a `claude.ai` URL. That URL is minted by
Claude Code's `Artifact` tool, which belongs to the harness and not to
this library -- there is no API to call and nothing to integrate.
Verified before this package was written, not assumed. So:

1. the program writes the page to a deterministic path and prints it as
   `file://…`;
2. a Claude Code session publishes that file with `Artifact` to get the
   shareable link.

Step 2 is documented in `CLAUDE.md`'s operator-protocol section so every
future session performs it without being asked.

## Dependency direction, decided rather than inherited

This package imports `rtb.tester.report` (for `BacktestReport`) and
`rtb.analytics` (for the metric table and deal pairing). That places it
firmly on the tester side of the package map, which has a consequence
worth stating because `CLAUDE.md` pins it: **`rtb.api` must never import
`rtb.reporting`.** The web API is explicitly forbidden from loading
`rtb.tester`, and importing this package would drag it in transitively.

If the API ever needs to serve a generated report, it should serve the
already-written FILE from `backend/var/reports/`, which requires no
import of this package at all. That is the intended direction, not a
limitation to work around.
"""

from __future__ import annotations

from rtb.reporting.analysis import (
    assemble_analysis,
    breakeven_win_rate_percent,
    build_histogram,
    payoff_ratio,
)
from rtb.reporting.assets import AssetsUnavailableError, load_page_assets
from rtb.reporting.cli import (
    format_comparison_measurement,
    format_grid_measurement,
    format_measurement,
    format_report_link,
)
from rtb.reporting.comparison import (
    ComparisonReport,
    ComparisonRow,
    MetricSpec,
    build_comparison,
)
from rtb.reporting.copy_es import COPY
from rtb.reporting.costs import CostAdjustment, CostModel, adjust_for_costs
from rtb.reporting.html import build_payload, render_backtest_page
from rtb.reporting.html_comparison import build_comparison_payload, render_comparison_page
from rtb.reporting.html_grid import build_grid_payload, render_grid_page
from rtb.reporting.integrity import (
    OrphanPolicy,
    build_integrity_report,
    harvest_rejected_orders,
    reconcile_decisions,
)
from rtb.reporting.loaders import OptimizationPayloadError, load_optimization_result
from rtb.reporting.models import (
    AnalysisBucket,
    BacktestAnalysis,
    DecisionReconciliation,
    GridPoint,
    GridSummary,
    HistogramBin,
    IntegrityReport,
    MonthCell,
    OrphanSpan,
    PairedTrade,
    RejectedOrder,
    RunIdentity,
    TradeExtremes,
)
from rtb.reporting.significance import (
    SignificanceReport,
    assess_edge,
    assess_net_results,
    significance_of,
)
from rtb.reporting.sink import (
    DEFAULT_REPORTS_ROOT,
    ReportOutcome,
    ReportSink,
    ReportWriter,
    analyze_backtest_report,
    default_reports_root,
)
from rtb.reporting.surface import (
    AxisAggregate,
    GridSurface,
    SurfaceCell,
    SurfacePanel,
    build_surface,
)
from rtb.reporting.trades import (
    build_balance_curve,
    build_paired_trades,
    pair_report_deals,
)

__all__ = [
    "AnalysisBucket",
    "AssetsUnavailableError",
    "AxisAggregate",
    "BacktestAnalysis",
    "COPY",
    "ComparisonReport",
    "ComparisonRow",
    "CostAdjustment",
    "CostModel",
    "DEFAULT_REPORTS_ROOT",
    "DecisionReconciliation",
    "GridPoint",
    "GridSummary",
    "GridSurface",
    "HistogramBin",
    "IntegrityReport",
    "MetricSpec",
    "MonthCell",
    "OptimizationPayloadError",
    "OrphanPolicy",
    "OrphanSpan",
    "PairedTrade",
    "RejectedOrder",
    "ReportOutcome",
    "ReportSink",
    "ReportWriter",
    "RunIdentity",
    "SignificanceReport",
    "SurfaceCell",
    "SurfacePanel",
    "TradeExtremes",
    "adjust_for_costs",
    "analyze_backtest_report",
    "assemble_analysis",
    "assess_edge",
    "assess_net_results",
    "breakeven_win_rate_percent",
    "build_balance_curve",
    "build_comparison",
    "build_comparison_payload",
    "build_grid_payload",
    "build_histogram",
    "build_integrity_report",
    "build_paired_trades",
    "build_payload",
    "build_surface",
    "default_reports_root",
    "format_comparison_measurement",
    "format_grid_measurement",
    "format_measurement",
    "format_report_link",
    "harvest_rejected_orders",
    "load_optimization_result",
    "load_page_assets",
    "pair_report_deals",
    "payoff_ratio",
    "reconcile_decisions",
    "render_backtest_page",
    "render_comparison_page",
    "render_grid_page",
    "significance_of",
]
