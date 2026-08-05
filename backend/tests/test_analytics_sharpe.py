"""Tests for `rtb.analytics.sharpe`.

Nothing in this codebase computed a Sharpe ratio before this module, so
there is no prior implementation to differential-test against -- the
same situation `test_analytics_performance.py` documents for
`return_to_max_drawdown()`/`max_stagnation_days()`, and the same remedy:
`TestHandComputedVerification` below carries values derived on paper from
a five-element series, asserted against what the code returns.

The hand computation is written out in that class's docstring rather than
left as bare literals, because a magic number in a test only proves the
code has not CHANGED, never that it was right to begin with.
"""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError

import pytest

from rtb.analytics.sharpe import (
    EULER_MASCHERONI,
    SharpeAssessment,
    deflated_sharpe_ratio,
    expected_maximum_sharpe,
    probabilistic_sharpe_ratio,
    sample_moments,
    sharpe_ratio,
)

HAND_SERIES = [1.0, -0.5, 2.0, 0.5, -1.0]
"""The series every figure in `TestHandComputedVerification` derives
from. Five elements, chosen so every intermediate quantity can be
computed by hand without a calculator's help beyond square roots."""


class TestHandComputedVerification:
    """Independent arithmetic check on `HAND_SERIES = [1, -0.5, 2, 0.5, -1]`.

    mean = 2.0 / 5 = 0.4
    deviations = 0.6, -0.9, 1.6, 0.1, -1.4; squares sum to 5.70
    sample variance (ddof=1) = 5.70 / 4 = 1.425; stdev = 1.1937336
    SHARPE = 0.4 / 1.1937336 = 0.3350831

    population stdev = sqrt(5.70 / 5) = sqrt(1.14) = 1.0677078
    z = 0.561947, -0.842921, 1.498538, 0.093658, -1.311221
    sum z^3 = 0.690148 -> SKEW = 0.1380230
    sum z^4 = 8.603414 -> KURTOSIS = 1.7206832 (non-excess)

    PSR against zero:
      variance term = 1 - 0.1380230*0.3350831
                        + (1.7206832 - 1)/4 * 0.3350831^2
                    = 1 - 0.0462516 + 0.0202288 = 0.9739772
      statistic = 0.3350831 * sqrt(4) / sqrt(0.9739772) = 0.6790503
      UNDEFLATED = Phi(0.6790503) = 0.7514497

    Selection bar at trial_count = 5, dispersion = sqrt(1/4) = 0.5:
      Z(1 - 1/5)       = Z(0.8)       = 0.8416212
      Z(1 - 1/(5e))    = Z(0.9264238) = 1.4496612
      E[max] = 0.5 * (0.4227843*0.8416212 + 0.5772157*1.4496612)
             = 0.5 * 1.1925940 = 0.5962970

    DSR:
      statistic = (0.3350831 - 0.5962970) * 2 / 0.9869028 = -0.5293800
      DEFLATED  = Phi(-0.5293800) = 0.2982779
    """

    def test_the_sharpe_ratio_matches_the_hand_computation(self) -> None:
        assert sharpe_ratio(HAND_SERIES) == pytest.approx(0.3350831, abs=1e-6)

    def test_the_moments_match_the_hand_computation(self) -> None:
        moments = sample_moments(HAND_SERIES)
        assert moments is not None
        skewness, kurtosis = moments
        assert skewness == pytest.approx(0.1380230, abs=1e-6)
        assert kurtosis == pytest.approx(1.7206832, abs=1e-6)

    def test_the_undeflated_psr_matches_the_hand_computation(self) -> None:
        assert probabilistic_sharpe_ratio(
            observed=0.3350831,
            benchmark=0.0,
            sample_size=5,
            skewness=0.1380230,
            kurtosis=1.7206832,
        ) == pytest.approx(0.7514497, abs=1e-6)

    def test_the_selection_bar_matches_the_hand_computation(self) -> None:
        assert expected_maximum_sharpe(
            trial_count=5, sharpe_dispersion=0.5
        ) == pytest.approx(0.5962970, abs=1e-6)

    def test_the_whole_assessment_matches_the_hand_computation(self) -> None:
        assessment = deflated_sharpe_ratio(HAND_SERIES, trial_count=5)
        assert assessment.observed == pytest.approx(0.3350831, abs=1e-6)
        assert assessment.undeflated == pytest.approx(0.7514497, abs=1e-6)
        assert assessment.selection_bar == pytest.approx(0.5962970, abs=1e-6)
        assert assessment.deflated == pytest.approx(0.2982779, abs=1e-6)

    def test_the_search_is_what_turns_a_pass_into_a_fail(self) -> None:
        """The whole point, on one series: read once, this run looks
        like 75% confidence; read as the fifth search of the same
        family, it is 30% and does not clear the bar luck alone
        explains."""
        assessment = deflated_sharpe_ratio(HAND_SERIES, trial_count=5)
        assert assessment.undeflated is not None and assessment.undeflated > 0.75
        assert assessment.deflated is not None and assessment.deflated < 0.30
        assert assessment.clears_selection_bar is False


class TestSharpeRatio:
    def test_zero_dispersion_is_none_rather_than_infinity(self) -> None:
        """Every trade returning the same amount divides by zero. `inf`
        would sort such a run above every real candidate in any
        ranking."""
        assert sharpe_ratio([2.0, 2.0, 2.0]) is None

    def test_a_single_observation_is_none(self) -> None:
        assert sharpe_ratio([1.0]) is None

    def test_an_empty_series_is_none(self) -> None:
        assert sharpe_ratio([]) is None

    def test_a_non_finite_member_refuses_the_whole_sample(self) -> None:
        """Not dropped -- an `inf` in a return series means the upstream
        measurement is broken, not that one trade went unusually well."""
        assert sharpe_ratio([1.0, 2.0, math.inf]) is None
        assert sharpe_ratio([1.0, 2.0, math.nan]) is None

    def test_a_losing_series_gives_a_negative_ratio(self) -> None:
        ratio = sharpe_ratio([-1.0, -2.0, -1.5, -0.5])
        assert ratio is not None and ratio < 0.0

    def test_scaling_every_return_leaves_the_ratio_unchanged(self) -> None:
        """The Sharpe is scale-free: doubling every trade's P&L doubles
        both the mean and the dispersion."""
        base = sharpe_ratio(HAND_SERIES)
        scaled = sharpe_ratio([value * 7.5 for value in HAND_SERIES])
        assert base is not None and scaled is not None
        assert base == pytest.approx(scaled, abs=1e-12)


class TestSampleMoments:
    def test_kurtosis_is_non_excess(self) -> None:
        """`probabilistic_sharpe_ratio()` consumes `(kurtosis - 1)/4` and
        is written for the NON-EXCESS convention; feeding it an excess
        kurtosis shifts the variance term by `3/4 * SR**2` silently.

        The vector's exact non-excess kurtosis is 2.25 -- computed, not
        approximated: `mean(z**4) = (36/9) / (12/9)**2 = 2.25`. An
        earlier version of this test asserted it 'lands near 3.0' with a
        loose tolerance, which is a rationale the fixture does not
        support. What the assertion actually needs to discriminate is
        the CONVENTION, and 2.25 versus the excess reading of -0.75 does
        that decisively."""
        normalish = [-2.0, -1.0, -1.0, 0.0, 0.0, 0.0, 1.0, 1.0, 2.0]
        moments = sample_moments(normalish)
        assert moments is not None
        assert moments[1] == pytest.approx(2.25, abs=1e-12)
        assert moments[1] != pytest.approx(2.25 - 3.0, abs=1e-12)

    def test_a_symmetric_sample_has_zero_skew(self) -> None:
        moments = sample_moments([-2.0, -1.0, 1.0, 2.0])
        assert moments is not None
        assert moments[0] == pytest.approx(0.0, abs=1e-12)

    def test_degenerate_samples_refuse(self) -> None:
        assert sample_moments([1.0]) is None
        assert sample_moments([3.0, 3.0]) is None
        assert sample_moments([1.0, math.nan]) is None


class TestProbabilisticSharpeRatio:
    def test_a_non_positive_variance_term_is_none_not_a_number(self) -> None:
        """Strong negative skew with a large Sharpe drives
        `1 - skew*SR + (kurt-1)/4*SR**2` to zero or below. Returning a
        number there means a square root of a negative or a division by
        zero reported as certainty."""
        assert (
            probabilistic_sharpe_ratio(
                observed=3.0,
                benchmark=0.0,
                sample_size=50,
                skewness=1.0,
                kurtosis=1.0,
            )
            is None
        )

    def test_a_sample_below_two_is_none(self) -> None:
        assert (
            probabilistic_sharpe_ratio(
                observed=1.0, benchmark=0.0, sample_size=1, skewness=0.0, kurtosis=3.0
            )
            is None
        )

    def test_observing_exactly_the_benchmark_is_a_coin_flip(self) -> None:
        assert probabilistic_sharpe_ratio(
            observed=0.4, benchmark=0.4, sample_size=30, skewness=0.0, kurtosis=3.0
        ) == pytest.approx(0.5, abs=1e-12)

    def test_more_observations_raise_confidence_in_the_same_estimate(self) -> None:
        """The identical point estimate is stronger evidence over 200
        trades than over 20 -- the reason a hit rate or a Sharpe quoted
        without its sample size is not a measurement."""
        few = probabilistic_sharpe_ratio(
            observed=0.2, benchmark=0.0, sample_size=20, skewness=0.0, kurtosis=3.0
        )
        many = probabilistic_sharpe_ratio(
            observed=0.2, benchmark=0.0, sample_size=200, skewness=0.0, kurtosis=3.0
        )
        assert few is not None and many is not None
        assert many > few

    def test_negative_skew_costs_confidence(self) -> None:
        """Many small wins and rare large losses make the same Sharpe
        less trustworthy, and the formula charges for it."""
        symmetric = probabilistic_sharpe_ratio(
            observed=0.3, benchmark=0.0, sample_size=100, skewness=0.0, kurtosis=3.0
        )
        skewed = probabilistic_sharpe_ratio(
            observed=0.3, benchmark=0.0, sample_size=100, skewness=-1.5, kurtosis=3.0
        )
        assert symmetric is not None and skewed is not None
        assert skewed < symmetric


class TestExpectedMaximumSharpe:
    def test_one_trial_is_exactly_zero(self) -> None:
        """`Z(1 - 1/1)` is `Z(0)`, negative infinity -- but zero is also
        the CORRECT answer: with a single trial there is no selection,
        so a lucky search's expected best is the population mean."""
        assert expected_maximum_sharpe(trial_count=1, sharpe_dispersion=0.5) == 0.0

    def test_the_bar_rises_with_the_number_of_looks(self) -> None:
        """The property the whole attempt memory exists to feed: a best
        result is a maximum over a sample, and a maximum rises with the
        number of draws whether or not any edge exists."""
        bars = [
            expected_maximum_sharpe(trial_count=n, sharpe_dispersion=0.5)
            for n in (2, 5, 20, 100)
        ]
        assert all(bar is not None for bar in bars)
        # STRICT. A non-strict `bars == sorted(bars)` is passed by an
        # implementation that returns a constant bar for every trial
        # count -- which is exactly the regression that would silently
        # vacate the whole feature while leaving the test green.
        assert all(earlier < later for earlier, later in zip(bars, bars[1:], strict=False))

    def test_zero_dispersion_leaves_no_luck_to_harvest(self) -> None:
        assert expected_maximum_sharpe(trial_count=50, sharpe_dispersion=0.0) == 0.0

    def test_an_empty_search_has_no_maximum(self) -> None:
        assert expected_maximum_sharpe(trial_count=0, sharpe_dispersion=0.5) is None

    def test_a_negative_dispersion_is_refused(self) -> None:
        assert expected_maximum_sharpe(trial_count=5, sharpe_dispersion=-0.1) is None

    def test_an_absurd_trial_count_returns_none_rather_than_raising(self) -> None:
        """Past roughly 3.3e15, `1 - 1/(N*e)` rounds to exactly 1.0 and
        `NormalDist.inv_cdf(1.0)` raises `StatisticsError` -- which is
        neither `None` nor a value, and would break
        `deflated_sharpe_ratio()`'s 'never raises' contract. Unreachable
        from a row count, but both functions are public API."""
        assert expected_maximum_sharpe(trial_count=10**18, sharpe_dispersion=0.5) is None
        assessment = deflated_sharpe_ratio(HAND_SERIES, trial_count=10**18)
        assert assessment.selection_bar is None
        assert assessment.deflated is None

    def test_the_euler_mascheroni_constant_is_the_documented_value(self) -> None:
        assert EULER_MASCHERONI == pytest.approx(0.5772156649, abs=1e-10)


class TestDeflatedSharpeRatio:
    def test_a_degenerate_sample_returns_a_fully_none_assessment(self) -> None:
        """Never raises. Every field the sample cannot support is `None`,
        and `sample_size` still reports how many observations arrived so
        a reader can see why."""
        assessment = deflated_sharpe_ratio([5.0, 5.0, 5.0], trial_count=3)
        assert isinstance(assessment, SharpeAssessment)
        assert assessment.observed is None
        assert assessment.deflated is None
        assert assessment.undeflated is None
        assert assessment.selection_bar is None
        assert assessment.sample_size == 3
        assert assessment.trial_count == 3

    def test_clears_selection_bar_is_none_when_either_side_is_missing(self) -> None:
        """Three-way, mirroring `rtb.reporting.criteria`'s own `passed`:
        an uncomputable statistic is not a failed one."""
        assessment = deflated_sharpe_ratio([5.0, 5.0], trial_count=2)
        assert assessment.clears_selection_bar is None

    def test_more_prior_trials_only_ever_lower_the_deflated_figure(self) -> None:
        """Monotone in the search count, which is what makes the trial
        counter worth protecting: under-reporting it can only flatter."""
        series = [1.2, -0.4, 0.9, 1.5, -0.8, 2.0, 0.3, -0.2, 1.1, 0.6]
        deflated = []
        for trials in (1, 2, 10, 50):
            assessment = deflated_sharpe_ratio(series, trial_count=trials)
            assert assessment.deflated is not None
            deflated.append(assessment.deflated)
        # STRICT, for the same reason as the selection-bar ordering above.
        assert all(
            earlier > later for earlier, later in zip(deflated, deflated[1:], strict=False)
        )

    def test_a_single_trial_deflates_to_the_undeflated_figure(self) -> None:
        """At `trial_count = 1` the selection bar is exactly zero, so the
        deflated and undeflated figures must coincide -- there is no
        search to charge for."""
        series = [1.2, -0.4, 0.9, 1.5, -0.8, 2.0]
        assessment = deflated_sharpe_ratio(series, trial_count=1)
        assert assessment.selection_bar == 0.0
        assert assessment.deflated == pytest.approx(assessment.undeflated)

    def test_the_trial_count_is_carried_on_the_result(self) -> None:
        """`deflated = 0.71` is a different claim after 2 searches than
        after 40, and a reader handed only the number cannot tell."""
        assert deflated_sharpe_ratio(HAND_SERIES, trial_count=17).trial_count == 17

    def test_a_zero_trial_count_leaves_the_deflated_figure_unavailable(self) -> None:
        """`expected_maximum_sharpe()` refuses an empty search, and the
        refusal propagates rather than silently becoming a zero bar --
        which would report the undeflated figure as if it were
        corrected."""
        assessment = deflated_sharpe_ratio(HAND_SERIES, trial_count=0)
        assert assessment.selection_bar is None
        assert assessment.deflated is None
        assert assessment.undeflated is not None

    def test_the_assessment_is_frozen(self) -> None:
        assessment = deflated_sharpe_ratio(HAND_SERIES, trial_count=3)
        with pytest.raises(FrozenInstanceError):
            assessment.observed = 1.0  # type: ignore[misc]
