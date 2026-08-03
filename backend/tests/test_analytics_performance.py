"""Tests for `rtb.analytics.performance`.

The two metrics this module introduces -- `return_to_max_drawdown()` and
`max_stagnation_days()` -- existed nowhere in the codebase before it, so
there is no prior implementation to differential-test against. The
`TestHandComputedVerification` class below therefore carries the
independent check: values derived by hand, on paper, from a series small
enough to count, asserted against what the code returns.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest

from rtb.analytics.errors import AnalyticsError
from rtb.analytics.performance import (
    PerformanceSummary,
    max_stagnation_days,
    return_to_max_drawdown,
    summarize_performance,
)


def _at(day: str) -> datetime:
    return datetime.fromisoformat(day)


class TestReturnToMaxDrawdown:
    def test_it_divides_profit_by_the_worst_decline(self) -> None:
        assert return_to_max_drawdown(net_profit=1500.0, max_drawdown=500.0) == 3.0

    def test_a_losing_run_yields_a_negative_ratio(self) -> None:
        assert return_to_max_drawdown(net_profit=-250.0, max_drawdown=500.0) == -0.5

    def test_zero_drawdown_is_none_rather_than_infinity(self) -> None:
        """`inf` would sort a never-drawn-down one-trade run above every
        real candidate in any ranking; `None` says 'not measurable'."""
        assert return_to_max_drawdown(net_profit=1000.0, max_drawdown=0.0) is None

    def test_zero_drawdown_is_none_even_when_nothing_was_earned(self) -> None:
        assert return_to_max_drawdown(net_profit=0.0, max_drawdown=0.0) is None

    def test_a_negative_drawdown_is_refused_not_sign_flipped(self) -> None:
        with pytest.raises(AnalyticsError, match="non-negative magnitude"):
            return_to_max_drawdown(net_profit=1000.0, max_drawdown=-500.0)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_net_profit_is_refused(self, bad: float) -> None:
        with pytest.raises(AnalyticsError, match="net_profit must be finite"):
            return_to_max_drawdown(net_profit=bad, max_drawdown=500.0)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_drawdown_is_refused(self, bad: float) -> None:
        with pytest.raises(AnalyticsError, match="max_drawdown must be finite"):
            return_to_max_drawdown(net_profit=1000.0, max_drawdown=bad)


class TestMaxStagnationDays:
    def test_fewer_than_two_points_is_none_not_zero(self) -> None:
        """`0.0` would be indistinguishable from a run that genuinely
        never stagnated."""
        assert max_stagnation_days([]) is None
        assert max_stagnation_days([(_at("2024-01-01"), 10000.0)]) is None

    def test_a_strictly_rising_series_never_stagnates_beyond_its_steps(self) -> None:
        points = [
            (_at("2024-01-01"), 10000.0),
            (_at("2024-01-02"), 10100.0),
            (_at("2024-01-03"), 10200.0),
        ]
        assert max_stagnation_days(points) == pytest.approx(1.0)

    def test_the_trailing_stretch_counts(self) -> None:
        """A series ending below its peak is STILL stagnating, and that
        open stretch is exactly the one an operator needs to see."""
        points = [
            (_at("2024-01-01"), 10000.0),
            (_at("2024-01-02"), 10500.0),
            (_at("2024-03-02"), 10100.0),
        ]
        # Peak set 2024-01-02; series ends 2024-03-02 without beating it.
        assert max_stagnation_days(points) == pytest.approx(60.0)

    def test_sitting_exactly_at_the_peak_counts_as_stagnation(self) -> None:
        """A new high is `> peak`, strictly: re-touching an old high is
        not progress."""
        points = [
            (_at("2024-01-01"), 10000.0),
            (_at("2024-01-11"), 10000.0),
            (_at("2024-01-21"), 10000.0),
        ]
        assert max_stagnation_days(points) == pytest.approx(20.0)

    def test_sub_day_spans_are_reported_as_fractions(self) -> None:
        start = _at("2024-01-01")
        points = [(start, 10000.0), (start + timedelta(hours=6), 9900.0)]
        assert max_stagnation_days(points) == pytest.approx(0.25)

    def test_equal_timestamps_are_accepted(self) -> None:
        """Several deals routinely share one timestamp."""
        moment = _at("2024-01-01")
        points = [(moment, 10000.0), (moment, 10050.0), (moment, 10020.0)]
        assert max_stagnation_days(points) == pytest.approx(0.0)

    def test_mixed_naive_and_aware_timestamps_are_refused_with_a_typed_error(
        self,
    ) -> None:
        """Python raises a bare `TypeError` when the two are compared,
        which would escape any handler catching this package's own
        error. Checked up front so the message names the index."""
        points = [
            (_at("2024-01-01"), 10000.0),
            (datetime(2024, 1, 2, tzinfo=UTC), 10100.0),
        ]
        with pytest.raises(AnalyticsError, match="consistently naive or consistently"):
            max_stagnation_days(points)

    def test_a_consistently_aware_series_is_accepted(self) -> None:
        points = [
            (datetime(2024, 1, 1, tzinfo=UTC), 10000.0),
            (datetime(2024, 1, 3, tzinfo=UTC), 9900.0),
        ]
        assert max_stagnation_days(points) == pytest.approx(2.0)

    def test_a_backwards_timestamp_is_refused_not_silently_sorted(self) -> None:
        points = [
            (_at("2024-01-02"), 10000.0),
            (_at("2024-01-01"), 10100.0),
        ]
        with pytest.raises(AnalyticsError, match="chronologically ordered"):
            max_stagnation_days(points)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_balance_is_refused(self, bad: float) -> None:
        points = [(_at("2024-01-01"), 10000.0), (_at("2024-01-02"), bad)]
        with pytest.raises(AnalyticsError, match="must be finite"):
            max_stagnation_days(points)

    def test_a_leading_negative_infinity_would_otherwise_seed_the_peak(self) -> None:
        """The channel two earlier docstrings both missed. `-inf` at
        index 0 neither freezes the peak nor is skipped: it enters
        through the `peak_value is None` arm, seeds the peak, and is then
        superseded by the next finite value — which records a span
        measured from index 0 that the 'skipped' reading would never
        produce. With the guard removed this series returns 31.0 days;
        dropping the bad point returns 1.0."""
        points = [
            (_at("2024-01-01"), float("-inf")),
            (_at("2024-02-01"), 10000.0),
            (_at("2024-02-02"), 10100.0),
        ]
        with pytest.raises(AnalyticsError, match="index 0"):
            max_stagnation_days(points)

    def test_a_trailing_non_finite_would_otherwise_stretch_the_final_span(self) -> None:
        """The third channel: the point is skipped by the peak
        comparison but still advances `previous_time`, so the trailing
        stretch is measured out to its timestamp instead of to the last
        real observation."""
        points = [
            (_at("2024-01-01"), 10000.0),
            (_at("2024-01-02"), 9000.0),
            (_at("2024-06-01"), float("nan")),
        ]
        with pytest.raises(AnalyticsError, match="index 2"):
            max_stagnation_days(points)

    def test_a_leading_nan_would_otherwise_freeze_the_peak(self) -> None:
        """Index 0 is the arrangement in which NaN really does freeze
        the peak: it enters through the `peak_value is None` arm, and
        `x > NaN` is false forever after, so no later value can ever
        record a new high. Pinned at index 0 deliberately — an earlier
        revision pinned it MID-series and claimed the same mechanism,
        which is the one placement where the peak demonstrably does NOT
        freeze (the NaN is skipped and the next high advances normally).
        """
        points = [
            (_at("2024-01-01"), float("nan")),
            (_at("2024-01-02"), 10000.0),
            (_at("2024-06-01"), 99999.0),
        ]
        with pytest.raises(AnalyticsError, match="index 0"):
            max_stagnation_days(points)

    def test_a_positive_infinity_would_otherwise_become_an_unbeatable_peak(self) -> None:
        points = [
            (_at("2024-01-01"), 10000.0),
            (_at("2024-01-02"), float("inf")),
            (_at("2024-06-01"), 99999.0),
        ]
        with pytest.raises(AnalyticsError, match="index 1"):
            max_stagnation_days(points)

    def test_a_mid_series_nan_is_refused_even_though_it_would_be_skipped(self) -> None:
        """The guard covers this case too, but for a different reason:
        here the NaN is silently DROPPED rather than freezing anything,
        so the returned span would be the right answer for the wrong
        (incomplete) data. Separated from the two freeze cases so the
        distinction stays pinned rather than blurred into one claim."""
        points = [
            (_at("2024-01-01"), 10000.0),
            (_at("2024-01-02"), float("nan")),
            (_at("2024-01-03"), 10500.0),
        ]
        with pytest.raises(AnalyticsError, match="index 1"):
            max_stagnation_days(points)


class TestHandComputedVerification:
    """The independent check required for a value-computing change: the
    expected numbers below were derived on paper from a series short
    enough to count, not from running the code."""

    POINTS = [
        (_at("2024-01-01"), 10000.0),  # peak set here
        (_at("2024-01-11"), 10500.0),  # new high; waited 10 days
        (_at("2024-01-21"), 10200.0),  # below peak
        (_at("2024-02-10"), 10300.0),  # still below peak
        (_at("2024-03-01"), 9800.0),   # still below peak
        (_at("2024-03-11"), 10600.0),  # new high; waited Jan 11 -> Mar 11
    ]

    def test_stagnation_matches_the_hand_computed_span(self) -> None:
        # By hand: two completed waits, and no open trailing wait because
        # the series ends on a new high.
        #   2024-01-01 -> 2024-01-11 = 10 days
        #   2024-01-11 -> 2024-03-11 = 31 (Jan 11->Feb 11, January has 31)
        #                            + 29 (Feb 11->Mar 11, 2024 is a leap
        #                                  year, so February has 29)
        #                            = 60 days
        # Longest = max(10, 60, 0) = 60.
        assert max_stagnation_days(self.POINTS) == pytest.approx(60.0)

    def test_the_ratio_matches_the_hand_computed_quotient(self) -> None:
        # By hand: the series opens at 10000 and closes at 10600, so net
        # profit is 600. The deepest decline runs from the 10500 peak on
        # Jan 11 to the 9800 trough on Mar 1, i.e. 700. 600 / 700 = 6/7.
        assert return_to_max_drawdown(net_profit=600.0, max_drawdown=700.0) == (
            pytest.approx(6.0 / 7.0)
        )


class TestSummarizePerformance:
    # `trade_count` matches `len(closing_profits)` and `deal_count` is
    # its double, because one round-trip trade produces two deal rows.
    # Kept internally consistent on purpose: a fixture asserting "18
    # trades" while computing its win rate over four samples would let
    # the suite pass on a caller making exactly that mistake.
    BASE = {
        "net_profit": -18.0,
        "gross_profit": 43.0,
        "gross_loss": -61.0,
        "profit_factor": 0.70,
        "expected_payoff": -4.5,
        "trade_count": 4,
        "deal_count": 8,
        "max_drawdown": 465.78,
        "max_drawdown_percent": 4.63,
    }

    def _summary(self, **overrides: object) -> PerformanceSummary:
        kwargs: dict = {
            **self.BASE,
            "closing_profits": [31.0, -41.0, 12.0, -20.0],
            "balance_points": [
                (_at("2023-02-23"), 10000.0),
                (_at("2023-11-30"), 9593.38),
            ],
        }
        kwargs.update(overrides)
        return summarize_performance(**kwargs)  # type: ignore[arg-type]

    def test_it_carries_the_supplied_metrics_through_unchanged(self) -> None:
        summary = self._summary()
        assert summary.net_profit == -18.0
        assert summary.profit_factor == 0.70
        assert summary.trade_count == 4
        assert summary.deal_count == 8
        assert summary.max_drawdown_percent == 4.63

    def test_it_derives_the_ratio_and_the_stagnation(self) -> None:
        summary = self._summary()
        assert summary.return_to_max_drawdown == pytest.approx(-18.0 / 465.78)
        # 2023-02-23 -> 2023-11-30 is day-of-year 54 -> 334 = 280 days,
        # and the series never beats its opening level.
        assert summary.max_stagnation_days == pytest.approx(280.0)

    def test_win_rate_and_averages(self) -> None:
        summary = self._summary()
        assert summary.win_rate_percent == pytest.approx(50.0)
        assert summary.average_win == pytest.approx(21.5)
        assert summary.average_loss == pytest.approx(-30.5)

    def test_the_win_rate_is_a_percent_not_a_fraction(self) -> None:
        """`DealAnalytics.win_rate` on the same package surface is a
        FRACTION (0.5 for the same 2-of-4). The unit lives in this
        field's NAME so the two cannot be confused into a 5000% render.
        """
        summary = self._summary()
        assert summary.win_rate_percent == pytest.approx(50.0)
        assert not hasattr(summary, "win_rate")

    def test_a_scratch_trade_counts_against_the_win_rate(self) -> None:
        """Zero-profit closings sit in the denominator but in neither
        average: a scratch is a real trade that did not win."""
        summary = self._summary(closing_profits=[10.0, 0.0], trade_count=2)
        assert summary.win_rate_percent == pytest.approx(50.0)
        assert summary.average_win == pytest.approx(10.0)
        assert summary.average_loss is None

    def test_no_closings_leaves_the_derived_trade_stats_none(self) -> None:
        """An EMPTY `closing_profits` is accepted against any
        `trade_count` -- it means the caller did not extract per-trade
        results, so the derived stats are `None` rather than computed
        over nothing. Only a NON-EMPTY disagreement is refused."""
        summary = self._summary(closing_profits=[])
        assert summary.trade_count == 4
        assert summary.win_rate_percent is None
        assert summary.average_win is None
        assert summary.average_loss is None

    def test_a_closing_count_disagreeing_with_trade_count_is_refused(self) -> None:
        with pytest.raises(AnalyticsError, match="but trade_count is"):
            self._summary(closing_profits=[10.0, -5.0])

    def test_the_balance_series_range_is_reported_under_its_own_name(self) -> None:
        summary = self._summary()
        assert summary.balance_series_starts_at == _at("2023-02-23")
        assert summary.balance_series_ends_at == _at("2023-11-30")
        assert summary.final_balance == pytest.approx(9593.38)

    def test_the_traded_range_is_none_without_real_trade_timestamps(self) -> None:
        """The balance series opens with a `type='balance'` deposit row,
        so backfilling the traded range from its endpoints would report
        the deposit date as the first trade — overstating the range by
        however long the strategy waited to enter. `None` instead."""
        summary = self._summary()
        assert summary.first_trade_at is None
        assert summary.last_trade_at is None

    def test_the_traded_range_comes_from_the_supplied_trade_times(self) -> None:
        summary = self._summary(
            trade_times=[_at("2023-05-04"), _at("2023-06-01"), _at("2023-09-19")]
        )
        assert summary.first_trade_at == _at("2023-05-04")
        assert summary.last_trade_at == _at("2023-09-19")
        # Still distinct from the balance series, which opened in February.
        assert summary.balance_series_starts_at == _at("2023-02-23")

    def test_unordered_trade_times_are_refused_not_silently_inverted(self) -> None:
        """`first_trade_at`/`last_trade_at` are read positionally, so a
        caller extracting timestamps in ticket order rather than time
        order would otherwise get an inverted range with no symptom."""
        with pytest.raises(AnalyticsError, match="chronologically ordered"):
            self._summary(trade_times=[_at("2023-06-01"), _at("2023-05-04")])

    def test_an_empty_balance_series_leaves_range_and_balance_none(self) -> None:
        summary = self._summary(balance_points=[])
        assert summary.final_balance is None
        assert summary.balance_series_starts_at is None
        assert summary.balance_series_ends_at is None
        assert summary.max_stagnation_days is None

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_closing_profit_is_refused(self, bad: float) -> None:
        with pytest.raises(AnalyticsError, match=r"closing_profits\[1\]"):
            self._summary(closing_profits=[10.0, bad], trade_count=2)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_expected_payoff_is_refused(self, bad: float) -> None:
        with pytest.raises(AnalyticsError, match="expected_payoff must be finite"):
            self._summary(expected_payoff=bad)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_net_or_gross_figure_is_refused(self, bad: float) -> None:
        with pytest.raises(AnalyticsError, match="gross_profit must be finite"):
            self._summary(gross_profit=bad)

    @pytest.mark.parametrize(
        "field", ["profit_factor", "max_drawdown_percent"]
    )
    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_a_non_finite_pass_through_quotient_is_refused(
        self, field: str, bad: float
    ) -> None:
        """Both are quotients computed upstream, carried onto the frozen
        summary verbatim. `None` is legitimate (an undefined quotient);
        a non-finite float is a miscomputed one and would reach the
        operator table unflagged."""
        with pytest.raises(AnalyticsError, match=f"{field} must be finite or None"):
            self._summary(**{field: bad})

    @pytest.mark.parametrize("field", ["profit_factor", "max_drawdown_percent"])
    def test_none_is_still_accepted_for_the_pass_through_quotients(
        self, field: str
    ) -> None:
        summary = self._summary(**{field: None})
        assert getattr(summary, field) is None

    def test_the_negative_drawdown_refusal_propagates_through_the_summary(self) -> None:
        with pytest.raises(AnalyticsError, match="non-negative magnitude"):
            self._summary(max_drawdown=-1.0)

    def test_the_summary_is_frozen(self) -> None:
        summary = self._summary()
        with pytest.raises(FrozenInstanceError):
            summary.net_profit = 0.0  # type: ignore[misc]
