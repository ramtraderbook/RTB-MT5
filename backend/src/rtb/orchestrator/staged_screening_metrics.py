"""Optional descriptive metrics from the already parsed Model1 report."""
from __future__ import annotations

import math

from rtb.analytics.errors import AnalyticsError
from rtb.tester.performance import summarize_backtest_report


def screening_report_metrics(report) -> dict[str, float]:
    """Retain available summary values without changing selection on summary refusal."""
    metrics = report.metrics
    values = {
        "profit_factor": metrics.profit_factor,
        "max_drawdown_percent": metrics.max_drawdown_percent,
        "expected_payoff": metrics.expected_payoff,
    }
    try:
        summary = summarize_backtest_report(report)
    except AnalyticsError:
        # A summary can refuse inconsistent trade/deal or balance data even when
        # the native screening scalars remain usable for the existing objective.
        pass
    else:
        values = {name: getattr(summary, name) for name in values}
        values["max_stagnation_days"] = summary.max_stagnation_days
    return {name: value for name, value in values.items()
            if type(value) in (int, float) and math.isfinite(value)}
