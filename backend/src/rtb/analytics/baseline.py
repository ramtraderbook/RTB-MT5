"""Baseline comparison (task 5.7).

`compare_to_baseline()` is a pure function: given two already-computed
`DealAnalytics` (a baseline and a current run), it returns per-metric
raw difference + percentage deviation -- NO pass/fail classification
or threshold field anywhere in its output (spec `baseline-comparison`,
requirement "Comparison Reports Raw and Percentage Deviation Without
Thresholds" -- audit-policy thresholds are Phase 7 scope, out of
bounds here).

`compare_run_to_active_baseline()` is the storage-aware convenience
wrapper real callers use: it looks up the strategy_id lineage's active
baseline FOR THE GIVEN VERSION via
`BaselineRepository.get_active_for_version()`, recomputes that
baseline run's `DealAnalytics` directly from its own stored deals
(never issuing SQL itself -- consumes `rtb.storage.repositories`, same
"Analytics never issues SQL" boundary as `deals.py`), and raises
`NoActiveBaselineError` -- explicitly, never a silent zero-deviation
result -- when no baseline is active for that exact version (spec
scenario "comparison requested with no active baseline").
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from rtb.analytics.deals import compute_deal_analytics
from rtb.analytics.errors import NoActiveBaselineError
from rtb.analytics.models import DealAnalytics
from rtb.storage.repositories import Baseline, BaselineRepository, DealRepository

__all__ = [
    "BaselineComparison",
    "MetricDeviation",
    "compare_run_to_active_baseline",
    "compare_to_baseline",
]

# Fixed comparison order (design decision "fixed to_dict() key order"
# applied here too) -- every scalar metric of `DealAnalytics`, in the
# SAME order as `DealAnalytics.to_dict()`. Structural fields
# (`monthly_breakdown`, `pairing_ok`, `ambiguous_deal_count`,
# `trades`) are intentionally excluded -- they are not single scalar
# metrics to diff raw/percent.
_METRIC_NAMES: tuple[str, ...] = (
    "net_profit",
    "gross_profit",
    "gross_loss",
    "profit_factor",
    "max_drawdown",
    "max_drawdown_percent",
    "trade_count",
    "win_rate",
    "avg_trade_duration_seconds",
    "median_trade_duration_seconds",
    "total_commission",
    "total_swap",
    "long_count",
    "short_count",
    "long_profit",
    "short_profit",
)


@dataclass(frozen=True, slots=True)
class MetricDeviation:
    """Raw + percentage deviation of ONE metric, current vs baseline.
    No pass/fail/threshold field -- classification against a threshold
    is Phase 7 audit policy, explicitly out of scope here (spec
    `baseline-comparison`).

    `delta_raw`/`delta_pct` are `None` when either value is `None`
    (e.g. `profit_factor` with zero losses, or duration fields under a
    degraded/unpaired run) -- never a silently substituted `0.0`.
    `delta_pct` is ALSO `None` when `baseline` is `0` -- percentage
    deviation from a zero baseline is undefined, never a silent
    division by zero."""

    name: str
    baseline: float | int | None
    current: float | int | None
    delta_raw: float | None
    delta_pct: float | None

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "baseline": self.baseline,
            "current": self.current,
            "delta_raw": self.delta_raw,
            "delta_pct": self.delta_pct,
        }


@dataclass(frozen=True, slots=True)
class BaselineComparison:
    """One run's `DealAnalytics` compared against the active
    baseline's `DealAnalytics`, metric by metric. Deliberately carries
    NO pass/fail/threshold field anywhere -- audit-policy
    classification is Phase 7 scope (spec `baseline-comparison`,
    requirement "Comparison Reports Raw and Percentage Deviation
    Without Thresholds")."""

    deviations: tuple[MetricDeviation, ...]

    def to_dict(self) -> dict[str, object]:
        return {"deviations": [deviation.to_dict() for deviation in self.deviations]}

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization -- the same two
        input `DealAnalytics` ALWAYS produce byte-identical output.

        DELIBERATELY keeps `json.dumps`'s default `allow_nan=True`
        (`jd-fix-round-9`, C9 WITHDRAWN after dual-judge review). Passing
        `allow_nan=False` was tried here as defense in depth and REVERTED:
        the sole production caller,
        `rtb.audit.runner.run_audit()`'s final `_persist(...)`, evaluates
        this OUTSIDE any `try`/`except`, so raising here converted a
        correctly-BLOCKED verdict into an UNCAUGHT `ValueError` escaping
        `run_audit()` after account provenance was resolved -- breaking
        that module's "every post-provenance path yields a PERSISTED
        BLOCKED row, never raises" contract, and specifically preventing
        the very BLOCKED row that a non-finite deviation is supposed to
        produce (the payload that triggers BLOCKED is the same payload
        that would fail to serialize). Persisting an ugly row beats
        persisting nothing.

        Hardening this safely requires guarding the CALLER (persist a
        BLOCKED row with `comparison_json=None` under its own
        `blocked_stage`), not this serializer -- that caller-side guard
        now EXISTS: `rtb.audit.runner.run_audit()`'s
        `_non_finite_metric_names()` check, immediately after
        `evaluate_audit()`, forces a persisted BLOCKED row with
        `comparison_json=None` and `blocked_stage=
        "non_finite_comparison"` (`jd-fix-round-10`) -- see that
        function's own docstring."""
        return json.dumps(self.to_dict(), separators=(",", ":"))

    def get(self, name: str) -> MetricDeviation:
        """The `MetricDeviation` for one named metric. Raises
        `KeyError` if `name` is not a compared metric."""
        for deviation in self.deviations:
            if deviation.name == name:
                return deviation
        raise KeyError(name)


def _deviate(
    name: str,
    baseline_value: float | int | None,
    current_value: float | int | None,
) -> MetricDeviation:
    if baseline_value is None or current_value is None:
        return MetricDeviation(
            name=name,
            baseline=baseline_value,
            current=current_value,
            delta_raw=None,
            delta_pct=None,
        )
    delta_raw = float(current_value) - float(baseline_value)
    delta_pct = (delta_raw / float(baseline_value) * 100.0) if baseline_value != 0 else None
    return MetricDeviation(
        name=name,
        baseline=baseline_value,
        current=current_value,
        delta_raw=delta_raw,
        delta_pct=delta_pct,
    )


def compare_to_baseline(*, baseline: DealAnalytics, current: DealAnalytics) -> BaselineComparison:
    """Per-metric raw + percentage deviation of `current` against
    `baseline` -- pure function, deterministic, no thresholds (spec
    `baseline-comparison`, requirement "Comparison Reports Raw and
    Percentage Deviation Without Thresholds"). The same two inputs
    ALWAYS produce the same `BaselineComparison.to_json()` output."""
    deviations = tuple(
        _deviate(name, getattr(baseline, name), getattr(current, name)) for name in _METRIC_NAMES
    )
    return BaselineComparison(deviations=deviations)


def compare_run_to_active_baseline(
    *,
    baseline_repo: BaselineRepository,
    deal_repo: DealRepository,
    strategy_id: str,
    strategy_version: int,
    current: DealAnalytics,
    active_baseline: Baseline | None = None,
) -> BaselineComparison:
    """Compare `current` against `strategy_id`'s active baseline FOR
    `strategy_version`. Recomputes the baseline run's `DealAnalytics`
    directly from its own stored deals (`compute_deal_analytics()`
    over `DealRepository.list_for_backtest()`) rather than trusting a
    persisted snapshot, so every comparison reflects the current
    analytics logic. Raises `NoActiveBaselineError` -- explicitly,
    never a silent zero-deviation result -- when `strategy_id` has no
    active baseline approved for THIS exact version (spec
    `baseline-comparison`, scenarios "comparison requested with no
    active baseline" and "Baseline Does Not Carry Over Across Strategy
    Versions Automatically").

    `active_baseline` (bugfix, `jd-fix-round-3`, FIX-8): an already-
    resolved `Baseline` row, when the caller (`rtb.audit.runner.
    run_audit()`) has already looked one up itself -- e.g. to key
    `compute_audit_hash()`'s `active_baseline_identity`. When supplied,
    `baseline_repo.get_active_for_version()` is NOT called again here,
    closing a TOCTOU window where a concurrent `BaselineRepository.
    approve()` between the runner's own lookup and this function's
    (previously separate) internal lookup could key the audit hash on
    one baseline while actually comparing against a DIFFERENT one. When
    omitted (every existing caller), behavior is unchanged: this
    function resolves the active baseline itself."""
    active = (
        active_baseline
        if active_baseline is not None
        else baseline_repo.get_active_for_version(strategy_id, strategy_version)
    )
    if active is None:
        raise NoActiveBaselineError(
            f"strategy_id {strategy_id!r} version {strategy_version!r} has no active baseline"
        )
    baseline_deals = deal_repo.list_for_backtest(active.backtest_id)
    baseline_analytics = compute_deal_analytics(baseline_deals)
    return compare_to_baseline(baseline=baseline_analytics, current=current)
