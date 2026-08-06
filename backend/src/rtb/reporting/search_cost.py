"""What the SEARCH cost this result (change `sharpe-reporting-wiring`).

`rtb.reporting.significance` answers "is this hit rate distinguishable
from breakeven, at this sample size". This module answers the question
one level up, the one no per-run metric can reach: **a best result is a
maximum over a sample, and a maximum rises with the number of draws
whether or not any edge exists.** A factory that searches many strategy
families and reports only the winner's numbers overstates its own
findings by construction, and every metric on the page is silent about
it.

`rtb.analytics.sharpe` does the arithmetic. This module is the reporting
adapter: it takes an already-analysed backtest, pulls the per-trade NET
results the rest of the page is built from, and turns
`SharpeAssessment` into the shape the terminal block and the HTML page
render. It computes nothing the analytics module does not.

THE TRIAL COUNT ARRIVES AS DATA, NEVER BY A LOOKUP
==================================================

`trial_count` is supplied by the CALLER -- ultimately
`rtb.storage.attempt_memory`, through the orchestrator. This package
does not and must not reach the database for it, for two independent
reasons.

The layering one: `rtb.reporting` imports `rtb.tester` and
`rtb.analytics`, and `rtb.api` may never import `rtb.reporting`
(CLAUDE.md, package map). Adding a storage dependency here would push
the reporting package further into the graph it is deliberately kept out
of, and `_emit_backtest_report()`'s "a failure here never fails the run"
discipline would then be swallowing database errors as well as
rendering ones.

The correctness one, which matters more: the count is EVIDENCE STAMPED
AT A MOMENT. `rtb.storage.attempt_memory` says so from its own side --
freezing the count as a fact about what was known when a decision was
taken is the sanctioned use, and consulting it live is not, because the
same run re-reported next month would silently claim a different
selection bar. Passing it in as data is what makes the report a record
rather than a query.

`trial_count=None` is therefore a real and expected state, not an error:
`python -m rtb.reporting` parses a tester report that may belong to no
campaign at all. The block still reports the Sharpe and its
single-look confidence, and says the search context is unknown rather
than assuming one search and printing a bar of zero. Assuming would be
the flattering direction.

WHAT THIS BLOCK MAY NOT BE READ AS
==================================

The deflated figure is an INDICATOR that the search had a cost, not a
calibrated p-value, and `rtb.analytics.sharpe` documents the three
biases and their mixed signs, including the one this correction traded
for another -- grid cells are now counted but are not independent draws
that make it one. `SearchCostReport.approximate` carries that forward so
no surface can render the number without the caveat, and
`copy_es`'s own wording says it on the page.

Everything is PER TRADE and never annualized, for the reason
`rtb.analytics.sharpe` gives at length: annualizing needs a periodicity
this package cannot know. Every label here says `por operación`.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import StrEnum

from rtb.analytics.sharpe import SharpeAssessment, deflated_sharpe_ratio
from rtb.reporting.models import BacktestAnalysis

__all__ = [
    "CONVENTIONAL_CONFIDENCE",
    "SearchCostReport",
    "SearchCostVerdict",
    "search_cost_of",
    "search_cost_of_net_results",
]


CONVENTIONAL_CONFIDENCE = 0.95
"""The confidence an affirmative marker requires.

`CLEARS` is `observed > selection_bar`, and because the PSR is
`Phi((observed - bar) * positive)` that is EXACTLY `deflated > 0.5`. So
clearing the bar is a coin flip, not evidence, and awarding `[ok]` or a
green tier on it would put an affirmative mark on a 50.1% reading -- on
a page whose own `probabilistic_sharpe_ratio` names 0.95 as the line
below which an estimate is not distinguishable from its benchmark.

A reviewer caught the affirmative marker firing at the coin flip while
its comment claimed to match the significance block's convention, which
reserves its own `[ok]` for an interval entirely above breakeven. The
verdict still says what is true -- the observed Sharpe is above the bar
-- and the MARK is what now requires the conventional threshold."""


class SearchCostVerdict(StrEnum):
    """What the block concludes, in the five states it can reach.

    FIVE, and THREE of them produce no deflated figure -- which is the
    whole reason this is an enum rather than a boolean. `UNMEASURABLE`
    says the return series cannot support the statistic. `UNCHARGED`
    says the statistic is fine and nobody told us how many times we
    looked. `IMPOSSIBLE_COUNT` says somebody told us and the number
    cannot be true. Each sends a reader somewhere different, and every
    collapse of them that has been tried here produced a page that said
    "unknown" about something that was known and wrong.
    """

    UNMEASURABLE = "unmeasurable"
    """The return series cannot support a Sharpe at all -- fewer than
    two trades, zero dispersion, or a non-finite result."""

    UNCHARGED = "uncharged"
    """A Sharpe was computed and NO trial count was supplied, so the
    search cost is unknown. The single-look confidence is shown; the
    deflated one cannot be."""

    IMPOSSIBLE_COUNT = "impossible_count"
    """A Sharpe was computed and the caller supplied a trial count BELOW
    ONE, which cannot describe a real search: the run being assessed is
    itself one draw, so the smallest honest count is 1.

    A SEPARATE STATE FROM `UNCHARGED`, and the separation is the whole
    reason it exists. Both produce no deflated figure, so collapsing them
    makes the page say "nobody informed how many prior attempts there
    were" when the caller DID inform, with a number that cannot be true
    -- saying "unknown" about a wrong answer hides the wrong answer.

    A CALLER-BUG DETECTOR, not a record of something that reached an
    operator. No production path can supply it: the only supplier is
    `rtb.orchestrator.driver._search_trial_count`, which returns `None`
    when the design or its fingerprint is absent and otherwise a sum of
    per-attempt breadths each floored at 1. It exists for the in-process
    caller and for the day that stops being true."""

    CLEARS = "clears"
    """The observed Sharpe exceeds what a search of this size would be
    expected to reach by luck alone."""

    BELOW = "below"
    """The observed Sharpe does NOT exceed that bar -- chance already
    explains a result this good, given how many times we looked."""


@dataclass(frozen=True, slots=True)
class SearchCostReport:
    """The multiple-testing reading of one analysed backtest.

    `undeflated` and `deflated` are carried TOGETHER whenever both
    EXIST, and no renderer may show `deflated` without `undeflated`
    beside it. The gap between them IS the search cost, and a surface
    printing the deflated figure alone hides how much of the doubt is
    the search rather than the sample.

    The converse is NOT forbidden and a first draft of this paragraph
    said it was. In the `UNCHARGED` state -- the default for every
    surface that supplies no trial count, which is `python -m
    rtb.reporting` and every MCP smoke or semantic run -- there IS no
    deflated figure, and showing the undeflated one alone is the whole
    point: it is a ceiling, explicitly labelled as one, rather than
    silence.

    `trial_count` is on the record because the deflated figure is
    meaningless without it: `0.71` is a different claim after two
    searches than after forty, and a reader handed only the number
    cannot tell which they are looking at.

    `approximate` is always `True` when a deflated figure exists. It
    travels as a field so that a renderer showing the number has the
    caveat in the same object -- which makes omitting it a deliberate
    act, not an oversight. It is NOT enforcement: a third surface could
    read `deflated_confidence` and ignore this. `SharpeAssessment` two
    modules away retracts exactly this overclaim for itself, and
    repeating it here would have been the same mistake twice.
    """

    verdict: SearchCostVerdict
    trade_count: int
    trial_count: int | None
    sharpe_per_trade: float | None
    undeflated_confidence: float | None
    selection_bar: float | None
    deflated_confidence: float | None
    approximate: bool

    @property
    def measurable(self) -> bool:
        """Whether a Sharpe exists at all. `True` for `UNCHARGED`: the
        series was measurable, only the search context was missing."""
        return self.verdict is not SearchCostVerdict.UNMEASURABLE

    @property
    def confident(self) -> bool:
        """Whether the deflated confidence clears `CONVENTIONAL_CONFIDENCE`.

        The predicate every affirmative mark reads. `False` for every
        state without a deflated figure -- an uncounted search has not
        earned an affirmative anything."""
        return (
            self.deflated_confidence is not None
            and self.deflated_confidence >= CONVENTIONAL_CONFIDENCE
        )

    @property
    def charged(self) -> bool:
        """Whether a deflated figure exists -- i.e. whether the search
        was actually charged for."""
        return self.deflated_confidence is not None


def _unmeasurable(trade_count: int, trial_count: int | None) -> SearchCostReport:
    """The refusal, carrying the two facts that explain it.

    `trade_count` and `trial_count` survive on the object so a caller
    holding it can say WHY. NEITHER SURFACE RENDERS THEM in this state
    today -- the terminal returns after the headline and the page clears
    its facts list -- and an earlier draft of this docstring claimed
    they did. What both surfaces do render is the headline and body,
    which name the refusal; the counts are available to whatever wants
    to say more."""
    return SearchCostReport(
        verdict=SearchCostVerdict.UNMEASURABLE,
        trade_count=trade_count,
        trial_count=trial_count,
        sharpe_per_trade=None,
        undeflated_confidence=None,
        selection_bar=None,
        deflated_confidence=None,
        approximate=False,
    )


def _from_assessment(
    assessment: SharpeAssessment, *, trial_count: int | None
) -> SearchCostReport:
    """Translate `rtb.analytics.sharpe`'s output into the reporting
    shape, deciding the verdict from what is actually present rather
    than from what was asked for.

    The ordering is deliberate. `observed is None` is tested FIRST, so a
    degenerate series reports `UNMEASURABLE` even when a trial count was
    supplied -- the missing thing is the measurement, not the search
    context, and saying otherwise sends a reader to fix the wrong end.
    `clears_selection_bar` is consulted only once a deflated figure
    exists, because it is three-valued and its `None` means the same
    thing as `UNCHARGED` here."""
    if assessment.observed is None:
        return _unmeasurable(assessment.sample_size, trial_count)
    if assessment.deflated is None or assessment.selection_bar is None:
        return SearchCostReport(
            verdict=SearchCostVerdict.UNCHARGED,
            trade_count=assessment.sample_size,
            trial_count=trial_count,
            sharpe_per_trade=assessment.observed,
            undeflated_confidence=assessment.undeflated,
            selection_bar=None,
            deflated_confidence=None,
            approximate=False,
        )
    verdict = (
        SearchCostVerdict.CLEARS
        if assessment.clears_selection_bar
        else SearchCostVerdict.BELOW
    )
    return SearchCostReport(
        verdict=verdict,
        trade_count=assessment.sample_size,
        trial_count=trial_count,
        sharpe_per_trade=assessment.observed,
        undeflated_confidence=assessment.undeflated,
        selection_bar=assessment.selection_bar,
        deflated_confidence=assessment.deflated,
        approximate=True,
    )


def search_cost_of_net_results(
    results: list[float] | tuple[float, ...], *, trial_count: int | None
) -> SearchCostReport:
    """The reading, computed directly from per-trade NET results.

    The entry point for anything holding trade results and no analysis
    -- the mirror of `rtb.reporting.significance.assess_net_results()`,
    and for the same caller: a cost-adjusted result set that no
    `BacktestAnalysis` describes.

    NET, not gross, matching every other derived figure on the page.
    `rtb.reporting.trades` computes each trade's net once and the whole
    report is built from it; recomputing a gross variant here would put
    two different edges on one page under one heading.

    A `trial_count` below 1 yields `IMPOSSIBLE_COUNT`, never `UNCHARGED`
    and never a clamp to 1. `rtb.analytics.sharpe` refuses to deflate
    against an empty search, so no figure is produced either way; what
    the separate verdict adds is that the page can say the number it was
    given cannot be true instead of saying nobody gave one."""
    if trial_count is None:
        assessment = deflated_sharpe_ratio(results, trial_count=0)
        return _from_assessment(assessment, trial_count=None)
    report = _from_assessment(
        deflated_sharpe_ratio(results, trial_count=trial_count), trial_count=trial_count
    )
    if trial_count < 1 and report.verdict is SearchCostVerdict.UNCHARGED:
        # SUPPLIED BUT IMPOSSIBLE, told apart from never supplied. Only
        # reachable when the Sharpe itself was measurable -- a degenerate
        # series still reports UNMEASURABLE, because the missing thing is
        # then the measurement rather than the search context.
        return dataclasses.replace(report, verdict=SearchCostVerdict.IMPOSSIBLE_COUNT)
    return report


def search_cost_of(
    analysis: BacktestAnalysis, *, trial_count: int | None
) -> SearchCostReport:
    """THE SINGLE ENTRY POINT for every surface that renders this -- the
    terminal block and the backtest page.

    Written once for the reason `significance_of()` states for itself:
    the alternative is each call site assembling the input its own way
    and the two surfaces drifting apart, which has already happened in
    this package.

    Reads `analysis.trades`, the same paired trades every other derived
    section is built from, so the trade count in this block always
    matches the one beside it."""
    return search_cost_of_net_results(
        [trade.net for trade in analysis.trades], trial_count=trial_count
    )
