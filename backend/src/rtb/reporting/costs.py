"""What the measurement looks like once a cost the tester never charged
is charged.

The Strategy Tester already applies the broker's SPREAD and the account's
COMMISSION -- both are inside every number this package reports, and both
are visible in a deal row's own `commission` column. It does NOT model
SLIPPAGE: the difference between the price a decision was taken at and
the price the order actually filled at. On a strategy whose edge is
around one unit of account currency per trade, a slippage of a third of
that is the difference between a strategy and a hobby, and today it is
visible nowhere.

So this module answers one question: subtract a declared per-trade cost
from every trade, and what survives?

## Adjusted BESIDE reported, never instead of it

`CostAdjustment` carries BOTH sides of every quantity it touches. That is
structural rather than a rendering convention: an adjusted figure alone
is a measurement mixed with an assumption, and a reader who cannot see
the unadjusted number beside it cannot tell how much of the result is
which. The declared cost is an ASSUMPTION -- the operator's own number,
not something this codebase measured -- and it is labelled as one
everywhere it appears.

## COMMISSION IS NOT RE-APPLIED, and that is the whole trap

The operator declares a commission because the broker charges one. It is
tempting to fold that into the per-trade cost, and it would DOUBLE-COUNT:
the tester already charged it, `rtb.reporting.trades` already folds both
legs' `commission` into `PairedTrade.net`, so the number this module
starts from is net of commission. Measured on the reference run rather
than assumed -- about 0.147 per trade at ~0.03 lots, which is
`2.5 x 2 orders x 0.03`, exactly the declared schedule.

`CostModel.commission_per_lot_per_order` and `declared_spread_pips`
therefore exist for DISCLOSURE ONLY. They are rendered so the operator
can see what the report believes is already inside the numbers, and
nothing in this module multiplies by either. A test pins that.

## The cost is per-trade and volume-weighted

`slippage_pips_per_side` is charged on BOTH fills of a round trip, at the
declared pip value, scaled by that trade's OWN volume. Charging a flat
amount per trade would misprice every strategy whose position size
varies, and position size varying with account equity is the normal case
for a risk-per-trade design.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from rtb.reporting.analysis import breakeven_win_rate_percent, payoff_ratio
from rtb.reporting.models import PairedTrade
from rtb.reporting.significance import SignificanceReport, assess_net_results

__all__ = [
    "SIDES_PER_ROUND_TRIP",
    "CostAdjustment",
    "CostModel",
    "adjust_for_costs",
    "is_chargeable_volume",
]

SIDES_PER_ROUND_TRIP = 2
"""A round trip fills twice -- once to open, once to close.

Named because the factor is the single most likely place for this
calculation to be quietly wrong by a factor of two, and a bare `2 *` in
the expression documents nothing. The declared slippage is per SIDE, so a
declared 0.5 pips costs one whole pip over a completed trade.
"""


def is_chargeable_volume(volume: float) -> bool:
    """Whether a cost can be computed against `volume` at all.

    THE ONE PREDICATE, shared by the charge and by the count. Written as
    a function rather than inlined twice because the two must agree by
    construction: a row the model declined to charge and a row the
    adjustment counted as declined have to be the same row, or the panel
    reports a shortfall it did not have (or, worse, hides one it did).

    ZERO IS CHARGEABLE. Zero lots cost zero slippage, which is the right
    answer rather than a fallback, so a zero-volume row is charged
    correctly and is not counted among the ones this returns `False`
    for. Only a NEGATIVE or NON-FINITE volume is unusable: neither is a
    quantity of anything, and multiplying by either would produce a
    negative charge (a subsidy) or a non-finite one.

    IT DOES NOT GUARANTEE A FINITE CHARGE, and saying so is the point of
    stating it. A finite volume can still overflow once multiplied by the
    pip value, so `CostModel.can_charge()` -- which is what the count and
    the charge both consult -- checks the PRODUCT as well. This predicate
    answers only "is this a quantity", which is the half that does not
    depend on the model.
    """
    return math.isfinite(volume) and volume >= 0.0


@dataclass(frozen=True, slots=True)
class CostModel:
    """The operator's declared trading costs.

    DECLARED, NEVER INFERRED. Nothing here is measured from the report;
    these are the operator's own numbers about their own broker, and the
    page labels them as an assumption. That is the same discipline
    `rtb.flow`'s condition scales settled on for the same reason: a value
    the codebase guesses is a value the codebase is responsible for, and
    this one it cannot possibly know.

    `pip_value_per_lot` is the account-currency value of one pip on one
    standard lot of the traded symbol -- 10 for a USD-quoted FX pair on a
    USD account. It is a property of the symbol and the account, so it is
    declared rather than derived from the report, which carries neither.

    `commission_per_lot_per_order` and `declared_spread_pips` are
    DISCLOSURE ONLY and are never multiplied by anything here. Both costs
    are already inside the tester's numbers; see this module's docstring
    for the measurement that established it.
    """

    slippage_pips_per_side: float
    pip_value_per_lot: float
    commission_per_lot_per_order: float | None = None
    declared_spread_pips: float | None = None

    def __post_init__(self) -> None:
        for label, value in (
            ("slippage_pips_per_side", self.slippage_pips_per_side),
            ("pip_value_per_lot", self.pip_value_per_lot),
        ):
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(
                    f"{label} must be a finite, non-negative number, got {value!r} -- "
                    "a negative cost would turn this adjustment into a subsidy and "
                    "produce an adjusted result better than the measured one"
                )

    def _raw_charge(self, volume: float) -> float:
        return (
            SIDES_PER_ROUND_TRIP
            * self.slippage_pips_per_side
            * self.pip_value_per_lot
            * volume
        )

    def can_charge(self, volume: float) -> bool:
        """Whether THIS model can produce a usable charge for `volume`.

        Two conditions, and the second is the one a first draft missed.
        The volume has to be a usable quantity (`is_chargeable_volume()`),
        AND the resulting product has to be finite -- which is not implied
        by the first. A volume of `9e307` is finite, positive, survives
        both upstream guards, and overflows to `inf` the moment it is
        multiplied by the pip value.

        That mattered far more than a wrong cell. A non-finite charge
        propagates into `total_cost` and every adjusted aggregate, and
        `rtb.reporting.document.embed_json()` refuses to serialise a
        non-finite value with `allow_nan=False` -- so the WHOLE REPORT
        would fail to render. This module's own rule is that an unusable
        row costs that row's adjustment and never the panel; checking the
        input alone did not keep it.

        THE COUNT USES THIS, not the input-level predicate, so a row the
        model could not charge is exactly a row the panel warns about.
        """
        return is_chargeable_volume(volume) and math.isfinite(self._raw_charge(volume))

    def cost_for_volume(self, volume: float) -> float:
        """This model's charge for one round trip of `volume` lots.

        Zero for a volume this model cannot charge against, rather than
        raising: an unusable volume on one row must cost that row's
        adjustment, never the whole panel. `adjust_for_costs()` COUNTS
        those rows -- see `CostAdjustment.trades_with_unchargeable_
        volume` for why silence there would be the dangerous half.

        A ZERO volume is chargeable and costs zero. That is arithmetic,
        not a fallback, and keeping the two apart is the point of
        `is_chargeable_volume()`: a zero-lot row is charged correctly and
        must not be counted as a row the model gave up on.

        NEGATIVE ZERO IS NORMALISED AWAY. `-0.0` is a legal float that
        compares equal to `0.0` and formats as `-0,0000`, so returning it
        would put a signed zero in a money column for a row that cost
        nothing. `charge or 0.0` maps both zeros to the positive one and
        leaves every other value alone.
        """
        if not self.can_charge(volume):
            return 0.0
        return self._raw_charge(volume) or 0.0

    @property
    def is_free(self) -> bool:
        """Whether this model charges nothing at all.

        A model declaring zero slippage is legitimate -- it says "assume
        perfect fills" -- but the adjusted column would then be a copy of
        the reported one, which reads as a rendering fault. Callers render
        the panel as an explicit "no cost declared" instead.
        """
        return self.slippage_pips_per_side == 0.0 or self.pip_value_per_lot == 0.0


@dataclass(frozen=True, slots=True)
class CostAdjustment:
    """One backtest read twice: as reported, and net of a declared cost.

    Every `reported_*` field is computed from the SAME per-trade net
    results as its `adjusted_*` twin, which is why they are worth
    comparing at all. They are NOT the corresponding fields of
    `PerformanceSummary`: that type's `profit_factor` and
    `win_rate_percent` come from each closing deal's GROSS profit column,
    as an MT5 summary grid publishes them, while everything here is on
    the round trip's true net -- realised profit plus both legs'
    commission and swap. The two bases give different answers, and
    `rtb.reporting.models.TradeExtremes` documents at length why mixing
    them produces a comparison that looks rigorous and is not.

    So the page shows this pair beside each other and never subtracts one
    of these from a summary field.
    """

    model: CostModel
    trade_count: int
    total_cost: float
    mean_cost_per_trade: float | None

    reported_net_profit: float
    reported_expectancy: float | None
    reported_profit_factor: float | None
    reported_win_rate_percent: float | None
    reported_payoff_ratio: float | None
    reported_breakeven_win_rate_percent: float | None

    adjusted_net_profit: float
    adjusted_expectancy: float | None
    adjusted_profit_factor: float | None
    adjusted_win_rate_percent: float | None
    adjusted_payoff_ratio: float | None
    adjusted_breakeven_win_rate_percent: float | None

    trades_flipped_to_loss: int
    """Trades that finished positive as reported and negative once the
    cost was charged.

    The most legible single number in this whole type, because it is a
    COUNT of events rather than a shift in an average: it says how many
    of the strategy's wins were smaller than the cost of taking them.
    """

    trades_with_unchargeable_volume: int
    """Trades whose volume the model could not charge against.

    ZERO IN EVERY REACHABLE CASE TODAY, and carried anyway because the
    failure it guards is SILENT and points the flattering way: an
    uncharged row makes the adjusted column look closer to the reported
    one, which reads as "costs make little difference" -- the exact
    conclusion this whole module exists to stop a reader drawing for the
    wrong reason.

    Two upstream guards make it unreachable, and it is worth naming both
    because a first draft of this note named only one and named it
    wrongly. `rtb.tester.report._parse_float()` refuses a non-finite
    volume, but it accepts a NEGATIVE one -- `-0.50` parses to `-0.5`.
    What rejects that is `rtb.analytics.pairing.pair_deals()`, which
    drops any deal with `volume < 0.0` before matching (a Judgment Day
    R2 fix), so no negative volume ever becomes a `PairedTrade`. The
    guarantee is the CONJUNCTION of two guards in two packages, neither
    of which is this one's to keep.

    That is precisely why the count is here rather than a comment
    asserting it cannot happen. Both guards are pinned by tests in this
    package's own suite, so weakening either fails loudly; and if one
    ever weakens in a way the tests miss, the panel says how many rows
    went uncharged instead of quietly under-reporting the cost.
    """

    @property
    def has_unchargeable_volume(self) -> bool:
        """Whether any row went uncharged.

        The renderers show the warning only when this is true. Unlike
        `IntegrityReport`, an always-visible zero would be noise rather
        than reassurance: this check ALWAYS runs -- it is a pure count
        over the trades already in hand -- so an absent warning cannot be
        confused with a check that never happened.
        """
        return self.trades_with_unchargeable_volume > 0

    significance: SignificanceReport
    """The sampling-error reading of the ADJUSTED results.

    Carried here rather than left to the caller because the interesting
    question is never "does the edge survive costs on average" -- it is
    whether an edge that was already indistinguishable from zero is still
    worth arguing about once a cost is charged against it.
    """

    @property
    def expectancy_cost_share_percent(self) -> float | None:
        """The share of the reported per-trade edge the cost consumes.

        `None` when the reported expectancy is not strictly positive: a
        share of a zero or negative edge is either undefined or a number
        whose sign flips for a reason that has nothing to do with the
        cost, and either way it would be read as "the cost ate X% of the
        profit" when there was no profit to eat.
        """
        if self.reported_expectancy is None or self.reported_expectancy <= 0.0:
            return None
        if self.mean_cost_per_trade is None:
            return None
        return 100.0 * self.mean_cost_per_trade / self.reported_expectancy

    @property
    def survives(self) -> bool | None:
        """Whether the adjusted net result is still positive.

        A FACT, not a verdict: a positive adjusted result says the
        strategy made money under this assumption, and says nothing about
        whether that result is distinguishable from zero -- which is what
        `significance` is for, and why the page prints the two together
        and declares no winner from either.
        """
        if not self.trade_count:
            return None
        return self.adjusted_net_profit > 0.0


def adjust_for_costs(
    trades: Sequence[PairedTrade], model: CostModel
) -> CostAdjustment:
    """Charge `model` against every trade and read the result twice.

    PURE: no clock, no filesystem, no I/O, so a golden test pins real
    output. Orphan-marked trades are INCLUDED, deliberately -- an orphan
    is a real position that really paid a spread and really slipped, and
    excluding it would answer a question about a run that did not happen.
    """
    reported = [trade.net for trade in trades]
    costs = [model.cost_for_volume(trade.volume) for trade in trades]
    adjusted = [net - cost for net, cost in zip(reported, costs, strict=True)]

    total_cost = math.fsum(costs)
    count = len(trades)

    return CostAdjustment(
        model=model,
        trade_count=count,
        total_cost=total_cost,
        mean_cost_per_trade=(total_cost / count) if count else None,
        reported_net_profit=math.fsum(reported),
        reported_expectancy=_mean(reported),
        reported_profit_factor=_profit_factor(reported),
        reported_win_rate_percent=_win_rate_percent(reported),
        reported_payoff_ratio=_payoff(reported),
        reported_breakeven_win_rate_percent=breakeven_win_rate_percent(_payoff(reported)),
        adjusted_net_profit=math.fsum(adjusted),
        adjusted_expectancy=_mean(adjusted),
        adjusted_profit_factor=_profit_factor(adjusted),
        adjusted_win_rate_percent=_win_rate_percent(adjusted),
        adjusted_payoff_ratio=_payoff(adjusted),
        adjusted_breakeven_win_rate_percent=breakeven_win_rate_percent(_payoff(adjusted)),
        trades_flipped_to_loss=sum(
            1
            for before, after in zip(reported, adjusted, strict=True)
            if before > 0.0 and after < 0.0
        ),
        # THE SAME DECISION `cost_for_volume()` made, asked of the same
        # object. Counting on a re-derived condition is how the tally and
        # the charge come to disagree about which rows were skipped --
        # and `can_charge()` covers the overflow case a volume-only
        # predicate cannot see.
        trades_with_unchargeable_volume=sum(
            1 for trade in trades if not model.can_charge(trade.volume)
        ),
        significance=assess_net_results(adjusted),
    )


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return math.fsum(values) / len(values)


def _win_rate_percent(values: Sequence[float]) -> float | None:
    """Share of results strictly above zero.

    A zero result stays in the denominator and joins neither side -- the
    convention `summarize_performance()` and `rtb.reporting.analysis.
    _extremes()` already share. A scratch trade is a real trade that did
    not win, so folding it into the wins would flatter the rate and
    dropping it from the denominator would flatter it further.
    """
    if not values:
        return None
    return 100.0 * sum(1 for value in values if value > 0.0) / len(values)


def _payoff(values: Sequence[float]) -> float | None:
    wins = [value for value in values if value > 0.0]
    losses = [value for value in values if value < 0.0]
    return payoff_ratio(
        math.fsum(wins) / len(wins) if wins else None,
        math.fsum(losses) / len(losses) if losses else None,
    )


def _profit_factor(values: Sequence[float]) -> float | None:
    """Sum of the winners over the MAGNITUDE of the sum of the losers.

    `None` rather than `inf` when nothing lost, for the reason
    `return_to_max_drawdown()` states: an infinite factor sorts to the
    top of any ranking, so a run with one winning trade would outrank
    every real one.
    """
    gains = math.fsum(value for value in values if value > 0.0)
    losses = math.fsum(value for value in values if value < 0.0)
    magnitude = abs(losses)
    if magnitude == 0.0:
        return None
    return gains / magnitude
