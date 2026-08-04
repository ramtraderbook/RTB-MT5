"""Tests for `rtb.reporting.significance`.

Structured around what the module can get WRONG rather than around its
function list, because every failure mode here produces a number that
looks right:

- a standard error computed on the wrong SCALE is a hundred times too
  small, which does not look wrong -- it looks extremely significant;
- a Wald interval on a degenerate proportion collapses to a single point,
  which reads as certainty;
- an interval that crosses breakeven and is reported as clear turns "we
  cannot tell" into "the edge is real".

The first test is the one that matters most: an INDEPENDENT hand
computation, worked from the operator's own reference figures, that this
module has to reproduce.
"""

from __future__ import annotations

import math

import pytest

from rtb.reporting import RunIdentity, analyze_backtest_report
from rtb.reporting.significance import (
    NORMAL_APPROXIMATION_MINIMUM_COUNT,
    Z_95,
    assess_edge,
    assess_net_results,
    significance_of,
)
from tests.reporting_builders import build_report

IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")


# --------------------------------------------------------------------------
# the independent verification
# --------------------------------------------------------------------------


class TestTheOperatorsWorkedExample:
    """The reference figures, reproduced from a second direction.

    The operator supplied a worked example from the real EURUSD D1
    optimized run: 66.92% hit rate, breakeven at 62.58%, a margin of
    +1.05 standard errors and a 95% interval of [58.8%, 75.0%]. Those
    numbers come from the run's GROSS figures -- `PerformanceSummary`'s
    `win_rate_percent`, `average_win` and `average_loss`, as an MT5
    summary grid publishes them.

    Feeding those exact inputs here checks the ARITHMETIC against a
    number computed outside this codebase. It deliberately does NOT
    endorse the basis: `significance_of()` reads the NET figures, for the
    reason `TradeExtremes` documents at length, and the two disagree.
    `TestTheModuleReadsNetNotGross` below pins that difference so the
    choice cannot be quietly reversed.
    """

    # Measured from backend/var/tester_jobs/8324ac37-.../report.htm, the
    # optimized D1 run: 130 trades, 87 gross winners, average win 16.3237,
    # average loss -27.2979.
    TRADES = 130
    WINS = 87
    AVERAGE_WIN = 16.323678160919542
    AVERAGE_LOSS = -27.297906976744184

    def _report(self):
        return assess_edge(
            trade_count=self.TRADES,
            win_count=self.WINS,
            observed_win_rate_percent=100.0 * self.WINS / self.TRADES,
            average_win=self.AVERAGE_WIN,
            average_loss=self.AVERAGE_LOSS,
        )

    def test_the_payoff_ratio_and_its_breakeven_requirement(self):
        report = self._report()
        # By hand: 16.32367816 / 27.29790698 = 0.59798277...
        assert report.payoff_ratio == pytest.approx(0.59798277, abs=1e-7)
        # 100 / (1 + 0.59798277) = 62.5789...
        assert report.breakeven_win_rate_percent == pytest.approx(62.58, abs=0.005)

    def test_the_observed_rate_and_the_margin(self):
        report = self._report()
        assert report.observed_win_rate_percent == pytest.approx(66.923, abs=0.001)
        # 66.9231 - 62.5789 = 4.3442 percentage points.
        assert report.margin_percentage_points == pytest.approx(4.3442, abs=0.001)

    def test_the_standard_error_is_in_percentage_points(self):
        report = self._report()
        # p = 87/130 = 0.6692308; p(1-p)/n = 0.2213314/130 = 0.001702549;
        # sqrt = 0.0412620; x100 = 4.12620 PERCENTAGE POINTS.
        #
        # THE UNIT IS THE TEST. Returning 0.0413 instead would understate
        # the error by a factor of a hundred and make every margin look
        # a hundred standard errors wide -- which reads as overwhelming
        # significance rather than as a bug.
        expected = 100.0 * math.sqrt((87 / 130) * (1 - 87 / 130) / 130)
        assert expected == pytest.approx(4.1262, abs=0.001)
        assert report.standard_error_percentage_points == pytest.approx(expected, abs=1e-9)

    def test_the_margin_in_standard_errors_matches_the_operators_figure(self):
        report = self._report()
        # 4.3442 / 4.1262 = 1.0528 -> the operator's "+1,05".
        assert report.margin_in_standard_errors == pytest.approx(1.05, abs=0.01)

    def test_the_confidence_interval_matches_the_operators_figure(self):
        report = self._report()
        # 66.9231 +/- 1.959964 * 4.1262 = 66.9231 +/- 8.0871.
        assert report.confidence_low_percent == pytest.approx(58.8, abs=0.05)
        assert report.confidence_high_percent == pytest.approx(75.0, abs=0.05)

    def test_the_conclusion_is_that_the_edge_is_indistinguishable(self):
        report = self._report()
        # 62.58 lies inside [58.84, 75.01]. This is THE finding: a
        # strategy that more than tripled its return-on-drawdown ratio
        # still has an edge no sample of this size can separate from zero.
        assert report.crosses_breakeven is True
        assert report.measurable is True

    def test_the_normal_approximation_is_adequate_at_this_size(self):
        report = self._report()
        # 130 * 0.669 = 87 successes and 43 failures, both well past 5.
        assert report.normal_approximation_adequate is True


# --------------------------------------------------------------------------
# basis
# --------------------------------------------------------------------------


class TestTheModuleReadsNetNotGross:
    def test_significance_of_uses_the_net_figures(self):
        """The hit rate assessed is the NET one, not the summary's gross.

        Commission is charged on both legs, so a trade whose gross result
        is smaller than its total commission is a gross winner and a net
        loser. The gross rate here is 100% and the net rate is 0% -- an
        unmistakable gap, chosen so no rounding can make the two agree.
        """
        report = build_report([1.0, 1.0, 1.0, 1.0], commission_per_leg=2.0)
        analysis = analyze_backtest_report(report, IDENTITY)

        assert analysis.summary.win_rate_percent == pytest.approx(100.0)
        assessed = significance_of(analysis)
        assert assessed.observed_win_rate_percent == pytest.approx(0.0)
        assert assessed.win_count == 0

    def test_the_win_count_comes_from_the_same_rule_as_the_rate(self):
        """A scratch trade counts in the denominator and in neither side.

        The convention `summarize_performance()` and `_extremes()` share.
        A second implementation getting it different would move the hit
        rate without moving the payoff ratio, which is the kind of
        disagreement that produces a plausible and wrong interval.
        """
        assessed = assess_net_results([5.0, 0.0, -5.0, 5.0])
        assert assessed.trade_count == 4
        assert assessed.win_count == 2
        assert assessed.observed_win_rate_percent == pytest.approx(50.0)


# --------------------------------------------------------------------------
# degenerate inputs
# --------------------------------------------------------------------------


class TestDegenerateInputsAreDeclaredNotInvented:
    def test_an_all_winning_run_reports_no_interval(self):
        """A zero standard error is not certainty.

        Every trade winning collapses the Wald interval to [100%, 100%],
        which is the textbook failure of this approximation and a claim no
        sample of any size supports. It is reported as unmeasurable, and
        the interval is `None` rather than a degenerate point.
        """
        assessed = assess_net_results([1.0, 2.0, 3.0])
        assert assessed.observed_win_rate_percent == pytest.approx(100.0)
        assert assessed.standard_error_percentage_points == pytest.approx(0.0)
        assert assessed.margin_in_standard_errors is None
        assert assessed.confidence_low_percent is None
        assert assessed.crosses_breakeven is None
        assert assessed.measurable is False

    def test_a_run_with_no_losing_trade_has_no_payoff_ratio(self):
        assessed = assess_net_results([1.0, 2.0])
        assert assessed.payoff_ratio is None
        assert assessed.breakeven_win_rate_percent is None
        assert assessed.margin_percentage_points is None

    def test_an_empty_run_is_unmeasurable_rather_than_zero(self):
        assessed = assess_net_results([])
        assert assessed.trade_count == 0
        assert assessed.observed_win_rate_percent is None
        assert assessed.measurable is False

    def test_a_non_finite_result_makes_the_whole_assessment_unmeasurable(self):
        """Assessing the remainder would answer a different question.

        A non-finite per-trade result can only come from a defect
        upstream; silently dropping it and reporting an interval over
        what is left would present a partial sample as the whole one.
        """
        assessed = assess_net_results([1.0, float("nan"), -1.0])
        assert assessed.trade_count == 3
        assert assessed.win_count is None
        assert assessed.measurable is False

    def test_an_out_of_range_rate_is_refused_rather_than_clamped(self):
        """A rate above 100 means the caller computed it wrongly.

        Clamping would produce a plausible interval around a fabricated
        centre, which is strictly worse than declaring the quantity
        unmeasurable.
        """
        assessed = assess_edge(
            trade_count=10,
            win_count=11,
            observed_win_rate_percent=110.0,
            average_win=2.0,
            average_loss=-1.0,
        )
        assert assessed.observed_win_rate_percent is None
        assert assessed.standard_error_percentage_points is None
        assert assessed.measurable is False


class TestTheIntervalIsClampedAndTheApproximationIsFlagged:
    def test_the_interval_never_leaves_the_zero_to_hundred_range(self):
        """A rate cannot exceed 100, so neither can its interval bound.

        The unclamped Wald bound here is above 100; a page showing
        `102,4 %` reads as a defect rather than as the approximation
        straining, which is what it is. That the approximation IS
        straining is carried separately, by the flag below, so the clamp
        is never the only evidence of it.
        """
        assessed = assess_net_results([1.0] * 19 + [-1.0])
        assert assessed.observed_win_rate_percent == pytest.approx(95.0)
        unclamped = 95.0 + Z_95 * assessed.standard_error_percentage_points
        assert unclamped > 100.0
        assert assessed.confidence_high_percent == pytest.approx(100.0)

    def test_a_thin_sample_is_flagged_rather_than_withheld(self):
        """An inadequate approximation is a caveat, not a reason to hide.

        Withholding would leave the reader with a hit rate and no
        sampling error at all -- the exact failure the module exists to
        close.
        """
        assessed = assess_net_results([1.0] * 19 + [-1.0])
        failures = 20 - 19
        assert failures < NORMAL_APPROXIMATION_MINIMUM_COUNT
        assert assessed.normal_approximation_adequate is False
        assert assessed.confidence_low_percent is not None


class TestTheCrossingConclusion:
    def test_a_clear_edge_is_reported_as_clear(self):
        """A large, consistent sample can put the interval clear.

        Without this the crossing verdict would be untestable in the
        negative direction, and a module that always says "cannot tell"
        would pass every other test in this file.
        """
        # 400 trades, 90% winners, payoff 1.0 -> breakeven 50%, observed
        # 90%, standard error 1.5pp. Nowhere near crossing.
        assessed = assess_net_results([1.0] * 360 + [-1.0] * 40)
        assert assessed.breakeven_win_rate_percent == pytest.approx(50.0, abs=1.0)
        assert assessed.crosses_breakeven is False
        assert assessed.confidence_low_percent > 50.0

    def test_crossing_is_none_rather_than_false_when_unmeasurable(self):
        """"We could not tell" must never collapse into "no crossing".

        `False` is read as "the edge is real"; `None` is read as "there
        is no answer". Collapsing the two is how an unmeasurable run
        acquires a clean bill of health.
        """
        assessed = assess_net_results([1.0, 2.0])
        assert assessed.crosses_breakeven is None
        assert assessed.crosses_breakeven is not False
