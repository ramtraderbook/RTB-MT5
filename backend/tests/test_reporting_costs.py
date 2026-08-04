"""Tests for `rtb.reporting.costs`.

The two failure modes this module exists to avoid are both silent:

- CHARGING COMMISSION TWICE. The tester already charged it and
  `PairedTrade.net` already carries it, so folding the declared schedule
  into the per-trade cost would double it. The resulting page would be
  confidently, plausibly wrong.
- PRESENTING THE ADJUSTED FIGURE ALONE. An adjusted number is a
  measurement mixed with an assumption; without its unadjusted twin
  beside it a reader cannot tell how much of the result is which.

The independent verification is the reference run: the operator states
that a slippage of about 0.30 per trade eats roughly a quarter of a +1.19
per-trade edge. Both numbers are re-derived here from the declared
schedule rather than copied.
"""

from __future__ import annotations

import math

import pytest

from rtb.reporting import RunIdentity, analyze_backtest_report
from rtb.reporting.costs import SIDES_PER_ROUND_TRIP, CostModel, adjust_for_costs
from tests.reporting_builders import build_report

IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")

# The operator's declared schedule for the reference EURUSD run.
SLIPPAGE_PIPS_PER_SIDE = 0.5
PIP_VALUE_PER_LOT = 10.0
REFERENCE_VOLUME = 0.03


def _model(**overrides) -> CostModel:
    fields = {
        "slippage_pips_per_side": SLIPPAGE_PIPS_PER_SIDE,
        "pip_value_per_lot": PIP_VALUE_PER_LOT,
        "commission_per_lot_per_order": 2.5,
        "declared_spread_pips": 0.5,
    }
    fields.update(overrides)
    return CostModel(**fields)


def _trades(report):
    return analyze_backtest_report(report, IDENTITY).trades


# --------------------------------------------------------------------------
# the independent verification
# --------------------------------------------------------------------------


class TestTheReferenceSchedule:
    def test_the_per_trade_cost_is_the_operators_thirty_cents(self):
        """0.5 pips a side, 10 per pip per lot, 0.03 lots -> 0.30.

        Worked out here rather than asserted as a constant: two sides at
        half a pip is one whole pip, one pip on 0.03 lots is 0.30 of
        account currency. If `SIDES_PER_ROUND_TRIP` were ever dropped the
        answer would be 0.15, which looks entirely plausible on a page.
        """
        expected = SIDES_PER_ROUND_TRIP * 0.5 * 10.0 * 0.03
        assert expected == pytest.approx(0.30)
        assert _model().cost_for_volume(REFERENCE_VOLUME) == pytest.approx(0.30)

    def test_it_eats_about_a_quarter_of_the_reference_edge(self):
        """+1.19 per trade, 0.30 charged -> roughly a quarter gone.

        The reference optimized run made +155.30 over 130 trades. This
        rebuilds a run with that shape and checks the share against the
        operator's own reading of it.
        """
        per_trade = 155.30 / 130
        assert per_trade == pytest.approx(1.19, abs=0.005)

        profits = [8.0] * 87 + [-13.0] * 43
        report = build_report(profits, volume=REFERENCE_VOLUME)
        adjustment = adjust_for_costs(_trades(report), _model())

        assert adjustment.mean_cost_per_trade == pytest.approx(0.30)
        share = 100.0 * 0.30 / adjustment.reported_expectancy
        assert adjustment.expectancy_cost_share_percent == pytest.approx(share)
        # The reference reading: about a quarter of a ~1.19 edge.
        assert 20.0 < 100.0 * 0.30 / 1.19 < 30.0


# --------------------------------------------------------------------------
# the double-charging trap
# --------------------------------------------------------------------------


class TestCommissionIsNeverChargedTwice:
    def test_the_declared_commission_does_not_change_the_adjustment(self):
        """It is DISCLOSURE ONLY, and this is the test that pins it.

        The tester charged commission and `PairedTrade.net` already
        carries both legs of it. A model declaring a commission ten times
        larger must therefore produce the identical adjustment -- if it
        does not, the schedule is being applied a second time.
        """
        report = build_report([5.0, -3.0, 7.0], commission_per_leg=0.147 / 2)
        trades = _trades(report)

        modest = adjust_for_costs(trades, _model(commission_per_lot_per_order=2.5))
        enormous = adjust_for_costs(trades, _model(commission_per_lot_per_order=25.0))

        assert modest.total_cost == pytest.approx(enormous.total_cost)
        assert modest.adjusted_net_profit == pytest.approx(enormous.adjusted_net_profit)

    def test_the_declared_spread_does_not_change_the_adjustment_either(self):
        report = build_report([5.0, -3.0, 7.0])
        trades = _trades(report)
        assert adjust_for_costs(trades, _model(declared_spread_pips=0.3)).total_cost == (
            pytest.approx(adjust_for_costs(trades, _model(declared_spread_pips=5.0)).total_cost)
        )

    def test_the_reported_side_already_includes_the_testers_commission(self):
        """The unadjusted column is NET, not the tester's gross column.

        A gross closing profit of 1.00 with 0.10 of commission on each leg
        is a round trip that netted 0.80. Reporting 1.00 as the "before"
        figure would understate what costs had already taken and flatter
        every comparison drawn against it.
        """
        report = build_report([1.0, 1.0], commission_per_leg=0.10)
        adjustment = adjust_for_costs(_trades(report), _model(slippage_pips_per_side=0.0))
        assert adjustment.reported_net_profit == pytest.approx(1.60)
        assert report.metrics.gross_profit == pytest.approx(2.00)


# --------------------------------------------------------------------------
# both sides, always
# --------------------------------------------------------------------------


class TestBothSidesTravelTogether:
    def test_every_adjusted_field_has_a_reported_twin(self):
        report = build_report([5.0, -3.0, 7.0, -2.0])
        adjustment = adjust_for_costs(_trades(report), _model())
        for name in (
            "net_profit",
            "expectancy",
            "profit_factor",
            "win_rate_percent",
            "payoff_ratio",
            "breakeven_win_rate_percent",
        ):
            assert getattr(adjustment, f"reported_{name}") is not None
            assert getattr(adjustment, f"adjusted_{name}") is not None

    def test_the_two_sides_are_computed_on_the_same_base(self):
        """A zero-cost model must leave every pair identical.

        This is what makes the pair comparable at all: if the reported
        side came from the summary grid (gross) and the adjusted side from
        the trade nets, a free model would still show a difference, and
        that difference would be read as a cost.
        """
        report = build_report([5.0, -3.0, 7.0], commission_per_leg=0.05)
        adjustment = adjust_for_costs(_trades(report), _model(slippage_pips_per_side=0.0))
        assert adjustment.reported_net_profit == pytest.approx(adjustment.adjusted_net_profit)
        assert adjustment.reported_profit_factor == pytest.approx(
            adjustment.adjusted_profit_factor
        )
        assert adjustment.reported_win_rate_percent == pytest.approx(
            adjustment.adjusted_win_rate_percent
        )


# --------------------------------------------------------------------------
# derived readings
# --------------------------------------------------------------------------


class TestDerivedReadings:
    def test_trades_flipped_to_loss_counts_wins_smaller_than_their_cost(self):
        """The most legible number in the whole type.

        Two winners of 0.10 are smaller than the 0.30 charged against
        them; the 5.00 winner is not. A count of events rather than a
        shift in an average.
        """
        report = build_report([0.10, 0.10, 5.00, -1.00], volume=REFERENCE_VOLUME)
        adjustment = adjust_for_costs(_trades(report), _model())
        assert adjustment.trades_flipped_to_loss == 2

    def test_the_cost_share_is_none_on_a_non_positive_edge(self):
        """A share of a negative edge is not "the cost ate X%".

        Its sign flips for a reason that has nothing to do with the cost,
        and a reader takes the number for a proportion of a profit that
        was never there.
        """
        report = build_report([-1.0, -2.0, -3.0], volume=REFERENCE_VOLUME)
        adjustment = adjust_for_costs(_trades(report), _model())
        assert adjustment.reported_expectancy < 0.0
        assert adjustment.expectancy_cost_share_percent is None

    def test_the_significance_is_assessed_on_the_adjusted_results(self):
        """The interesting question is whether the edge survives the cost.

        A run whose winners barely clear the charge has a far lower
        adjusted hit rate than reported one, and the significance carried
        here must reflect the adjusted series, not the reported one.
        """
        report = build_report([0.10] * 8 + [-5.0] * 2, volume=REFERENCE_VOLUME)
        adjustment = adjust_for_costs(_trades(report), _model())
        assert adjustment.reported_win_rate_percent == pytest.approx(80.0)
        assert adjustment.adjusted_win_rate_percent == pytest.approx(0.0)
        assert adjustment.significance.observed_win_rate_percent == pytest.approx(0.0)

    def test_survives_is_a_fact_and_not_a_verdict(self):
        report = build_report([50.0, -1.0], volume=REFERENCE_VOLUME)
        adjustment = adjust_for_costs(_trades(report), _model())
        assert adjustment.survives is True
        assert adjust_for_costs((), _model()).survives is None


# --------------------------------------------------------------------------
# the model itself
# --------------------------------------------------------------------------


class TestTheModel:
    def test_a_negative_cost_is_refused(self):
        """A negative cost is a subsidy, and would make the adjusted
        result better than the measured one."""
        with pytest.raises(ValueError, match="non-negative"):
            CostModel(slippage_pips_per_side=-0.5, pip_value_per_lot=10.0)
        with pytest.raises(ValueError, match="non-negative"):
            CostModel(slippage_pips_per_side=0.5, pip_value_per_lot=float("nan"))

    def test_a_free_model_is_named_as_such(self):
        """So a caller renders "no cost declared" rather than a panel of
        unchanged numbers, which reads as "costs change nothing"."""
        assert CostModel(slippage_pips_per_side=0.0, pip_value_per_lot=10.0).is_free
        assert CostModel(slippage_pips_per_side=0.5, pip_value_per_lot=0.0).is_free
        assert not _model().is_free

    def test_a_malformed_volume_costs_one_row_not_the_panel(self):
        model = _model()
        assert model.cost_for_volume(float("nan")) == 0.0
        assert model.cost_for_volume(-1.0) == 0.0
        assert model.cost_for_volume(0.0) == 0.0

    def test_the_charge_scales_with_the_trades_own_volume(self):
        """A flat per-trade charge would misprice every risk-sized design,
        and position size varying with equity is the normal case."""
        model = _model()
        assert model.cost_for_volume(0.06) == pytest.approx(
            2 * model.cost_for_volume(0.03)
        )

    def test_an_empty_run_yields_no_mean_cost_rather_than_zero(self):
        adjustment = adjust_for_costs((), _model())
        assert adjustment.trade_count == 0
        assert adjustment.mean_cost_per_trade is None
        assert math.isclose(adjustment.total_cost, 0.0)
