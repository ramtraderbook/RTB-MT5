"""Deterministic deal analytics for RTB-MT5 (Phase 3 — COMPLETE, PR3-PR4).

`rtb.analytics` wraps `pandas`/`numpy` pure functions over deals
already loaded from `rtb.storage`'s repositories (design's "Two
strictly separated packages" decision) -- this package issues no SQL
of its own and never touches `sqlite3` directly.

- `pairing.py`: FIFO per-symbol entry/exit deal pairing into `Trade`
  slices, with an explicit no-guess `pairing_ok=False` fallback for
  ambiguous/unpairable sequences.
- `deals.py`: `compute_deal_analytics()` -- the full deterministic
  metric set (net profit, profit factor, max drawdown, trade count,
  win rate, avg/median trade duration, commission+swap cost,
  long/short bias, monthly breakdown) over one backtest run's deals.
- `models.py`: frozen, JSON-serializable dataclasses (`Trade`,
  `PairingResult`, `MonthlyMetrics`, `DealAnalytics`) shared by both.
- `performance.py`: `summarize_performance()` -- the operator-facing
  metric table required after every backtest (`CLAUDE.md`, "Operator
  protocol"), including the two metrics that existed nowhere before it,
  `return_to_max_drawdown()` and `max_stagnation_days()`. Takes plain
  primitives rather than a model, so it serves both a freshly parsed
  tester report and persisted deals without `rtb.analytics` importing
  `rtb.tester`.
- `baseline.py` (PR4): `compare_to_baseline()` -- per-metric raw +
  percentage deviation between two `DealAnalytics`, NO pass/fail
  threshold (Phase 7 audit-policy scope); `compare_run_to_active_baseline()`
  -- the storage-aware wrapper that looks up and recomputes the active
  baseline via `rtb.storage.repositories.BaselineRepository`.

Public API re-exported here for convenience — equivalent to importing
from the individual submodules directly.
"""

from __future__ import annotations

from rtb.analytics.baseline import (
    BaselineComparison,
    MetricDeviation,
    compare_run_to_active_baseline,
    compare_to_baseline,
)
from rtb.analytics.deals import compute_deal_analytics
from rtb.analytics.errors import AnalyticsError, NoActiveBaselineError
from rtb.analytics.models import DealAnalytics, MonthlyMetrics, PairingResult, Trade
from rtb.analytics.pairing import pair_deals
from rtb.analytics.performance import (
    PerformanceSummary,
    max_stagnation_days,
    return_to_max_drawdown,
    summarize_performance,
)
from rtb.analytics.sharpe import (
    SharpeAssessment,
    deflated_sharpe_ratio,
    expected_maximum_sharpe,
    probabilistic_sharpe_ratio,
    sample_moments,
    sharpe_ratio,
)

__all__ = [
    "AnalyticsError",
    "BaselineComparison",
    "DealAnalytics",
    "MetricDeviation",
    "MonthlyMetrics",
    "NoActiveBaselineError",
    "PairingResult",
    "PerformanceSummary",
    "SharpeAssessment",
    "Trade",
    "compare_run_to_active_baseline",
    "compare_to_baseline",
    "compute_deal_analytics",
    "deflated_sharpe_ratio",
    "expected_maximum_sharpe",
    "max_stagnation_days",
    "pair_deals",
    "probabilistic_sharpe_ratio",
    "return_to_max_drawdown",
    "sample_moments",
    "sharpe_ratio",
    "summarize_performance",
]
