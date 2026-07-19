"""`rtb.analytics` error types.

`AnalyticsError` is the base for every typed error raised by
`rtb.analytics`. `NoActiveBaselineError` is raised by
`rtb.analytics.baseline.compare_run_to_active_baseline()` when the
requested `strategy_id`/`strategy_version` has no active (approved)
baseline yet -- an explicit error, never a silent zero-deviation
comparison (spec `baseline-comparison`, scenario "comparison requested
with no active baseline -> explicit error or explicit 'no baseline'
result, never a silent zero-deviation comparison").
"""

from __future__ import annotations

__all__ = ["AnalyticsError", "NoActiveBaselineError"]


class AnalyticsError(Exception):
    """Base class for every typed error raised by `rtb.analytics`."""


class NoActiveBaselineError(AnalyticsError):
    """Raised by `compare_run_to_active_baseline()` when `strategy_id`
    has no active baseline approved for the given `strategy_version`
    -- either no baseline was ever approved for this lineage, or the
    lineage's active baseline belongs to a different version (spec
    `baseline-comparison`, requirement "Baseline Does Not Carry Over
    Across Strategy Versions Automatically")."""
