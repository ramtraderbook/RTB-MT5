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
    SignificanceVerdict,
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


class TestExactAdequacyCounts:
    @pytest.mark.parametrize(
        ("wins", "losses", "expected"),
        (
            (35, 5, True),
            (36, 5, True),
            (37, 4, False),
        ),
    )
    def test_integer_counts_decide_the_normal_approximation_boundary(
        self, wins: int, losses: int, expected: bool
    ) -> None:
        assessed = assess_net_results([25.0] * wins + [-25.0] * losses)

        assert assessed.win_count == wins
        assert assessed.normal_approximation_adequate is expected

    def test_percentage_reconstruction_remains_the_fallback_without_a_win_count(self):
        assessed = assess_edge(
            trade_count=41,
            win_count=None,
            observed_win_rate_percent=100.0 * 36 / 41,
            average_win=25.0,
            average_loss=-25.0,
        )

        assert assessed.normal_approximation_adequate is False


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


class TestTheVerdictCarriesADirection:
    """`crosses_breakeven` is direction-free, and every surface used to
    render a sentence, a flag and a colour from it alone. The
    not-crossing copy asserted a SIDE, so an interval sitting entirely
    BELOW the requirement -- a loss distinguishable from zero -- was
    announced as beating it, in green.

    The numbers below are the real run that exposed it: XAUUSD H4
    short-only, 2024-2025.
    """

    def _report(self, *, trades, wins, average_win, average_loss):
        return assess_edge(
            trade_count=trades,
            win_count=wins,
            observed_win_rate_percent=100.0 * wins / trades,
            average_win=average_win,
            average_loss=average_loss,
        )

    def test_an_interval_entirely_below_the_requirement_is_BELOW(self):
        # 1903 trades, 505 net winners, payoff 2.403 -> breakeven 29.38%,
        # observed 26.54%, -2.81 standard errors, interval [24.6, 28.5].
        report = self._report(
            trades=1903, wins=505, average_win=118.31, average_loss=-49.23
        )
        assert report.crosses_breakeven is False
        assert report.margin_percentage_points < 0
        assert report.confidence_high_percent < report.breakeven_win_rate_percent
        assert report.verdict is SignificanceVerdict.BELOW

    def test_an_interval_entirely_above_the_requirement_is_ABOVE(self):
        report = self._report(
            trades=1995, wins=448, average_win=208.46, average_loss=-48.19
        )
        assert report.crosses_breakeven is False
        assert report.margin_percentage_points > 0
        assert report.confidence_low_percent > report.breakeven_win_rate_percent
        assert report.verdict is SignificanceVerdict.ABOVE

    def test_an_interval_containing_the_requirement_is_CROSSES(self):
        report = self._report(
            trades=130, wins=87, average_win=16.3237, average_loss=-27.2979
        )
        assert report.crosses_breakeven is True
        assert report.verdict is SignificanceVerdict.CROSSES

    def test_the_two_non_crossing_states_share_a_boolean_and_differ_in_verdict(self):
        """The exact collapse the defect rested on: `crosses_breakeven`
        alone cannot tell these two apart, and they are opposite
        conclusions."""
        below = self._report(trades=1903, wins=505, average_win=118.31, average_loss=-49.23)
        above = self._report(trades=1995, wins=448, average_win=208.46, average_loss=-48.19)

        assert below.crosses_breakeven == above.crosses_breakeven is False
        assert below.verdict is not above.verdict

    def test_verdict_is_None_exactly_when_crosses_breakeven_is(self):
        """An unmeasurable report must render as an explicit absence, never
        as a side -- so the two must agree on `None` or a renderer guarding
        on one and dereferencing the other would crash."""
        unmeasurable = self._report(
            trades=3, wins=3, average_win=10.0, average_loss=None
        )
        assert unmeasurable.crosses_breakeven is None
        assert unmeasurable.verdict is None


class TestTheSurfacesRenderTheDirection:
    """The defect was never in the arithmetic -- `margin_in_standard_errors`
    was `-2.81` and correct all along. It was that no surface read the
    sign, and no test pinned the sentence. Renaming the ambiguous copy key
    broke nothing, which is exactly why it survived."""

    def _below(self):
        return assess_edge(
            trade_count=1903,
            win_count=505,
            observed_win_rate_percent=100.0 * 505 / 1903,
            average_win=118.31,
            average_loss=-49.23,
        )

    def test_the_cli_marks_a_significant_loss_as_a_finding_not_an_ok(self):
        from rtb.reporting.cli import _significance_lines

        lines = _significance_lines(self._below())
        verdict_line = lines[-1]

        assert "[ok]" not in verdict_line, (
            "a loss distinguishable from zero must never carry the ok marker"
        )
        assert "[!]" in verdict_line
        assert "DEBAJO" in verdict_line

    def test_the_cli_never_claims_above_for_a_below_interval(self):
        from rtb.reporting.cli import _significance_lines

        rendered = "\n".join(_significance_lines(self._below()))
        assert "queda por encima del punto de equilibrio" not in rendered

    def test_the_payload_carries_the_verdict_for_the_page_to_branch_on(self):
        from rtb.reporting.payloads import significance_payload

        payload = significance_payload(self._below())
        assert payload["verdict"] == "below"
        # The raw fact travels too, but it is not what a renderer reads.
        assert payload["crosses_breakeven"] is False

    def test_an_unmeasurable_report_sends_no_side_to_the_page(self):
        from rtb.reporting.payloads import significance_payload

        payload = significance_payload(
            assess_edge(
                trade_count=3,
                win_count=3,
                observed_win_rate_percent=100.0,
                average_win=10.0,
                average_loss=None,
            )
        )
        assert payload["verdict"] is None


class TestEveryVerdictKeyExistsInTheRealDictionary:
    """The jsdom suites build their OWN copy dictionaries, so a key
    deleted or misspelled in `copy_es.py` ships `?sig_below_headline` to
    the operator with every test green. That is precisely how the
    original defect survived: renaming the ambiguous key broke nothing.
    """

    def test_all_three_states_resolve_on_every_surface(self):
        from rtb.reporting.copy_es import COPY
        from rtb.reporting.significance import SignificanceVerdict

        missing = [
            key
            for verdict in SignificanceVerdict
            for key in (
                f"cli_sig_{verdict.value}",
                f"sig_flag_{verdict.value}",
                f"sig_{verdict.value}_headline",
                f"sig_{verdict.value}_body",
            )
            if key not in COPY
        ]
        assert not missing, f"copy_es.py has no entry for {missing}"

    def test_the_above_state_is_the_only_one_that_reads_as_ok(self):
        from rtb.reporting.cli import _significance_lines

        above = assess_edge(
            trade_count=1995,
            win_count=448,
            observed_win_rate_percent=100.0 * 448 / 1995,
            average_win=208.46,
            average_loss=-48.19,
        )
        assert above.verdict is SignificanceVerdict.ABOVE
        assert "[ok]" in _significance_lines(above)[-1]


class TestANonFiniteInputFailsClosed:
    """`assess_edge`'s docstring has always promised that a non-finite
    input yields an unmeasurable report. It did not.

    Under IEEE-754 `nan <= -1.0` is False, so a NaN payoff ratio sailed
    past `breakeven_win_rate_percent`'s pole guard and `100.0 / (1.0 +
    nan)` is `nan`. Everything downstream then failed OPEN rather than
    closed: `low <= nan <= high` is False rather than None, so
    `crosses_breakeven` became False, `measurable` stayed True, and
    `verdict` fell through to BELOW -- the panel rendered in the critical
    tier announcing a loss distinguishable from zero, beside a row of
    dashes.
    """

    @pytest.mark.parametrize(
        ("label", "average_win", "average_loss"),
        [
            ("win is NaN", float("nan"), -50.0),
            ("loss is NaN", 20.0, float("nan")),
            ("win is +inf", float("inf"), -50.0),
            ("loss is -inf", 20.0, float("-inf")),
            ("both NaN", float("nan"), float("nan")),
        ],
    )
    def test_it_is_unmeasurable_rather_than_a_confident_loss(
        self, label, average_win, average_loss
    ):
        report = assess_edge(
            trade_count=100,
            win_count=40,
            observed_win_rate_percent=40.0,
            average_win=average_win,
            average_loss=average_loss,
        )
        assert report.payoff_ratio is None, label
        assert report.breakeven_win_rate_percent is None, label
        assert report.margin_percentage_points is None, label
        assert report.crosses_breakeven is None, label
        assert report.verdict is None, label
        assert report.measurable is False, label

    def test_the_panel_declares_an_absence_instead_of_a_verdict(self):
        from rtb.reporting.cli import _significance_lines

        lines = _significance_lines(
            assess_edge(
                trade_count=100,
                win_count=40,
                observed_win_rate_percent=40.0,
                average_win=float("nan"),
                average_loss=-50.0,
            )
        )
        rendered = "\n".join(lines)
        assert "no medible" in rendered
        for claim in ("DEBAJO", "por encima", "[ok]", "[!]"):
            assert claim not in rendered, f"a non-finite input must assert nothing, found {claim!r}"

    def test_a_finite_input_is_completely_unaffected(self):
        """The guard must not cost a real reading. 40% observed against a
        71.43% requirement is a genuine, correctly-signed BELOW."""
        report = assess_edge(
            trade_count=100,
            win_count=40,
            observed_win_rate_percent=40.0,
            average_win=20.0,
            average_loss=-50.0,
        )
        assert report.payoff_ratio == pytest.approx(0.4)
        assert report.breakeven_win_rate_percent == pytest.approx(71.4285714, abs=1e-6)
        assert report.measurable is True
        assert report.verdict is SignificanceVerdict.BELOW
