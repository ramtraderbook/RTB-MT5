"""Tests for `rtb.audit.criterion` (change `phase-7-audit-tooling`,
PR2).

Covers spec `audit-verdict` scenarios: default criterion evaluates
deterministically; passing/failing comparison yields PASS/FAIL;
missing/undefined baseline yields BLOCKED, never PASS."""

from __future__ import annotations

from rtb.analytics.baseline import _METRIC_NAMES, BaselineComparison, MetricDeviation
from rtb.audit.config import AuditThresholdConfig, MetricTolerance
from rtb.audit.criterion import (
    VERDICT_BLOCKED,
    VERDICT_FAIL,
    VERDICT_PASS,
    default_audit_criterion,
    evaluate_audit,
)


def _comparison(**overrides: tuple[float | int | None, float | int | None]) -> BaselineComparison:
    """Build a `BaselineComparison` over every known metric, with
    neutral (zero-deviation) defaults, overridden per-metric via
    `overrides={metric_name: (baseline, current)}`."""
    deviations = []
    for name in _METRIC_NAMES:
        if name in overrides:
            baseline, current = overrides[name]
        elif name == "trade_count":
            baseline, current = (50, 50)
        else:
            baseline, current = (100.0, 100.0)
        if baseline is None or current is None:
            delta_raw = None
            delta_pct = None
        else:
            delta_raw = float(current) - float(baseline)
            delta_pct = (delta_raw / float(baseline) * 100.0) if baseline != 0 else None
        deviations.append(
            MetricDeviation(
                name=name,
                baseline=baseline,
                current=current,
                delta_raw=delta_raw,
                delta_pct=delta_pct,
            )
        )
    return BaselineComparison(deviations=tuple(deviations))


class TestDefaultCriterionDeterministic:
    """Spec scenario: Default criterion evaluates deterministically."""

    def test_same_inputs_twice_return_identical_bool(self) -> None:
        comparison = _comparison()
        config = AuditThresholdConfig()

        first = default_audit_criterion(comparison, config)
        second = default_audit_criterion(comparison, config)

        assert first is second
        assert first is True


class TestEvaluateAuditTaxonomy:
    """Spec scenarios: passing comparison yields PASS with full detail
    attached; failing comparison yields FAIL, informational only;
    missing/stale/undefined baseline yields BLOCKED, never PASS."""

    def test_all_gated_metrics_within_tolerance_yields_pass(self) -> None:
        comparison = _comparison()
        config = AuditThresholdConfig()

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_PASS
        assert evaluation.blocked_reason is None
        assert evaluation.breaches == ()
        assert evaluation.comparison is comparison

    def test_one_breached_gated_metric_yields_fail_informational_only(self) -> None:
        # net_profit dropped 60% -- default tolerance allows only 50%
        # adverse (below) deviation.
        comparison = _comparison(net_profit=(100.0, 40.0))
        config = AuditThresholdConfig()

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_FAIL
        assert evaluation.blocked_reason is None
        assert "net_profit" in evaluation.breaches
        # informational: still carries the full comparison, nothing mutated
        assert evaluation.comparison.get("net_profit").current == 40.0

    def test_gated_metric_with_none_delta_pct_yields_blocked(self) -> None:
        """A zero baseline (or any undefined delta_pct) on a GATED
        metric BLOCKS -- never silently passes or fails."""
        comparison = _comparison(profit_factor=(0.0, 1.5))
        config = AuditThresholdConfig()

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_BLOCKED
        assert evaluation.blocked_reason is not None
        assert "profit_factor" in evaluation.blocked_reason
        assert evaluation.breaches == ()

    def test_trade_count_below_min_trades_yields_blocked(self) -> None:
        comparison = _comparison(trade_count=(50, 10))
        config = AuditThresholdConfig(min_trades=30)

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_BLOCKED
        assert evaluation.blocked_reason is not None
        assert "trade_count" in evaluation.blocked_reason

    def test_trade_count_never_yields_pass_when_below_minimum(self) -> None:
        """Spec requirement: Missing or Stale Baseline Yields BLOCKED,
        Never PASS -- applied here to the trade_count floor."""
        comparison = _comparison(trade_count=(50, 5), net_profit=(100.0, 200.0))
        config = AuditThresholdConfig(min_trades=30)

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict != VERDICT_PASS
        assert evaluation.verdict == VERDICT_BLOCKED


class TestAdverseDirectionCorrectForNegativeBaseline:
    """Bugfix `jd-fix-round-1`, FIX-5: `_is_adverse()` judged the
    adverse direction on `delta_pct`'s sign alone, which flips when the
    baseline metric value is negative -- a WORSE result could read as
    an improvement (false PASS). Fixed to judge on the actual raw
    movement (current vs baseline) instead."""

    def test_worse_negative_net_profit_is_detected_as_a_breach(self) -> None:
        """baseline net_profit=-100, current=-200 (a bigger loss --
        WORSE) has delta_pct=+100.0 (a positive number, since dividing
        by a negative baseline flips the sign) -- the old sign-only
        check read this as an IMPROVEMENT and never breached."""
        comparison = _comparison(net_profit=(-100.0, -200.0))
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),),
        )

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_FAIL
        assert "net_profit" in evaluation.breaches

    def test_improved_negative_net_profit_is_not_a_breach(self) -> None:
        """baseline net_profit=-100, current=-50 (a smaller loss --
        an IMPROVEMENT) must never breach."""
        comparison = _comparison(net_profit=(-100.0, -50.0))
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),),
        )

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_PASS
        assert evaluation.breaches == ()
