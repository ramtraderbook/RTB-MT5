"""Is the measured edge distinguishable from zero?

A backtest reports a hit rate and a payoff ratio. Neither says whether the
strategy has an edge, because both are estimates from a finite sample: a
hit rate of 66.9% over 130 trades and a hit rate of 66.9% over 13 trades
are the same number and completely different evidence. Without a stated
sampling error a report that leads with the hit rate MISLEADS BY
OMISSION -- it presents an estimate as a measurement.

This module is the smallest set of quantities that closes that gap, and
every one of them is derivable from what `rtb.reporting.analysis` already
computes:

- the PAYOFF RATIO -- average net win over the magnitude of the average
  net loss;
- the BREAKEVEN HIT RATE that payoff demands, `1 / (1 + payoff)`;
- the MARGIN -- observed hit rate minus that requirement, in percentage
  points. This, not the hit rate, is the edge;
- the STANDARD ERROR of the hit rate, `sqrt(p(1-p)/n)`;
- the margin expressed IN STANDARD ERRORS, and the 95% confidence
  interval of the hit rate.

And the one sentence the operator would otherwise need a calculator for:
**if the interval contains the breakeven rate, the edge is
indistinguishable from zero.**

## Everything is computed on NET, and that is not a detail

`rtb.reporting.models.TradeExtremes` states the reason at length: the
payoff ratio is derived from net results (realised profit plus BOTH
legs' commission and swap), so the breakeven rate it implies has to be
compared against a NET hit rate. `PerformanceSummary.win_rate_percent`
is computed from each closing deal's GROSS profit column, because that
is what an MT5 summary grid publishes. Quoting a net-derived requirement
against a gross-measured achievement compares two bases and shrinks the
very gap this module exists to expose. So the observed rate here is
always `TradeExtremes.net_win_rate_percent`.

## What this module deliberately does NOT claim

It reports a Wald (normal-approximation) interval on a binomial
proportion. That approximation is poor in the tails, so
`normal_approximation_adequate` carries the usual `n*p >= 5 and
n*(1-p) >= 5` check as DATA rather than hiding behind it -- the interval
is still shown, flagged, because refusing to show it would leave the
operator with no interval at all.

It also treats the trades as INDEPENDENT draws, which they are not: a
strategy holding overlapping positions, or one whose entries cluster in
a single regime, has fewer effective observations than it has trades. So
the interval here is, if anything, too NARROW. Stated rather than
silently assumed, and it points the same way as every other convention
in this package: the honest direction to be wrong about an edge is to
understate it.

Nothing here is a hypothesis test and nothing here produces a verdict.
`rtb.reporting` renders measurements; the operator decides.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from rtb.reporting.analysis import breakeven_win_rate_percent, payoff_ratio
from rtb.reporting.models import BacktestAnalysis

__all__ = [
    "CONFIDENCE_LEVEL_PERCENT",
    "NORMAL_APPROXIMATION_MINIMUM_COUNT",
    "SignificanceReport",
    "SignificanceVerdict",
    "Z_95",
    "assess_edge",
    "assess_net_results",
    "significance_of",
]

Z_95 = 1.959963984540054
"""The two-sided 95% normal quantile, to full float precision.

Spelled out rather than written as `1.96` because the rounded constant is
a teaching approximation: at `n = 130` and `p = 0.669` the two differ in
the third decimal of the interval bounds, which is invisible on a page
and is exactly the kind of drift that makes a golden file disagree with a
hand-check for no reachable reason.
"""

CONFIDENCE_LEVEL_PERCENT = 95.0

NORMAL_APPROXIMATION_MINIMUM_COUNT = 5
"""`n*p` and `n*(1-p)` must each reach this for the Wald interval to be
the usual textbook-adequate approximation.

Carried as a NAMED constant and reported as a flag rather than used as a
gate: an inadequate approximation is a caveat on an interval, not a
reason to withhold one. Withholding would leave the reader with a hit
rate and no sampling error at all, which is the failure this whole module
exists to close.
"""


class SignificanceVerdict(StrEnum):
    """Where the confidence interval sits relative to the requirement.

    THREE states, because there are three findings and `crosses_breakeven`
    can only express two. `ABOVE` and `BELOW` are both "the interval does
    not contain the breakeven rate" and they are opposite conclusions:
    one is an edge distinguishable from zero, the other is a LOSS
    distinguishable from zero. Every surface renders a sentence, a flag
    and a colour from this, so the missing third state showed a
    significant loser in green.
    """

    ABOVE = "above"
    """Entirely above the requirement -- an edge, at this sample size."""

    CROSSES = "crosses"
    """Contains the requirement -- indistinguishable from no edge."""

    BELOW = "below"
    """Entirely below the requirement -- a loss, at this sample size."""


@dataclass(frozen=True, slots=True)
class SignificanceReport:
    """The sampling-error reading of one backtest's hit rate.

    Every field is `| None` where the quantity is genuinely not
    measurable, never a substituted zero -- the same discipline
    `rtb.analytics.performance.PerformanceSummary` states and this whole
    package inherits.

    `crosses_breakeven` answers ONE question and carries NO direction:
    does the confidence interval contain the breakeven hit rate? `True`
    means the observed edge is not distinguishable from zero at this
    sample size. It is `None` when either bound is unmeasurable -- which
    is not the same as `False`, and collapsing the two would turn "we
    could not tell" into "the edge is real".

    READ `verdict`, NOT `crosses_breakeven`, WHEN RENDERING. `False`
    means only "the interval does not contain the requirement", and an
    interval can miss it from EITHER side. Both surfaces used to key
    their sentence, their flag and their colour on this boolean alone
    while the copy asserted a side, so a strategy whose interval sat
    entirely BELOW breakeven -- a statistically significant LOSER -- was
    announced as beating it, in green. Measured on a real run: interval
    [24.6%, 28.5%] against a 29.38% requirement, -2.81 standard errors,
    reported as "el intervalo queda por encima del punto de equilibrio".
    """

    trade_count: int
    win_count: int | None
    observed_win_rate_percent: float | None
    payoff_ratio: float | None
    breakeven_win_rate_percent: float | None
    margin_percentage_points: float | None
    standard_error_percentage_points: float | None
    margin_in_standard_errors: float | None
    confidence_low_percent: float | None
    confidence_high_percent: float | None
    confidence_level_percent: float
    normal_approximation_adequate: bool | None
    crosses_breakeven: bool | None

    @property
    def verdict(self) -> SignificanceVerdict | None:
        """The three-state conclusion every surface should render.

        `crosses_breakeven` is direction-free by construction, so a
        renderer branching on it alone has only two sentences available
        for three genuinely different findings. Deriving the third here,
        beside the numbers it comes from, keeps every surface agreeing --
        the CLI block, the backtest page and the comparison page each
        read this rather than re-deriving a sign.

        `None` exactly when `crosses_breakeven` is, so an unmeasurable
        report still renders as an explicit absence and never as a side.
        """
        if self.crosses_breakeven is None or self.margin_percentage_points is None:
            return None
        if self.crosses_breakeven:
            return SignificanceVerdict.CROSSES
        # A zero margin cannot reach here: an interval whose centre sits
        # exactly on the requirement contains it, so `crosses_breakeven`
        # is already True. The comparison is written `> 0` regardless,
        # because BELOW is the safe side to fall to if that ever changes.
        return (
            SignificanceVerdict.ABOVE
            if self.margin_percentage_points > 0
            else SignificanceVerdict.BELOW
        )

    @property
    def measurable(self) -> bool:
        """Whether the interval and the requirement both exist.

        The page renders the whole panel as an explicit absence when this
        is false, rather than drawing a chart of dashes -- an analysis the
        inputs could not support is `None` as a SECTION, which is
        `rtb.reporting.models`' own stated rule.
        """
        return (
            self.breakeven_win_rate_percent is not None
            and self.confidence_low_percent is not None
            and self.confidence_high_percent is not None
        )


def assess_edge(
    *,
    trade_count: int,
    win_count: int | None,
    observed_win_rate_percent: float | None,
    average_win: float | None,
    average_loss: float | None,
) -> SignificanceReport:
    """The sampling-error reading, from already-derived primitives.

    Takes primitives rather than a model for the same reason
    `rtb.analytics.performance` does: the same assessment has to be
    producible from a `BacktestAnalysis`' net-based `TradeExtremes` and
    from a cost-adjusted set of per-trade results that no model type
    exists for. `assess_net_results()` below is the convenience wrapper
    for the second case.

    `observed_win_rate_percent` is supplied rather than derived from
    `win_count / trade_count`, because the two can legitimately differ:
    a zero-net trade is a real trade that did not win, so it belongs in
    the DENOMINATOR and in neither the wins nor the losses -- exactly the
    convention `summarize_performance()` and `_extremes()` already share.
    Deriving the rate here would silently re-decide that.

    A NON-FINITE or out-of-range input yields an unmeasurable report
    rather than raising. This is a decoration on a measurement that has
    already been taken and written; refusing to produce it would cost the
    whole panel, and every field it could not compute renders as an
    explicit dash.
    """
    # BOTH derived quantities are cleaned, not just the supplied rate.
    #
    # `payoff_ratio` and `breakeven_win_rate_percent` guard against None
    # and against the `ratio <= -1.0` pole, but neither rejects a NaN:
    # under IEEE-754 `nan <= -1.0` is False, so a non-finite ratio sails
    # through and `100.0 / (1.0 + nan)` is `nan`. Everything downstream
    # then fails OPEN rather than closed -- `low <= nan <= high` is False
    # rather than None, so `crosses_breakeven` became False, `measurable`
    # stayed True, and `verdict` fell to BELOW. The panel rendered in the
    # critical tier announcing a loss distinguishable from zero, beside a
    # row of dashes. The docstring above has always promised the opposite;
    # this is what makes the promise true.
    # Guarded at the INPUTS, which is what the docstring promises, and not
    # merely at the derived ratio. The two are not the same test:
    # `payoff_ratio(20.0, -inf)` is `20/inf` = `0.0`, perfectly finite, so
    # a ratio-only guard admits it and the report then states that the
    # strategy needs a 100% hit rate -- an arithmetically consistent
    # conclusion drawn from an input that means nothing.
    finite_inputs = all(
        value is None or math.isfinite(value) for value in (average_win, average_loss)
    )
    ratio = payoff_ratio(average_win, average_loss) if finite_inputs else None
    breakeven = _clean_rate(breakeven_win_rate_percent(ratio))

    observed = _clean_rate(observed_win_rate_percent)
    margin = (
        observed - breakeven if observed is not None and breakeven is not None else None
    )
    standard_error = _standard_error_percentage_points(observed, trade_count)

    # A ZERO STANDARD ERROR IS NOT A CERTAIN ANSWER. It arises when every
    # trade won or every trade lost, and the Wald interval there collapses
    # to a single point -- the textbook failure of this approximation, and
    # a report of "the hit rate is 100%, interval [100%, 100%]" is a claim
    # no sample of any size supports. Reported as unmeasurable, which is
    # what it is.
    usable_error = standard_error if standard_error and standard_error > 0.0 else None

    margin_in_errors = (
        margin / usable_error if margin is not None and usable_error is not None else None
    )
    low, high = _confidence_interval(observed, usable_error)
    crosses = (
        (low <= breakeven <= high)
        if low is not None and high is not None and breakeven is not None
        else None
    )

    return SignificanceReport(
        trade_count=trade_count,
        win_count=win_count,
        observed_win_rate_percent=observed,
        payoff_ratio=ratio,
        breakeven_win_rate_percent=breakeven,
        margin_percentage_points=margin,
        standard_error_percentage_points=standard_error,
        margin_in_standard_errors=margin_in_errors,
        confidence_low_percent=low,
        confidence_high_percent=high,
        confidence_level_percent=CONFIDENCE_LEVEL_PERCENT,
        normal_approximation_adequate=_approximation_adequate(
            observed, trade_count, win_count=win_count
        ),
        crosses_breakeven=crosses,
    )


def assess_net_results(results: Sequence[float]) -> SignificanceReport:
    """The same reading, computed directly from a sequence of per-trade
    NET results.

    The entry point for anything that holds trade results and no summary
    -- chiefly `rtb.reporting.costs`, which needs the assessment of a
    cost-adjusted result set that was never summarised by
    `rtb.tester.performance`.

    The win/loss/scratch convention is the one `_extremes()` and
    `summarize_performance()` share, restated here because it is the one
    thing a second implementation could plausibly get different: a result
    of exactly zero counts as a trade, counts as neither a win nor a
    loss, and stays in the hit-rate denominator.
    """
    values = [float(value) for value in results]
    finite = [value for value in values if math.isfinite(value)]
    if len(finite) != len(values):
        # A non-finite per-trade result can only come from a defect
        # upstream; assessing the remainder would silently answer a
        # different question than the one asked.
        return _unmeasurable(len(values))
    wins = [value for value in finite if value > 0.0]
    losses = [value for value in finite if value < 0.0]
    return assess_edge(
        trade_count=len(finite),
        win_count=len(wins),
        observed_win_rate_percent=(100.0 * len(wins) / len(finite)) if finite else None,
        average_win=(math.fsum(wins) / len(wins)) if wins else None,
        average_loss=(math.fsum(losses) / len(losses)) if losses else None,
    )


def significance_of(analysis: BacktestAnalysis) -> SignificanceReport:
    """The sampling-error reading of one analysed backtest.

    THE SINGLE ENTRY POINT for every surface that renders this -- the
    terminal block, the backtest page, both sides of the comparison page.
    Written once because the alternative is four call sites each passing
    five arguments, which is four chances to pass the summary's GROSS hit
    rate where the net one belongs. That substitution is not
    hypothetical: it is the exact confusion `TradeExtremes` exists to
    document, and on the reference run it moves the measured hit rate by
    a full point in the flattering direction.

    Every input is READ from `analysis.extremes`, which is the authority
    for the net-based figures, so nothing is recomputed here. The only
    quantity this function derives is the win COUNT, which
    `TradeExtremes` records as a rate rather than a count, and it derives
    it by the same rule `_extremes()` used -- strictly above zero.
    """
    extremes = analysis.extremes
    return assess_edge(
        trade_count=len(analysis.trades),
        win_count=sum(1 for trade in analysis.trades if trade.net > 0.0),
        observed_win_rate_percent=extremes.net_win_rate_percent,
        average_win=extremes.average_net_win,
        average_loss=extremes.average_net_loss,
    )


def _unmeasurable(trade_count: int) -> SignificanceReport:
    return SignificanceReport(
        trade_count=trade_count,
        win_count=None,
        observed_win_rate_percent=None,
        payoff_ratio=None,
        breakeven_win_rate_percent=None,
        margin_percentage_points=None,
        standard_error_percentage_points=None,
        margin_in_standard_errors=None,
        confidence_low_percent=None,
        confidence_high_percent=None,
        confidence_level_percent=CONFIDENCE_LEVEL_PERCENT,
        normal_approximation_adequate=None,
        crosses_breakeven=None,
    )


def _clean_rate(value: float | None) -> float | None:
    """A hit rate in `[0, 100]`, or `None`.

    Out-of-range is refused rather than clamped: a rate above 100 means
    the caller computed it wrongly, and clamping would produce a
    plausible interval around a fabricated centre.
    """
    if value is None or not math.isfinite(value):
        return None
    if value < 0.0 or value > 100.0:
        return None
    return value


def _standard_error_percentage_points(
    observed_win_rate_percent: float | None, trade_count: int
) -> float | None:
    """`sqrt(p(1-p)/n)`, expressed in PERCENTAGE POINTS.

    The unit is the reason this is a named function rather than an inline
    expression: `p` is a fraction inside the square root and the result is
    reported beside a rate written as `66.92`, so the conversion has to
    happen in exactly one place. Mixing the two scales yields a standard
    error a hundred times too small, which does not look wrong on a page
    -- it looks like an extremely significant result.
    """
    if observed_win_rate_percent is None or trade_count < 1:
        return None
    proportion = observed_win_rate_percent / 100.0
    variance = proportion * (1.0 - proportion) / trade_count
    if variance < 0.0 or not math.isfinite(variance):
        return None
    return 100.0 * math.sqrt(variance)


def _confidence_interval(
    observed_win_rate_percent: float | None, standard_error: float | None
) -> tuple[float | None, float | None]:
    """The two-sided 95% Wald interval, CLAMPED to `[0, 100]`.

    Clamped because the quantity is a rate and cannot lie outside that
    range, so an unclamped bound of `102.4` would read as a defect rather
    than as the approximation straining. That the approximation IS
    straining is reported separately and explicitly, by
    `normal_approximation_adequate` -- carried as its own flag precisely
    so the clamp cannot be the only evidence of it.
    """
    if observed_win_rate_percent is None or standard_error is None:
        return None, None
    half_width = Z_95 * standard_error
    low = max(0.0, observed_win_rate_percent - half_width)
    high = min(100.0, observed_win_rate_percent + half_width)
    return low, high


def _approximation_adequate(
    observed_win_rate_percent: float | None,
    trade_count: int,
    *,
    win_count: int | None,
) -> bool | None:
    if observed_win_rate_percent is None or trade_count < 1:
        return None
    if win_count is not None:
        if not 0 <= win_count <= trade_count:
            return None
        successes = win_count
        failures = trade_count - win_count
    else:
        successes = trade_count * observed_win_rate_percent / 100.0
        failures = trade_count - successes
    return (
        successes >= NORMAL_APPROXIMATION_MINIMUM_COUNT
        and failures >= NORMAL_APPROXIMATION_MINIMUM_COUNT
    )
