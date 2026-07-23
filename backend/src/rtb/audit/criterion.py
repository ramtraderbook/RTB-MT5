"""`AuditCriterion` + `evaluate_audit()` (change `phase-7-audit-tooling`,
PR2, spec `audit-verdict`).

`evaluate_audit()` is a PURE function -- no DB access, no clock/random
reads -- over an already-computed `BaselineComparison` and an
`AuditThresholdConfig`, returning exactly one overall verdict (`PASS`,
`FAIL`, or `BLOCKED`) plus the full comparison payload for
traceability. It never emits a per-metric pass/fail flag (spec
requirement "evaluate_audit() Yields One Overall Verdict Plus
Per-Metric Detail").

Verdict taxonomy (design decision "Verdict taxonomy"):
  BLOCKED -- fail-closed: the comparison could not soundly gate at all
    (a gated metric's `delta_raw`/`delta_pct`/`baseline` is `None` or
    non-finite -- NaN/inf, `jd-fix-round-9` -- including a zero
    baseline, or `trade_count` is `None`/below `config.min_trades`/
    non-finite).
  FAIL -- the comparison ran and at least one gated metric breached its
    tolerance -- informational only, mutates nothing.
  PASS -- the comparison ran and every gated metric stayed within
    tolerance.

Non-gated metrics (any `BaselineComparison` metric with no matching
`MetricTolerance`) are carried in the comparison payload but never gate
the verdict."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from rtb.analytics.baseline import BaselineComparison, MetricDeviation
from rtb.audit.config import AuditThresholdConfig, MetricTolerance

__all__ = [
    "VERDICT_BLOCKED",
    "VERDICT_FAIL",
    "VERDICT_PASS",
    "AuditCriterion",
    "AuditEvaluation",
    "default_audit_criterion",
    "evaluate_audit",
]

VERDICT_PASS = "PASS"
VERDICT_FAIL = "FAIL"
VERDICT_BLOCKED = "BLOCKED"

AuditCriterion = Callable[[BaselineComparison, AuditThresholdConfig], bool]
"""A pure `(comparison, config) -> passed` function -- no I/O, no
mutation of its inputs (spec `audit-verdict`, requirement "AuditCriterion
Is a Pure Callable With a Default")."""


def default_audit_criterion(comparison: BaselineComparison, config: AuditThresholdConfig) -> bool:
    """DEFAULT criterion: passes iff every gated metric's adverse
    deviation stays within its `MetricTolerance.max_adverse_pct`. A
    gated metric with a `None` `delta_pct` is treated as a FAIL here --
    `evaluate_audit()` itself upgrades that specific case to BLOCKED
    (a criterion cannot distinguish FAIL from BLOCKED; only
    `evaluate_audit()` does, per the module docstring's verdict
    taxonomy)."""
    return not _breached_tolerances(comparison, config.tolerances)


def _is_gateable(deviation: MetricDeviation) -> bool:
    """Whether `deviation` can be SOUNDLY gated at all (`jd-fix-round-9`).

    `NaN > x` and `NaN < -x` are both `False` in Python -- a non-finite
    `delta_raw` therefore reads as "not adverse" to `_is_adverse()`
    below, silently yielding PASS instead of the fail-closed BLOCKED
    this deviation actually warrants (arithmetic overflow, e.g. from
    `rtb.audit.adapter.adapt_live_deals()`'s own reconstruction, or from
    the analytics layer, can synthesize a NaN/inf `delta_raw`/`delta_pct`
    out of entirely finite metric inputs). `delta_raw is None` is
    included for symmetry only -- a behavioural no-op, since
    `MetricDeviation`'s own docstring guarantees `delta_raw is None`
    implies `delta_pct is None`, which is already checked directly."""
    return (
        deviation.delta_raw is not None
        and deviation.delta_pct is not None
        and deviation.baseline is not None
        and math.isfinite(deviation.delta_raw)
        and math.isfinite(deviation.delta_pct)
        and math.isfinite(deviation.baseline)
    )


def _is_adverse(deviation: MetricDeviation, tolerance: MetricTolerance) -> bool:
    """Whether `deviation` breached `tolerance`'s adverse-direction
    threshold (bugfix, `jd-fix-round-1`, FIX-5).

    Judged on the ACTUAL raw movement (`deviation.delta_raw`, current
    minus baseline) against a threshold scaled to the baseline's
    MAGNITUDE (`abs(deviation.baseline)`), never on `delta_pct`'s sign
    alone: `delta_pct = delta_raw / baseline * 100` flips sign whenever
    `baseline` is negative -- e.g. baseline `net_profit = -100`, current
    `-200` is a WORSE outcome (a bigger loss), but its `delta_pct` is
    `+100.0`, which the old sign-only check read as an IMPROVEMENT,
    silently swallowing a real breach (false PASS). Comparing raw
    deltas against a magnitude-scaled threshold gives the identical
    answer to the old check whenever `baseline > 0` (the common case),
    and the CORRECT one when `baseline < 0`."""
    threshold_raw = tolerance.max_adverse_pct / 100.0 * abs(deviation.baseline)
    if tolerance.adverse == "above":
        return deviation.delta_raw > threshold_raw
    return deviation.delta_raw < -threshold_raw


def _breached_tolerances(
    comparison: BaselineComparison, tolerances: tuple[MetricTolerance, ...]
) -> tuple[str, ...]:
    breached: list[str] = []
    for tolerance in tolerances:
        deviation = comparison.get(tolerance.metric)
        if not _is_gateable(deviation):
            # None/non-finite-metric handling is evaluate_audit()'s job
            # (-> BLOCKED, `jd-fix-round-9`); the criterion itself only
            # ever reports a breach here so a caller invoking the
            # criterion directly still gets a conservative (fail) answer
            # rather than a silent pass on an ungateable (undefined OR
            # non-finite) deviation.
            breached.append(tolerance.metric)
            continue
        if _is_adverse(deviation, tolerance):
            breached.append(tolerance.metric)
    return tuple(breached)


@dataclass(frozen=True, slots=True)
class AuditEvaluation:
    """The pure result of `evaluate_audit()`: exactly one overall
    `verdict`, an optional `blocked_reason` (non-`None` iff
    `verdict == BLOCKED`), the full `comparison` payload for
    traceability, and `breaches` -- the gated metric names that
    breached tolerance (empty for PASS/BLOCKED)."""

    verdict: str
    blocked_reason: str | None
    comparison: BaselineComparison
    breaches: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "verdict": self.verdict,
            "blocked_reason": self.blocked_reason,
            "comparison": self.comparison.to_dict(),
            "breaches": list(self.breaches),
        }


def evaluate_audit(
    comparison: BaselineComparison,
    config: AuditThresholdConfig,
    *,
    trade_count: int | None = None,
    criterion: AuditCriterion = default_audit_criterion,
) -> AuditEvaluation:
    """Evaluate `comparison` against `config` and return exactly one
    `AuditEvaluation` (spec `audit-verdict`).

    `trade_count` defaults to `comparison.get("trade_count").current`
    when not supplied explicitly -- BLOCKED if it is `None`, non-finite,
    or below `config.min_trades` (`jd-fix-round-9`: a NaN `trade_count`
    makes `effective_trade_count < config.min_trades` `False`, which
    would otherwise silently fall through to PASS/FAIL). Any gated
    metric with a `None` OR non-finite `delta_raw`/`delta_pct`/`baseline`
    (including a zero baseline) ALSO yields BLOCKED, never FAIL -- the
    comparison could not soundly gate that metric at all (design
    decision "Verdict taxonomy")."""
    effective_trade_count = (
        trade_count if trade_count is not None else comparison.get("trade_count").current
    )
    if (
        effective_trade_count is None
        or not math.isfinite(effective_trade_count)
        or effective_trade_count < config.min_trades
    ):
        return AuditEvaluation(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                f"trade_count {effective_trade_count!r} is None, non-finite, or below "
                f"config.min_trades {config.min_trades!r}"
            ),
            comparison=comparison,
            breaches=(),
        )

    ungateable_metrics = tuple(
        tolerance.metric
        for tolerance in config.tolerances
        if not _is_gateable(comparison.get(tolerance.metric))
    )
    if ungateable_metrics:
        return AuditEvaluation(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                f"gated metric(s) {ungateable_metrics!r} have an undefined or non-finite "
                "deviation (None delta_raw/delta_pct/baseline, e.g. a zero baseline, "
                "or a NaN/inf value from arithmetic overflow) -- cannot soundly gate"
            ),
            comparison=comparison,
            breaches=(),
        )

    passed = bool(criterion(comparison, config))
    breaches = () if passed else _breached_tolerances(comparison, config.tolerances)
    return AuditEvaluation(
        verdict=VERDICT_PASS if passed else VERDICT_FAIL,
        blocked_reason=None,
        comparison=comparison,
        breaches=breaches,
    )
