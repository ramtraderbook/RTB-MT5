"""Sharpe-family statistics, including the multiple-testing correction
(change `strategy-attempt-memory`).

WHY THIS EXISTS. Every other metric this project reports answers "how did
this run do". None of them answer "how impressed should I be, given how
many times we looked". A best result is a MAXIMUM over a sample, and a
maximum rises with the number of draws whether or not any edge exists --
so a research factory that searches many strategy families and reports
only the winner's numbers overstates its own findings by construction.

`rtb.reporting.significance` already answers the sibling question for the
HIT RATE (is the observed win rate distinguishable from breakeven, given
the sample size). This module answers it for the RETURN SERIES, and adds
the axis that one does not have: the SEARCH itself.

WHAT IS DELIBERATELY ABSENT, AND WHY IT MATTERS. The canonical Deflated
Sharpe Ratio (Bailey & Lopez de Prado, 2014) estimates the cross-trial
Sharpe dispersion from the OBSERVED Sharpe of every trial in the search.
This module cannot do that and must not: the attempt memory
(`rtb.storage.attempt_memory`) retains a trial COUNT and never a trial
RESULT, precisely so that past measurements can never steer the next
search. Retaining every prior trial's Sharpe in order to deflate the
current one would reintroduce exactly the leak that design exists to
prevent.

So `expected_maximum_sharpe()` takes the dispersion as an argument and
`deflated_sharpe_ratio()` supplies the NULL-model estimate
`sqrt(1 / (n - 1))`, the small-sample form of the Sharpe estimator's
standard error at `SR = 0` under i.i.d. returns (the asymptotic form is
`sqrt(1 / n)`; the `n - 1` variant is used for consistency with the
`sqrt(n - 1)` scaling inside the PSR itself).

THE NET DIRECTION OF THE ERROR IS NOT ESTABLISHED, and an earlier draft
of this docstring claimed it was -- asserting the approximation
"under-corrects rather than manufacturing a harsh-looking threshold".
That was an unsupported claim about a statistic the operator is meant to
trust, so it is replaced by the three known effects and their signs:

- **Over-corrects when the current run is short and the prior trials
  were long.** The dispersion is computed from the CURRENT sample's
  size, standing in for the spread of the PRIOR trials' Sharpe
  estimates, which have their own sample sizes. Six trades now against
  five prior runs of five hundred puts the bar an order of magnitude
  too high.
- **Over-corrects on abandoned work.** `prior_trial_count` counts
  registered designs, and a design drafted and never measured counts as
  a search.
- **Grids are now counted, and that TRADED one bias for another.** A
  design's optimization pass sweeps a cross-product and the run being
  assessed is normally the MAXIMUM over that grid; the pass once
  contributed 1 regardless, which understated the search by the grid
  size. `rtb.storage.attempt_memory` now supplies the configuration
  count, so that understatement is gone -- and a new OVER-correction
  takes its place, disclosed here rather than quietly banked as a win.
  `expected_maximum_sharpe()` below models `trial_count` INDEPENDENT
  draws. Neighbouring cells of one grid are not independent: they
  re-measure the same price series under near-identical parameters, so
  a 1400-cell sweep is worth far fewer than 1400 independent looks. The
  bar therefore now sits too HIGH for a wide grid, where it used to sit
  too low.
- **The run being assessed still contributes 1** even when it is itself
  a grid's selected point, because at report time its own pass is not
  yet recorded. That one flatters.

Three effects of mixed sign, so the result is an INDICATOR that the
search has a cost, not a calibrated p-value. Report it beside the
undeflated figure and the trial count, never alone, and never as though
it settled anything.

EVERY FUNCTION HERE IS PURE. No clock, no randomness, no I/O, no `rtb`
import outside this package's own errors. Sequences of `float` in,
scalars out. Degenerate input yields `None`, never a fabricated number
and never `inf` -- the same contract `rtb.analytics.performance` already
holds for `return_to_max_drawdown()` and `max_stagnation_days()`.

NOT ANNUALIZED, on purpose. A Sharpe expressed per unit time requires a
periodicity this package cannot know: `summarize_performance()` is handed
a closing-profit series whose spacing is whatever the strategy traded at,
and a trend follower holding for months sits in the same series shape as
a scalper. Everything here is PER TRADE. A per-trade Sharpe is not
comparable to the annualized figures quoted in the literature, so the
reporting layer must say "per trade" wherever it prints one.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "EULER_MASCHERONI",
    "SharpeAssessment",
    "deflated_sharpe_ratio",
    "expected_maximum_sharpe",
    "probabilistic_sharpe_ratio",
    "sample_moments",
    "sharpe_ratio",
]

EULER_MASCHERONI = 0.5772156649015329
"""Euler-Mascheroni constant, the `gamma` in the expected-maximum
order-statistic approximation below. Spelled out as a literal because
`math` does not expose it."""

_NORMAL = statistics.NormalDist()


def _finite_sample(returns: Sequence[float]) -> list[float] | None:
    """Return `returns` as a list of floats, or `None` if the sample
    cannot support any statistic here: fewer than two observations, or
    any non-finite member.

    Two is the floor rather than one because every statistic in this
    module divides by a dispersion, and a one-element sample has none.
    A non-finite member refuses the WHOLE sample rather than being
    dropped: silently discarding an `inf` would report a statistic over
    a sample the caller did not supply, and an `inf` in a return series
    means the upstream measurement is broken, not that one trade was
    unusually good."""
    if len(returns) < 2:
        return None
    sample = [float(value) for value in returns]
    if not all(math.isfinite(value) for value in sample):
        return None
    return sample


def sharpe_ratio(returns: Sequence[float]) -> float | None:
    """Per-observation Sharpe ratio of `returns`: the sample mean divided
    by the sample standard deviation (`ddof=1`).

    `None` -- never `inf`, never `0.0` standing in for "undefined" --
    when the sample has fewer than two observations, holds a non-finite
    value, or has zero dispersion. The zero-dispersion case is the one
    worth naming: a strategy whose every trade returned exactly the same
    amount has an infinite Sharpe under the formula and no edge estimate
    worth reporting, so it is refused rather than rendered as a
    spectacular number.

    No risk-free rate is subtracted. These are per-trade P&L observations
    from a backtest, not periodic portfolio returns, so there is no
    financing leg to net out and pretending otherwise would need a
    periodicity this package does not have (see the module docstring)."""
    sample = _finite_sample(returns)
    if sample is None:
        return None
    dispersion = statistics.stdev(sample)
    if dispersion <= 0.0 or not math.isfinite(dispersion):
        return None
    ratio = statistics.fmean(sample) / dispersion
    return ratio if math.isfinite(ratio) else None


def sample_moments(returns: Sequence[float]) -> tuple[float, float] | None:
    """`(skewness, kurtosis)` of `returns` as raw standardized moments --
    `skewness = mean(z**3)`, `kurtosis = mean(z**4)` where `z` is the
    POPULATION-standardized deviation (`ddof=0`).

    Kurtosis is NON-EXCESS: a normal sample gives ~3.0, not ~0.0. That
    convention is load-bearing rather than cosmetic, because
    `probabilistic_sharpe_ratio()` below consumes it in the term
    `(kurtosis - 1) / 4`, which is written for the non-excess
    convention; feeding it an excess kurtosis silently shifts the
    variance term by `3/4 * SR**2` and produces a confident wrong
    number.

    Population standardization (`ddof=0`) pairs with the moment
    definitions, while `sharpe_ratio()` above uses the sample
    (`ddof=1`) dispersion. The mixture is deliberate and matches the
    PSR literature, where the Sharpe is the ordinary sample estimate and
    the shape corrections are raw moments.

    The two conventions differ by `((n-1)/n)**(k/2)`, and an earlier
    draft of this paragraph called that factor negligible without
    qualification. It is not, at small `n`: for skewness (`k=3`) at
    `n=5` -- the size of this module's own worked example -- the factor
    is `0.716`, a 28% difference. It falls below 1% only past roughly
    `n=150`. Real backtest series are usually in that range, but a
    caller assessing a handful of trades should read the moments as
    convention-dependent rather than exact.

    `None` under the same refusal conditions as `sharpe_ratio()`."""
    sample = _finite_sample(returns)
    if sample is None:
        return None
    mean = statistics.fmean(sample)
    dispersion = statistics.pstdev(sample)
    if dispersion <= 0.0 or not math.isfinite(dispersion):
        return None
    standardized = [(value - mean) / dispersion for value in sample]
    skewness = statistics.fmean([z**3 for z in standardized])
    kurtosis = statistics.fmean([z**4 for z in standardized])
    if not (math.isfinite(skewness) and math.isfinite(kurtosis)):
        return None
    return skewness, kurtosis


def probabilistic_sharpe_ratio(
    *,
    observed: float,
    benchmark: float,
    sample_size: int,
    skewness: float,
    kurtosis: float,
) -> float | None:
    """The Probabilistic Sharpe Ratio: the probability that the TRUE
    Sharpe exceeds `benchmark`, given an `observed` estimate over
    `sample_size` observations whose distribution has the supplied
    `skewness` and non-excess `kurtosis`.

        PSR = Phi( (observed - benchmark) * sqrt(n - 1)
                   / sqrt(1 - skew*observed + (kurt - 1)/4 * observed**2) )

    A value in `[0, 1]`. `0.95` is the conventional bar; below it, the
    estimate is not distinguishable from the benchmark at that
    confidence.

    The interval is CLOSED, not open: `statistics.NormalDist().cdf()`
    underflows to exactly `0.0` (and saturates at `1.0`) once the
    statistic passes roughly +/- 38, which a healthy Sharpe over a few
    thousand trades reaches. A returned `0.0` there is floating-point
    underflow, not measured certainty -- worth knowing in a module that
    otherwise leans hard on the difference between a refusal (`None`)
    and a number.

    Two refusals, both returning `None` rather than a number:

    - `sample_size < 2` -- there is no `sqrt(n - 1)` to scale by.
    - a non-positive variance term. Fat tails and strong negative skew
      can drive `1 - skew*SR + (kurt-1)/4 * SR**2` to zero or below, at
      which point the statistic is undefined. Returning a number there
      would mean taking the square root of a negative, or dividing by
      zero and reporting the resulting `inf` as certainty -- the exact
      shape of error this module exists to avoid. The caller is told the
      statistic could not be computed, and says so.

    The shape corrections are why this is not a plain t-test: a strategy
    whose equity curve is made of many small wins and rare large losses
    (negative skew, high kurtosis) has a LESS trustworthy Sharpe than a
    normally-distributed one with the same point estimate, and this
    formula charges it for that."""
    if sample_size < 2:
        return None
    variance_term = 1.0 - skewness * observed + (kurtosis - 1.0) / 4.0 * observed**2
    if not math.isfinite(variance_term) or variance_term <= 0.0:
        return None
    statistic = (observed - benchmark) * math.sqrt(sample_size - 1) / math.sqrt(variance_term)
    if not math.isfinite(statistic):
        return None
    return _NORMAL.cdf(statistic)


def expected_maximum_sharpe(*, trial_count: int, sharpe_dispersion: float) -> float | None:
    """The Sharpe a PURELY LUCKY search would be expected to produce as
    its best result, after `trial_count` independent trials drawn from a
    zero-edge population whose Sharpe estimates have standard deviation
    `sharpe_dispersion`.

        E[max SR] ~= dispersion * ( (1 - gamma) * Z(1 - 1/N)
                                    + gamma * Z(1 - 1/(N*e)) )

    with `gamma` the Euler-Mascheroni constant and `Z` the inverse
    standard normal CDF. This is the standard order-statistic
    approximation to the expected maximum of `N` i.i.d. standard normals,
    scaled by the dispersion.

    THIS IS THE WHOLE POINT OF THE ATTEMPT MEMORY. It is the one place
    where "how many times did we look" changes a number.

    `trial_count` is a plain argument and this module validates nothing
    about where it came from -- it imports nothing from `rtb` at all.

    The integrity argument that used to sit here described a COUNT over
    append-only `strategy_designs` rows, and no longer describes what is
    passed: `rtb.storage.attempt_memory` now supplies a configuration
    SUM, a product over the write-once robustness config's axes times
    `candidates.optimization_passes` -- a column the optimization gate
    UPDATEs. The append-only argument does not transfer to it. What
    survives is weaker and worth stating plainly: the axes come from a
    write-once row, and the pass count is written only by the gate, so
    the sum is not something a caller can retune -- but it is not
    delete-proof in the way a row count was.

    That is narrower than "cannot be under-reported", which an earlier
    draft of this paragraph claimed and which is false twice over: a
    design may be drafted with a NULL fingerprint and never enter the
    count (`attempt_memory`'s own docstring says so), and any caller may
    pass any integer here. The protection is against silent drift in the
    stored history, not against a caller who wants a friendlier answer.

    `trial_count == 1` returns `0.0` exactly, not a formula evaluation:
    at `N = 1` the term `Z(1 - 1/N)` is `Z(0)`, which is negative
    infinity. The special case is also the CORRECT answer rather than a
    numerical dodge -- with a single trial there is no selection at all,
    so a lucky search's expected best is the population mean, zero.

    `None` for `trial_count < 1` (there is no maximum over an empty
    search), a non-finite/negative `sharpe_dispersion`, or a
    `trial_count` so large that `1 - 1/(N*e)` rounds to exactly `1.0` in
    IEEE-754 (past roughly `3.3e15`), where `inv_cdf` would raise
    `StatisticsError`. That last guard is unreachable from
    `rtb.storage.attempt_memory`'s row count, but both functions are
    public API and the docstring promises `None` for every input this
    cannot answer -- a raise would break `deflated_sharpe_ratio()`'s own
    "never raises" contract.

    A dispersion of exactly zero is legitimate and returns `0.0`: no
    dispersion means no luck to harvest."""
    if trial_count < 1:
        return None
    if not math.isfinite(sharpe_dispersion) or sharpe_dispersion < 0.0:
        return None
    if trial_count == 1:
        return 0.0
    upper_probability = 1.0 - 1.0 / trial_count
    lower_probability = 1.0 - 1.0 / (trial_count * math.e)
    if upper_probability >= 1.0 or lower_probability >= 1.0:
        return None
    upper = _NORMAL.inv_cdf(upper_probability)
    lower = _NORMAL.inv_cdf(lower_probability)
    expected = sharpe_dispersion * ((1.0 - EULER_MASCHERONI) * upper + EULER_MASCHERONI * lower)
    return expected if math.isfinite(expected) else None


@dataclass(frozen=True)
class SharpeAssessment:
    """The whole multiple-testing read on one return series, as ONE
    object so that a caller who reports the flattering half has to do it
    deliberately.

    Note the weaker verb. This is a plain frozen dataclass with public
    fields and no renderer, so `print(assessment.undeflated)` is exactly
    as available as it ever was -- returning one object makes the full
    picture the DEFAULT thing to hand around, it does not enforce
    anything. The rule that both figures are reported together lives in
    `CLAUDE.md`'s operator protocol, and is prose, not a guard. An
    earlier draft of this docstring claimed the enforcement; it did not
    exist.

    `trial_count` is carried on the result, not merely consumed, because
    the deflated figure is meaningless without it: `deflated = 0.71` is a
    different claim after 2 searches than after 40, and a reader handed
    only the number cannot tell which they are looking at.

    `selection_bar` is `expected_maximum_sharpe()`'s output -- the Sharpe
    a search with NO edge would be expected to reach by luck alone. When
    `observed` sits below it, the run has not cleared what chance already
    explains, and `deflated` will be below `0.5` accordingly.

    Any field may be `None` when the sample refused it (see each
    function's own contract); `None` means "not computable on this
    sample", never zero and never "failed"."""

    observed: float | None
    sample_size: int
    trial_count: int
    skewness: float | None
    kurtosis: float | None
    selection_bar: float | None
    deflated: float | None
    undeflated: float | None

    @property
    def clears_selection_bar(self) -> bool | None:
        """`True` when the observed Sharpe exceeds what a lucky search of
        this size would be expected to produce. `None` when either
        figure was not computable -- deliberately three-way rather than
        defaulting to `False`, mirroring `rtb.reporting.criteria`'s own
        three-way `passed`: an uncomputable statistic is not a failed
        one, and rendering it as a failure would score a run against a
        fabricated zero."""
        if self.observed is None or self.selection_bar is None:
            return None
        return self.observed > self.selection_bar


def deflated_sharpe_ratio(
    returns: Sequence[float], *, trial_count: int
) -> SharpeAssessment:
    """Assess `returns` against the selection bias implied by
    `trial_count` prior searches over the same strategy family.

    The pipeline, in order:

    1. `sharpe_ratio(returns)` -- the point estimate.
    2. `sample_moments(returns)` -- the shape corrections.
    3. `expected_maximum_sharpe(trial_count, sqrt(1/(n-1)))` -- the bar a
       lucky search clears. The dispersion argument is the NULL-model
       approximation the module docstring justifies at length; it is
       not the canonical cross-trial estimate and this function does not
       claim to compute the canonical statistic. The module docstring
       also enumerates the three ways the result is biased and notes
       that their net sign is unknown: treat the output as an indicator
       that the search cost something, not as a calibrated p-value.

    `trial_count` counts parameter CONFIGURATIONS when it comes from
    `rtb.storage.attempt_memory` -- a prior optimization pass over a
    hundred measured cells arrives as 100, not as 1. An attempt that
    swept nothing still contributes 1, so a family that never optimized
    degrades to the old design count rather than to zero.
    4. `probabilistic_sharpe_ratio()` against that bar (`deflated`) and
       against zero (`undeflated`).

    Both PSR figures are returned so the reader can see WHAT THE SEARCH
    COST. `undeflated` is the confidence a single-look analysis would
    have reported; `deflated` is the same series judged against the fact
    that this family was searched `trial_count` times. The gap between
    them is the multiple-testing charge, and printing only one of the
    two hides it in whichever direction flatters the run.

    Never raises on a degenerate sample: every field the sample cannot
    support comes back `None`, and `sample_size` still reports how many
    observations were supplied so a reader can see WHY."""
    sample_size = len(returns)
    observed = sharpe_ratio(returns)
    moments = sample_moments(returns)
    if observed is None or moments is None or sample_size < 2:
        return SharpeAssessment(
            observed=observed,
            sample_size=sample_size,
            trial_count=trial_count,
            skewness=None if moments is None else moments[0],
            kurtosis=None if moments is None else moments[1],
            selection_bar=None,
            deflated=None,
            undeflated=None,
        )
    skewness, kurtosis = moments
    null_dispersion = math.sqrt(1.0 / (sample_size - 1))
    selection_bar = expected_maximum_sharpe(
        trial_count=trial_count, sharpe_dispersion=null_dispersion
    )
    deflated = (
        None
        if selection_bar is None
        else probabilistic_sharpe_ratio(
            observed=observed,
            benchmark=selection_bar,
            sample_size=sample_size,
            skewness=skewness,
            kurtosis=kurtosis,
        )
    )
    undeflated = probabilistic_sharpe_ratio(
        observed=observed,
        benchmark=0.0,
        sample_size=sample_size,
        skewness=skewness,
        kurtosis=kurtosis,
    )
    return SharpeAssessment(
        observed=observed,
        sample_size=sample_size,
        trial_count=trial_count,
        skewness=skewness,
        kurtosis=kurtosis,
        selection_bar=selection_bar,
        deflated=deflated,
        undeflated=undeflated,
    )
