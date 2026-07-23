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


class TestNonFiniteDeviationBlocksNeverSilentlyPasses:
    """`jd-fix-round-9`, G2 (this round's second core defect): `NaN > x`
    and `NaN < -x` are both `False` in Python, so a NaN `delta_raw`
    used to read as "not adverse" -> silent PASS instead of the
    fail-closed BLOCKED it actually warrants (a non-finite deviation
    can arise from entirely finite metric inputs via arithmetic
    overflow -- e.g. from `rtb.audit.adapter.adapt_live_deals()`'s own
    reconstruction, per G1 above). This exact reproduction chain is
    from the round's own task description."""

    def test_nan_current_on_gated_metric_blocks_never_passes(self) -> None:
        """`net_profit` baseline=100.0, current=NaN -> `delta_raw =
        float(nan) - 100.0 = nan`, `delta_pct = nan / 100.0 * 100.0 =
        nan` (computed HONESTLY by `rtb.analytics.baseline._deviate()`,
        the same function `compare_to_baseline()` itself uses -- this is
        not a hand-crafted `MetricDeviation`). Without the fix: `NaN >
        threshold_raw` and `NaN < -threshold_raw` are both `False`, so
        `_is_adverse()` reports "not adverse" -> `default_audit_criterion()`
        returns `True` (passed) -> `evaluate_audit()`'s only guard was
        `delta_pct is None`, which a NaN `delta_pct` does NOT satisfy ->
        silent `VERDICT_PASS`, `breaches=()` -- the exact reproduction
        from this round's own task description. With the fix:
        `_is_gateable()` rejects a non-finite `delta_raw`/`delta_pct`/
        `baseline` outright, so this yields `VERDICT_BLOCKED`, never
        `PASS`."""
        comparison = _comparison(net_profit=(100.0, float("nan")))
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),),
        )

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_BLOCKED
        assert evaluation.verdict != VERDICT_PASS
        assert evaluation.breaches == ()
        assert evaluation.blocked_reason is not None
        assert "net_profit" in evaluation.blocked_reason

    def test_inf_current_reading_as_improvement_still_blocks(self) -> None:
        """`net_profit` baseline=100.0, current=`+inf` under a "below"
        adverse direction -- `_is_adverse()` checks `delta_raw <
        -threshold_raw`; `delta_raw = inf` (a huge, non-adverse
        "improvement" under this direction), so `inf < -threshold_raw`
        is `False` -> pre-fix this ALSO silently passed (not merely the
        `nan` case above) -- an `inf` deviation is exactly as unsound to
        gate on as a `nan` one, since neither can be soundly compared
        against a finite threshold at all. With the fix, both are
        rejected identically by `_is_gateable()`."""
        comparison = _comparison(net_profit=(100.0, float("inf")))
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),),
        )

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_BLOCKED
        assert evaluation.verdict != VERDICT_PASS

    def test_nan_trade_count_blocks_never_falls_through_to_pass_or_fail(self) -> None:
        """`jd-fix-round-9`: `evaluate_audit()`'s trade_count floor check
        was `effective_trade_count < config.min_trades` -- `nan <
        config.min_trades` is `False`, so a NaN `trade_count` did NOT
        trip the pre-fix guard and fell through to the normal criterion
        evaluation instead of BLOCKED."""
        comparison = _comparison(trade_count=(50, float("nan")))
        config = AuditThresholdConfig(min_trades=30)

        evaluation = evaluate_audit(comparison, config)

        assert evaluation.verdict == VERDICT_BLOCKED
        assert evaluation.verdict != VERDICT_PASS
        assert evaluation.verdict != VERDICT_FAIL
        assert evaluation.blocked_reason is not None
        assert "trade_count" in evaluation.blocked_reason

    def test_non_finite_deviation_criterion_invoked_directly_still_conservative(
        self,
    ) -> None:
        """`_breached_tolerances()` (exercised via `default_audit_criterion()`
        directly, bypassing `evaluate_audit()`'s own BLOCKED gate) must
        still answer conservatively -- a breach -- for a non-finite
        deviation, never a silent pass, matching its own documented
        contract."""
        comparison = _comparison(net_profit=(100.0, float("nan")))
        config = AuditThresholdConfig(
            tolerances=(MetricTolerance("net_profit", "below", 50.0),),
        )

        assert default_audit_criterion(comparison, config) is False
