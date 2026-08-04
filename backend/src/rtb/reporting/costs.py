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
]

SIDES_PER_ROUND_TRIP = 2
"""A round trip fills twice -- once to open, once to close.

Named because the factor is the single most likely place for this
calculation to be quietly wrong by a factor of two, and a bare `2 *` in
the expression documents nothing. The declared slippage is per SIDE, so a
declared 0.5 pips costs one whole pip over a completed trade.
"""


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

    def cost_for_volume(self, volume: float) -> float:
        """This model's charge for one round trip of `volume` lots.

        Always non-negative, and zero for a non-finite or negative volume
        rather than raising: a malformed volume on one row must cost that
        row's adjustment, never the whole panel.

        FOLLOW-UP, NOT CLOSED. That fallback under-charges in the
        FLATTERING direction and nothing counts how often it fired, so a
        run with corrupted volumes would show an adjusted column barely
        distinguishable from its reported twin and read as "costs make no
        difference". Left open deliberately rather than fixed blind:
        closing it means a counter on `CostAdjustment` and a line on two
        surfaces, and the case is currently unreachable -- every volume
        here comes from `rtb.tester.report`, which parses and validates
        it. Raised by an adversarial review round and recorded here so
        the next change to this file finds it.
        """
        if not math.isfinite(volume) or volume <= 0.0:
            return 0.0
        return (
            SIDES_PER_ROUND_TRIP
            * self.slippage_pips_per_side
            * self.pip_value_per_lot
            * volume
        )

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
