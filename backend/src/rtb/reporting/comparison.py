"""Two complete backtests, read side by side.

The optimization grid says which point scored highest. It does NOT say
what changed, because a grid point carries three numbers -- net profit,
drawdown, trade count -- and nothing else. This module takes the two
FULL reports, the one the candidate declared and the one the winning
point produced, and puts every measured quantity next to its twin.

## Three rules, each because the obvious rendering lies

**1. A delta has a DIRECTION, not just a sign.** More profit is better;
more drawdown is worse; more stagnation is worse. A page that paints
every increase green states, in the only language a colour has, that a
strategy which now waits three years longer for a new equity high has
improved. `ComparisonRow.direction` is declared per metric and the
renderer reads it; nothing infers "better" from a sign.

**2. A delta without a size is unreadable.** `+92.45` is either
transformative or noise depending on the account it was earned on, and
the report is the only place that knows: over a 100 000 account and
seven years it is 0.09%. Every row therefore carries its change relative
to the base value AND, for the currency-denominated ones, relative to the
account -- because those two answer different questions and a reader
needs both to size a change.

**3. NO WINNER IS DECLARED.** Anywhere. This page presents two columns, a
delta and a sampling-error reading for each side, and stops. The
temptation is a headline saying which one won; on the run this module was
built against, the "winner" improves the return-on-drawdown ratio from
0.22 to 0.72 and its edge is still not distinguishable from zero at 130
trades. A banner reading BETTER over a difference no sample supports is
precisely the class of overclaim this project has spent whole sessions
removing.

## What makes the two columns comparable

Everything on both sides comes from `analyze_backtest_report()`, so both
are extracted by the same rules from the same kind of artefact. The
histogram bins are computed ONCE over the union of both trade sets and
handed to both sides: two distributions binned independently have
different bar widths, and comparing them by eye then compares the
binning. The balance curves share one time axis and one value scale for
the same reason.

## Where the value types live

`ComparisonReport` is here rather than in `rtb.reporting.models` because
it holds a `CostAdjustment` and a `SignificanceReport`, and both of those
modules import `models`. Putting it there would close a cycle. The same
reason `GridSurface` lives in `rtb.reporting.surface`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from rtb.reporting.analysis import build_histogram
from rtb.reporting.costs import CostAdjustment, CostModel, adjust_for_costs
from rtb.reporting.models import BacktestAnalysis, HistogramBin, RunIdentity
from rtb.reporting.significance import SignificanceReport, significance_of

__all__ = [
    "DIRECTION_HIGHER_IS_BETTER",
    "DIRECTION_LOWER_IS_BETTER",
    "DIRECTION_NEUTRAL",
    "METRIC_SPECS",
    "ComparisonReport",
    "ComparisonRow",
    "MetricSpec",
    "build_comparison",
]

DIRECTION_HIGHER_IS_BETTER = "higher"
DIRECTION_LOWER_IS_BETTER = "lower"
DIRECTION_NEUTRAL = "neutral"

UNIT_CURRENCY = "currency"
UNIT_PERCENT = "percent"
UNIT_RATIO = "ratio"
UNIT_COUNT = "count"
UNIT_DAYS = "days"
UNIT_TIMESTAMP = "timestamp"


@dataclass(frozen=True, slots=True)
class MetricSpec:
    """How one `PerformanceSummary` field is compared and rendered.

    `direction` is the honesty field. It is DECLARED per metric and never
    inferred, because nothing about a number says whether growing is good
    -- `max_drawdown` and `net_profit` are both positive floats in the
    same units.

    `sign_convention` records how the underlying field spells a loss, and
    it exists because two of these fields are NEGATIVE as MT5 reports
    them. `gross_loss` is `-1265.80` and `average_loss` is `-28.29`, so
    for both of them a LARGER number is a smaller loss and therefore an
    improvement -- which reads as an error until you know the sign.
    Measured against a real report rather than assumed; a test pins it.
    """

    key: str
    field: str
    direction: str
    unit: str
    digits: int
    sign_convention: str = "positive"


METRIC_SPECS: tuple[MetricSpec, ...] = (
    MetricSpec("m_net_profit", "net_profit", DIRECTION_HIGHER_IS_BETTER, UNIT_CURRENCY, 2),
    MetricSpec(
        "m_profit_factor", "profit_factor", DIRECTION_HIGHER_IS_BETTER, UNIT_RATIO, 2
    ),
    MetricSpec(
        "m_return_dd",
        "return_to_max_drawdown",
        DIRECTION_HIGHER_IS_BETTER,
        UNIT_RATIO,
        3,
    ),
    MetricSpec("m_expectancy", "expected_payoff", DIRECTION_HIGHER_IS_BETTER, UNIT_CURRENCY, 2),
    MetricSpec("m_max_dd", "max_drawdown", DIRECTION_LOWER_IS_BETTER, UNIT_CURRENCY, 2),
    MetricSpec(
        "m_max_dd_percent",
        "max_drawdown_percent",
        DIRECTION_LOWER_IS_BETTER,
        UNIT_PERCENT,
        2,
    ),
    MetricSpec(
        "m_stagnation", "max_stagnation_days", DIRECTION_LOWER_IS_BETTER, UNIT_DAYS, 1
    ),
    MetricSpec("m_win_rate", "win_rate_percent", DIRECTION_HIGHER_IS_BETTER, UNIT_PERCENT, 2),
    MetricSpec("m_avg_win", "average_win", DIRECTION_HIGHER_IS_BETTER, UNIT_CURRENCY, 2),
    # NEGATIVE AS REPORTED: a larger `average_loss` is a smaller loss.
    MetricSpec(
        "m_avg_loss",
        "average_loss",
        DIRECTION_HIGHER_IS_BETTER,
        UNIT_CURRENCY,
        2,
        sign_convention="negative",
    ),
    MetricSpec(
        "m_gross_profit", "gross_profit", DIRECTION_HIGHER_IS_BETTER, UNIT_CURRENCY, 2
    ),
    MetricSpec(
        "m_gross_loss",
        "gross_loss",
        DIRECTION_HIGHER_IS_BETTER,
        UNIT_CURRENCY,
        2,
        sign_convention="negative",
    ),
    MetricSpec(
        "m_final_balance", "final_balance", DIRECTION_HIGHER_IS_BETTER, UNIT_CURRENCY, 2
    ),
    # NEITHER DIRECTION. More trades is not better and not worse: it is a
    # different strategy. Declaring a direction here would let a rule
    # that simply trades more often read as an improvement.
    MetricSpec("m_trades", "trade_count", DIRECTION_NEUTRAL, UNIT_COUNT, 0),
    MetricSpec("m_deals", "deal_count", DIRECTION_NEUTRAL, UNIT_COUNT, 0),
    MetricSpec(
        "m_first_trade", "first_trade_at", DIRECTION_NEUTRAL, UNIT_TIMESTAMP, 0
    ),
    MetricSpec("m_last_trade", "last_trade_at", DIRECTION_NEUTRAL, UNIT_TIMESTAMP, 0),
    MetricSpec(
        "m_balance_starts",
        "balance_series_starts_at",
        DIRECTION_NEUTRAL,
        UNIT_TIMESTAMP,
        0,
    ),
    MetricSpec(
        "m_balance_ends", "balance_series_ends_at", DIRECTION_NEUTRAL, UNIT_TIMESTAMP, 0
    ),
)
"""Every one of `PerformanceSummary`'s nineteen fields, in reading order.

ALL NINETEEN, deliberately -- including the four timestamps, which
carry no numeric delta, and the two counts, whose numeric differences
have no improvement direction. A comparison that shows only the fields
which moved is a comparison that decided for the reader which fields
matter, and the traded range moving is exactly the kind of change a
metric table hides: two runs with identical net profit over different
periods are not the same result.

A test pins this tuple against `dataclasses.fields(PerformanceSummary)`,
so a field added there and forgotten here fails loudly instead of
silently vanishing from the page.
"""


@dataclass(frozen=True, slots=True)
class ComparisonRow:
    """One metric on both sides, with its change and its context.

    `delta` is `variant - base`, always in that order, and it is `None`
    whenever either side is unmeasurable -- never a substituted zero,
    which would read as "this did not change" when what happened is that
    one side could not be measured.

    `improved` is the ONE derived judgement, and it is scoped to a single
    metric rather than to the run: it applies `direction` to the sign of
    the delta and is `None` for a neutral metric or an absent delta. The
    page uses it to pick a colour. Nothing aggregates these into a
    verdict, and that is the point -- fourteen coloured cells let the
    reader weigh the trade-off, which is a judgement the report is not
    entitled to make for them.
    """

    key: str
    field: str
    direction: str
    unit: str
    digits: int
    base: float | None
    variant: float | None
    base_text: str | None
    variant_text: str | None
    delta: float | None
    relative_to_base_percent: float | None
    relative_to_account_percent: float | None

    @property
    def improved(self) -> bool | None:
        if self.delta is None or self.direction == DIRECTION_NEUTRAL or self.delta == 0.0:
            return None
        return (self.delta > 0.0) == (self.direction == DIRECTION_HIGHER_IS_BETTER)


@dataclass(frozen=True, slots=True)
class ComparisonReport:
    """Two analysed backtests and everything derived from the pair.

    `base` is the strategy as declared; `variant` is the one the
    optimization selected. The names avoid "before/after" and
    "original/optimized" on purpose: nothing here establishes that the
    variant came later or that it is better, and a type whose field names
    assert an improvement would make the neutrality rule a matter of
    rendering discipline instead of structure.
    """

    identity: RunIdentity
    base: BacktestAnalysis
    variant: BacktestAnalysis
    base_label: str
    variant_label: str
    rows: tuple[ComparisonRow, ...]
    base_significance: SignificanceReport
    variant_significance: SignificanceReport
    base_histogram: tuple[HistogramBin, ...]
    variant_histogram: tuple[HistogramBin, ...]
    base_costs: CostAdjustment | None
    variant_costs: CostAdjustment | None
    cost_model: CostModel | None
    account_reference: float | None
    """The account level every currency delta is sized against.

    Measured from the run itself (`final_balance - net_profit`) in
    preference to any declared deposit, because that difference IS the
    level this run started from, while a declared figure is a claim about
    the account that nothing here can check. Falls back to
    `RunIdentity.deposit` when the run does not carry enough to derive
    it, and to `None` when neither exists -- in which case the
    relative-to-account column is dashes rather than a guess.
    """


def build_comparison(
    base: BacktestAnalysis,
    variant: BacktestAnalysis,
    *,
    identity: RunIdentity | None = None,
    base_label: str,
    variant_label: str,
    cost_model: CostModel | None = None,
    histogram_bins: int = 14,
) -> ComparisonReport:
    """Assemble the paired reading of two analysed backtests.

    PURE: no clock, no filesystem, no I/O, so the renderer above it stays
    golden-file testable.

    `identity` defaults to the VARIANT's identity, because a comparison
    page is filed under the run being considered for promotion and the
    writer keys a report's directory on the identity's slug. Passing one
    explicitly is how a caller files it elsewhere.
    """
    account_reference = _account_reference(base, variant, identity)
    rows = tuple(_row(spec, base, variant, account_reference) for spec in METRIC_SPECS)
    base_histogram, variant_histogram = _shared_histograms(base, variant, histogram_bins)
    return ComparisonReport(
        identity=identity if identity is not None else variant.identity,
        base=base,
        variant=variant,
        base_label=base_label,
        variant_label=variant_label,
        rows=rows,
        base_significance=significance_of(base),
        variant_significance=significance_of(variant),
        base_histogram=base_histogram,
        variant_histogram=variant_histogram,
        # A FREE MODEL YIELDS NO ADJUSTMENT, matching what
        # `rtb.reporting.html.build_payload()` already does for the
        # single-backtest page. Computing one would emit two full tables
        # of numbers identical to their unadjusted twins, which every
        # renderer then correctly declines to draw -- a payload block
        # nothing reads, which is the same defect a removed `cost_model`
        # key was. `cost_model` itself stays on the report so a surface
        # can say "a model was declared and it charges nothing".
        base_costs=_adjustment(base, cost_model),
        variant_costs=_adjustment(variant, cost_model),
        cost_model=cost_model,
        account_reference=account_reference,
    )


def _adjustment(
    analysis: BacktestAnalysis, model: CostModel | None
) -> CostAdjustment | None:
    """The cost-adjusted reading, or `None` when there is nothing to
    charge."""
    if model is None or model.is_free:
        return None
    return adjust_for_costs(analysis.trades, model)


def _shared_histograms(
    base: BacktestAnalysis, variant: BacktestAnalysis, bins: int
) -> tuple[tuple[HistogramBin, ...], tuple[HistogramBin, ...]]:
    """Both distributions on ONE set of bin edges.

    Computed over the union of the two trade sets, then each side counted
    into those shared edges. Binning the two independently -- which is
    what calling `build_histogram()` twice does -- gives them different
    widths and different origins, so a reader comparing the shapes is
    comparing the binning as much as the data. The whole reason to put
    two distributions side by side is that the eye can compare them, and
    that only works if the axis is the same.
    """
    base_nets = [trade.net for trade in base.trades]
    variant_nets = [trade.net for trade in variant.trades]
    combined = base_nets + variant_nets
    if not combined:
        return (), ()
    edges = build_histogram(combined, bins)
    return _recount(edges, base_nets), _recount(edges, variant_nets)


def _recount(edges: Sequence[HistogramBin], values: Sequence[float]) -> tuple[HistogramBin, ...]:
    """`edges`' geometry, counted over `values`.

    The edges arrive from `build_histogram()` over the union, so they
    already carry that function's settled degenerate handling -- a single
    bin when every observation is identical, rather than a fabricated
    spread. This only re-counts; it never re-derives a boundary.
    """
    if not edges:
        return ()
    counts = [0] * len(edges)
    low = edges[0].low
    high = edges[-1].high
    width = (high - low) / len(edges) if high > low else 0.0
    for value in values:
        if width <= 0.0:
            counts[0] += 1
            continue
        index = int((value - low) / width)
        counts[min(max(index, 0), len(edges) - 1)] += 1
    return tuple(
        HistogramBin(low=edge.low, high=edge.high, count=count)
        for edge, count in zip(edges, counts, strict=True)
    )


def _account_reference(
    base: BacktestAnalysis, variant: BacktestAnalysis, identity: RunIdentity | None
) -> float | None:
    """The account level a currency delta is sized against.

    DERIVED BEFORE DECLARED, and the order is the argument: `final_
    balance - net_profit` is the level this run actually started from,
    reconstructed from two numbers the run itself reports, while a
    declared deposit is a statement about the account that this report
    cannot verify. When both exist and disagree, the run wins, because
    the percentages on this page describe the run.

    The BASE side is preferred over the variant when both are derivable,
    so a change in outcome cannot move the denominator the change is
    being measured against.
    """
    for analysis in (base, variant):
        summary = analysis.summary
        if summary.final_balance is None:
            continue
        opening = summary.final_balance - summary.net_profit
        if math.isfinite(opening) and opening > 0.0:
            return opening
    for candidate in (identity, base.identity, variant.identity):
        if candidate is not None and candidate.deposit:
            return candidate.deposit
    return None


def _row(
    spec: MetricSpec,
    base: BacktestAnalysis,
    variant: BacktestAnalysis,
    account_reference: float | None,
) -> ComparisonRow:
    base_value = getattr(base.summary, spec.field)
    variant_value = getattr(variant.summary, spec.field)

    if spec.unit == UNIT_TIMESTAMP:
        # A TIMESTAMP HAS NO DELTA WORTH DRAWING. The difference between
        # two first-trade dates is a duration in a unit nothing else on
        # this page uses, and rendering it as a signed number beside
        # currency deltas invites reading it as one. Both values are shown
        # as text and the delta column stays empty.
        return ComparisonRow(
            key=spec.key,
            field=spec.field,
            direction=spec.direction,
            unit=spec.unit,
            digits=spec.digits,
            base=None,
            variant=None,
            base_text=_stamp(base_value),
            variant_text=_stamp(variant_value),
            delta=None,
            relative_to_base_percent=None,
            relative_to_account_percent=None,
        )

    left = _number(base_value)
    right = _number(variant_value)
    delta = right - left if left is not None and right is not None else None

    return ComparisonRow(
        key=spec.key,
        field=spec.field,
        direction=spec.direction,
        unit=spec.unit,
        digits=spec.digits,
        base=left,
        variant=right,
        base_text=None,
        variant_text=None,
        delta=delta,
        relative_to_base_percent=_relative(delta, left),
        relative_to_account_percent=(
            _relative(delta, account_reference) if spec.unit == UNIT_CURRENCY else None
        ),
    )


def _relative(delta: float | None, reference: float | None) -> float | None:
    """`delta` as a percentage of `|reference|`.

    The MAGNITUDE of the reference, so a metric whose base is negative
    still reports a change whose sign is the change's own. Dividing by a
    signed reference flips the sign of every improvement on a negative
    base -- which for `gross_loss`, one of the two negative fields here,
    would paint a genuinely smaller loss as a deterioration.

    `None` for a zero reference: the change is then not expressible as a
    proportion of anything, and an infinite percentage is a worse answer
    than an absent one.
    """
    if delta is None or reference is None or reference == 0.0:
        return None
    if not math.isfinite(delta) or not math.isfinite(reference):
        return None
    return 100.0 * delta / abs(reference)


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _stamp(value: object) -> str | None:
    isoformat = getattr(value, "isoformat", None)
    if isoformat is None:
        return None
    return isoformat(sep=" ", timespec="minutes")
