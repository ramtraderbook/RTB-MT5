"""JSON shapes shared by more than one page.

Two renderers embed the same two value types -- the backtest page and the
comparison page both carry a `SignificanceReport`, and both carry a
`CostAdjustment`. When each spelled its own dictionary the two drifted
within a single change: one page gained `margin_in_standard_errors` and
the other did not, so the same run reported an edge in standard errors on
one surface and nowhere on the other.

The failure is the same one `rtb.reports_root` exists to prevent one
layer down, and it has the same remedy: ONE definition of the shape,
imported by every renderer that needs it. A field added here reaches both
pages or neither.

These functions are the boundary where a frozen Python value becomes
JSON, and nothing else: no formatting, no rounding, no derivation. `None`
travels as `null` and the JavaScript formatters render it as an em dash,
which is the contract `rtb.reporting.models` states.
"""

from __future__ import annotations

from rtb.reporting.costs import CostAdjustment, CostModel
from rtb.reporting.search_cost import SearchCostReport
from rtb.reporting.significance import SignificanceReport

__all__ = [
    "adjustment_payload",
    "cost_model_payload",
    "search_cost_payload",
    "significance_payload",
]


def search_cost_payload(report: SearchCostReport) -> dict[str, object]:
    """`SearchCostReport` as the page reads it.

    `measurable` and `charged` both travel, and they are NOT redundant:
    the panel has three no-figure states to distinguish and re-deriving
    either from null checks in the page script would put the decision in
    two places, which is the drift `significance_payload()` documents
    below for itself.

    Probabilities are handed over as probabilities, not percentages. The
    page script owns its own formatting and multiplies at the render
    boundary, exactly as the terminal block does -- converting here would
    make the payload's units disagree with `rtb.analytics.sharpe`, which
    is the module a reader checks the arithmetic against.
    """
    return {
        "verdict": report.verdict.value,
        "trade_count": report.trade_count,
        "trial_count": report.trial_count,
        "sharpe_per_trade": report.sharpe_per_trade,
        "undeflated_confidence": report.undeflated_confidence,
        "selection_bar": report.selection_bar,
        "deflated_confidence": report.deflated_confidence,
        # Travels with the number so omitting the caveat is a deliberate
        # act rather than an oversight. Not enforcement -- nothing stops
        # a renderer from reading the figure and ignoring this.
        "approximate": report.approximate,
        "measurable": report.measurable,
        "charged": report.charged,
        # The affirmative-mark predicate, spelled once in Python so the
        # page script cannot re-derive it from a threshold of its own.
        "confident": report.confident,
    }


def significance_payload(report: SignificanceReport) -> dict[str, object]:
    """`SignificanceReport` as the page reads it.

    `measurable` is carried EXPLICITLY rather than left for the script to
    re-derive from three null checks. Whether the whole panel renders as
    an absence is a decision, and a decision spelled once in Python is a
    decision a golden file pins; spelled in two page scripts it is a
    decision that can disagree with itself.
    """
    return {
        "trade_count": report.trade_count,
        "win_count": report.win_count,
        "observed_win_rate_percent": report.observed_win_rate_percent,
        "payoff_ratio": report.payoff_ratio,
        "breakeven_win_rate_percent": report.breakeven_win_rate_percent,
        "margin_percentage_points": report.margin_percentage_points,
        "standard_error_percentage_points": report.standard_error_percentage_points,
        "margin_in_standard_errors": report.margin_in_standard_errors,
        "confidence_low_percent": report.confidence_low_percent,
        "confidence_high_percent": report.confidence_high_percent,
        "confidence_level_percent": report.confidence_level_percent,
        "normal_approximation_adequate": report.normal_approximation_adequate,
        "crosses_breakeven": report.crosses_breakeven,
        # The three-state conclusion. `crosses_breakeven` travels too
        # because it is the raw fact, but a renderer must branch on
        # THIS: an interval can miss the requirement from either side
        # and the boolean cannot say which.
        "verdict": report.verdict.value if report.verdict is not None else None,
        "measurable": report.measurable,
    }


def cost_model_payload(model: CostModel) -> dict[str, object]:
    """The DECLARED assumption, rendered so the operator can check it.

    Every field travels, including the two the adjustment never
    multiplies by. `commission_per_lot_per_order` and
    `declared_spread_pips` are disclosure: they tell the reader what the
    report believes is already inside the tester's numbers, which is the
    only defence against the same cost being charged twice -- once by MT5
    and once by this package.
    """
    return {
        "slippage_pips_per_side": model.slippage_pips_per_side,
        "pip_value_per_lot": model.pip_value_per_lot,
        "commission_per_lot_per_order": model.commission_per_lot_per_order,
        "declared_spread_pips": model.declared_spread_pips,
        "is_free": model.is_free,
    }


def adjustment_payload(adjustment: CostAdjustment) -> dict[str, object]:
    """`CostAdjustment` as the page reads it.

    BOTH SIDES OF EVERY QUANTITY travel together -- `reported_*` beside
    `adjusted_*` -- because that pairing is what makes the panel honest,
    and a payload that carried only the adjusted half would leave the
    rendering discipline as the only thing preventing an assumption from
    being presented as a measurement.
    """
    return {
        "model": cost_model_payload(adjustment.model),
        "trade_count": adjustment.trade_count,
        "total_cost": adjustment.total_cost,
        "mean_cost_per_trade": adjustment.mean_cost_per_trade,
        "reported_net_profit": adjustment.reported_net_profit,
        "reported_expectancy": adjustment.reported_expectancy,
        "reported_profit_factor": adjustment.reported_profit_factor,
        "reported_win_rate_percent": adjustment.reported_win_rate_percent,
        "reported_payoff_ratio": adjustment.reported_payoff_ratio,
        "reported_breakeven_win_rate_percent": (
            adjustment.reported_breakeven_win_rate_percent
        ),
        "adjusted_net_profit": adjustment.adjusted_net_profit,
        "adjusted_expectancy": adjustment.adjusted_expectancy,
        "adjusted_profit_factor": adjustment.adjusted_profit_factor,
        "adjusted_win_rate_percent": adjustment.adjusted_win_rate_percent,
        "adjusted_payoff_ratio": adjustment.adjusted_payoff_ratio,
        "adjusted_breakeven_win_rate_percent": (
            adjustment.adjusted_breakeven_win_rate_percent
        ),
        "trades_flipped_to_loss": adjustment.trades_flipped_to_loss,
        # A SHORTFALL IN THE CHARGE, not a property of the strategy. Both
        # the count and the boolean travel: the pages render the warning
        # off the boolean, and the sentence quotes the count.
        "trades_with_unchargeable_volume": adjustment.trades_with_unchargeable_volume,
        "has_unchargeable_volume": adjustment.has_unchargeable_volume,
        "expectancy_cost_share_percent": adjustment.expectancy_cost_share_percent,
        "survives": adjustment.survives,
        "significance": significance_payload(adjustment.significance),
    }
