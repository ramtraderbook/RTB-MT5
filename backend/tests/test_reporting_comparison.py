"""Tests for `rtb.reporting.comparison` and its page.

Three rules, each pinned because breaking any of them produces a page
that still renders and lies:

1. A DELTA HAS A DIRECTION. More drawdown is worse. A page that paints
   every increase green states, in the only language a colour has, that a
   strategy which now waits three years longer for a new equity high has
   improved.
2. A DELTA HAS A SIZE. `+92.45` is transformative or noise depending on
   the account, and the report is the only place that knows.
3. NO WINNER IS DECLARED. On the real run this was built against, the
   variant more than triples its return-on-drawdown ratio and its edge is
   still not distinguishable from zero.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime

import pytest

from rtb.analytics.performance import PerformanceSummary
from rtb.reporting import RunIdentity, analyze_backtest_report
from rtb.reporting.comparison import (
    DIRECTION_HIGHER_IS_BETTER,
    DIRECTION_LOWER_IS_BETTER,
    DIRECTION_NEUTRAL,
    METRIC_SPECS,
    build_comparison,
)
from rtb.reporting.costs import CostModel
from rtb.reporting.html_comparison import build_comparison_payload, render_comparison_page
from rtb.tester.report import BacktestMetrics, BacktestReport
from tests.reporting_builders import build_report

CLOCK = datetime(2026, 8, 4, 12, 0, 0)
IDENTITY = RunIdentity(
    symbol="EURUSD", period="D1", candidate_id="cand-001", currency="USD"
)


def _analysis(profits, **kwargs):
    return analyze_backtest_report(build_report(profits, **kwargs), IDENTITY)


def _comparison(base_profits, variant_profits, *, cost_model=None, **kwargs):
    return build_comparison(
        _analysis(base_profits, **kwargs),
        _analysis(variant_profits, **kwargs),
        identity=IDENTITY,
        base_label="Base",
        variant_label="Optimizada",
        cost_model=cost_model,
    )


def _row(report, field):
    for row in report.rows:
        if row.field == field:
            return row
    raise AssertionError(f"no row for {field!r}")


# --------------------------------------------------------------------------
# every field, and only the declared directions
# --------------------------------------------------------------------------


class TestTheSpecCoversEveryField:
    def test_every_performance_summary_field_has_a_spec(self):
        """A field added upstream and forgotten here vanishes from the
        page silently, which is the one failure a comparison must not
        have: its claim is that it shows every measured quantity.
        """
        declared = {spec.field for spec in METRIC_SPECS}
        actual = {field.name for field in dataclasses.fields(PerformanceSummary)}
        assert declared == actual

    def test_no_field_is_specified_twice(self):
        fields = [spec.field for spec in METRIC_SPECS]
        assert len(fields) == len(set(fields))

    def test_every_spec_has_a_copy_key(self):
        from rtb.reporting.copy_es import COPY

        for spec in METRIC_SPECS:
            assert isinstance(COPY.get(spec.key), str), spec.key


class TestDirectionIsDeclaredNotInferred:
    def test_drawdown_and_stagnation_are_lower_is_better(self):
        by_field = {spec.field: spec for spec in METRIC_SPECS}
        for field in ("max_drawdown", "max_drawdown_percent", "max_stagnation_days"):
            assert by_field[field].direction == DIRECTION_LOWER_IS_BETTER

    def test_counts_and_timestamps_carry_no_direction(self):
        """More trades is not better and not worse: it is a different
        strategy. A direction here would let a rule that simply trades
        more often read as an improvement."""
        by_field = {spec.field: spec for spec in METRIC_SPECS}
        for field in (
            "trade_count",
            "deal_count",
            "first_trade_at",
            "last_trade_at",
            "balance_series_starts_at",
            "balance_series_ends_at",
        ):
            assert by_field[field].direction == DIRECTION_NEUTRAL

    def test_the_two_negative_fields_are_higher_is_better(self):
        """MEASURED, not assumed: MT5 reports gross loss and average loss
        as NEGATIVE numbers, so a larger value is a smaller loss.

        Pinned against a real report rather than a constant, because the
        sign convention is a fact about the parser's output and a change
        there would silently invert two rows.
        """
        analysis = _analysis([10.0, -20.0, 15.0])
        assert analysis.summary.gross_loss < 0.0
        assert analysis.summary.average_loss < 0.0

        by_field = {spec.field: spec for spec in METRIC_SPECS}
        assert by_field["gross_loss"].direction == DIRECTION_HIGHER_IS_BETTER
        assert by_field["average_loss"].direction == DIRECTION_HIGHER_IS_BETTER
        assert by_field["gross_loss"].sign_convention == "negative"

    def test_a_worse_drawdown_is_marked_as_a_deterioration(self):
        """The rule in action: the delta is POSITIVE and `improved` is
        False, which is the whole point of separating the two."""
        report = _comparison([10.0, -5.0], [10.0, -5.0], max_drawdown=100.0)
        deeper = build_comparison(
            _analysis([10.0, -5.0], max_drawdown=100.0),
            _analysis([10.0, -5.0], max_drawdown=400.0),
            identity=IDENTITY,
            base_label="Base",
            variant_label="Optimizada",
        )
        row = _row(deeper, "max_drawdown")
        assert row.delta == pytest.approx(300.0)
        assert row.delta > 0.0
        assert row.improved is False
        assert _row(report, "max_drawdown").improved is None  # no change

    def test_a_neutral_metric_is_never_marked_improved(self):
        report = _comparison([10.0], [10.0, 10.0, 10.0])
        row = _row(report, "trade_count")
        assert row.delta == pytest.approx(2.0)
        assert row.improved is None


# --------------------------------------------------------------------------
# a delta has a size
# --------------------------------------------------------------------------


class TestDeltasCarryTheirSize:
    def test_currency_rows_are_sized_against_the_account(self):
        """The encargo's own example: +92.45 on a 100 000 account over
        seven years is 0.09%, and a page showing only the absolute figure
        cannot say so."""
        base = _analysis([62.85])
        variant = _analysis([155.30])
        report = build_comparison(
            base, variant, base_label="Base", variant_label="Optimizada"
        )
        row = _row(report, "net_profit")
        assert row.delta == pytest.approx(92.45)
        assert report.account_reference == pytest.approx(100_000.0)
        assert row.relative_to_account_percent == pytest.approx(0.09245, abs=1e-5)

    def test_the_account_reference_is_derived_from_the_run(self):
        """DERIVED BEFORE DECLARED. `final_balance - net_profit` is the
        level this run actually started from; a declared deposit is a
        claim nothing here can check."""
        declared = RunIdentity(deposit=1.0)
        report = build_comparison(
            _analysis([10.0]),
            _analysis([20.0]),
            identity=declared,
            base_label="Base",
            variant_label="Optimizada",
        )
        assert report.account_reference == pytest.approx(100_000.0)

    def test_a_declared_deposit_is_the_fallback_when_nothing_is_derivable(self):
        """A report with no balance series at all -- no deals AND no
        opening row -- leaves nothing to derive from.

        Both halves are needed: an empty deal list still yields a
        `final_balance` when the report carries an opening balance row,
        which is the normal shape and is why the derivation almost always
        wins.
        """
        bare = BacktestReport(
            metrics=BacktestMetrics(
                total_net_profit=0.0,
                gross_profit=0.0,
                gross_loss=0.0,
                profit_factor=1.0,
                expected_payoff=0.0,
                total_trades=0,
                max_drawdown=0.0,
                max_drawdown_percent=0.0,
                total_deals=0,
            ),
            deals=(),
        )
        identity = RunIdentity(deposit=5_000.0)
        empty = analyze_backtest_report(bare, identity)
        report = build_comparison(
            empty,
            empty,
            identity=identity,
            base_label="Base",
            variant_label="Optimizada",
        )
        assert report.base.summary.final_balance is None
        assert report.account_reference == pytest.approx(5_000.0)

    def test_a_relative_change_uses_the_magnitude_of_a_negative_base(self):
        """Dividing by a SIGNED reference flips the sign of every
        improvement on a negative base -- which for `gross_loss`, one of
        the two negative fields, paints a genuinely smaller loss as a
        deterioration."""
        report = build_comparison(
            _analysis([10.0, -100.0]),
            _analysis([10.0, -50.0]),
            base_label="Base",
            variant_label="Optimizada",
        )
        row = _row(report, "gross_loss")
        assert row.base == pytest.approx(-100.0)
        assert row.delta == pytest.approx(50.0)
        assert row.relative_to_base_percent == pytest.approx(50.0)
        assert row.improved is True

    def test_a_zero_base_yields_no_relative_change(self):
        """An infinite percentage is a worse answer than an absent one."""
        report = build_comparison(
            _analysis([10.0]),
            _analysis([10.0, 5.0]),
            base_label="Base",
            variant_label="Optimizada",
        )
        row = _row(report, "gross_loss")
        assert row.base == pytest.approx(0.0)
        assert row.relative_to_base_percent is None

    def test_a_timestamp_row_carries_text_and_no_delta(self):
        report = _comparison([10.0], [10.0])
        row = _row(report, "first_trade_at")
        assert row.base_text is not None
        assert row.delta is None
        assert row.relative_to_base_percent is None


# --------------------------------------------------------------------------
# comparability
# --------------------------------------------------------------------------


class TestTheTwoSidesAreComparable:
    def test_the_histograms_share_one_set_of_bins(self):
        """Binning the two independently gives them different widths and
        origins, so a reader comparing the shapes compares the binning as
        much as the data."""
        report = _comparison([1.0, 2.0, 3.0], [-50.0, 60.0, 5.0])
        assert len(report.base_histogram) == len(report.variant_histogram)
        for left, right in zip(
            report.base_histogram, report.variant_histogram, strict=True
        ):
            assert left.low == pytest.approx(right.low)
            assert left.high == pytest.approx(right.high)

    def test_every_trade_lands_in_exactly_one_shared_bin(self):
        base = [1.0, 2.0, 3.0]
        variant = [-50.0, 60.0, 5.0]
        report = _comparison(base, variant)
        assert sum(item.count for item in report.base_histogram) == len(base)
        assert sum(item.count for item in report.variant_histogram) == len(variant)

    def test_identical_results_produce_identical_histograms(self):
        report = _comparison([1.0, -1.0, 2.0], [1.0, -1.0, 2.0])
        assert [item.count for item in report.base_histogram] == [
            item.count for item in report.variant_histogram
        ]

    def test_two_runs_with_no_trades_produce_no_histogram_rather_than_raising(self):
        report = _comparison([], [])
        assert report.base_histogram == ()
        assert report.variant_histogram == ()


# --------------------------------------------------------------------------
# no verdict
# --------------------------------------------------------------------------


class TestNoWinnerIsDeclared:
    def test_the_report_carries_no_aggregate_judgement(self):
        """`improved` is scoped to a single metric and nothing sums them.

        Fourteen coloured cells let the reader weigh the trade-off, which
        is a judgement the report is not entitled to make for them.
        """
        report = _comparison([10.0, -5.0], [30.0, -1.0])
        names = {field.name for field in dataclasses.fields(report)}
        for forbidden in ("winner", "better", "verdict", "recommended", "improved"):
            assert forbidden not in names

    def test_the_page_never_names_a_winner(self):
        report = _comparison([10.0, -5.0], [30.0, -1.0])
        page = render_comparison_page(report, generated_at=CLOCK)
        lowered = page.lower()
        # The Spanish copy deliberately contains "declara ganadora" only
        # in the sentence stating that it does NOT.
        assert "no declara ganadora" in lowered
        assert "sin declarar ganadora" in lowered

    def test_the_field_names_do_not_assert_an_improvement(self):
        """`base`/`variant` rather than `before`/`after` or
        `original`/`optimized`: nothing here establishes that the variant
        came later or that it is better."""
        report = _comparison([10.0], [20.0])
        names = {field.name for field in dataclasses.fields(report)}
        assert "base" in names and "variant" in names
        assert "before" not in names and "after" not in names


# --------------------------------------------------------------------------
# the page
# --------------------------------------------------------------------------


class TestThePage:
    def test_rendering_is_pure_given_a_fixed_clock(self):
        report = _comparison([10.0, -5.0], [30.0, -1.0])
        assert render_comparison_page(report, generated_at=CLOCK) == (
            render_comparison_page(report, generated_at=CLOCK)
        )

    def test_the_payload_carries_both_sides_of_every_cost_figure(self):
        model = CostModel(slippage_pips_per_side=0.5, pip_value_per_lot=10.0)
        report = _comparison([10.0, -5.0], [30.0, -1.0], cost_model=model)
        payload = build_comparison_payload(report, CLOCK)
        for side in ("base", "variant"):
            block = payload["costs"][side]
            assert "reported_net_profit" in block
            assert "adjusted_net_profit" in block

    def test_a_free_model_produces_no_adjustment_to_carry(self):
        """Declaring a zero cost is not the same as charging one.

        Computing the adjustment anyway emits two full tables of numbers
        identical to their unadjusted twins, which every renderer then
        correctly declines to draw -- a payload block nothing reads. The
        MODEL stays on the report so a surface can still say "one was
        declared and it charges nothing".
        """
        free = CostModel(slippage_pips_per_side=0.0, pip_value_per_lot=10.0)
        report = _comparison([10.0, -5.0], [30.0, -1.0], cost_model=free)
        assert report.cost_model is free
        assert report.base_costs is None
        assert report.variant_costs is None
        assert build_comparison_payload(report, CLOCK)["costs"] is None

    def test_the_cost_block_is_absent_when_nothing_was_declared(self):
        """An absent panel says "nobody stated an assumption"; a panel of
        unchanged numbers says "costs make no difference"."""
        payload = build_comparison_payload(_comparison([10.0], [20.0]), CLOCK)
        assert payload["costs"] is None

    def test_the_source_links_reach_the_payload(self):
        payload = build_comparison_payload(
            _comparison([10.0], [20.0]),
            CLOCK,
            base_page_url="base-backtest-1.html",
            variant_page_url="../other/opt.html",
        )
        assert payload["base_page_url"] == "base-backtest-1.html"
        assert payload["variant_page_url"] == "../other/opt.html"

    def test_the_page_links_back_to_the_index(self):
        """A report an operator cannot navigate away from is a loose
        file. The link is relative so it resolves both from disk and
        through rtb.api."""
        page = render_comparison_page(_comparison([10.0], [20.0]), generated_at=CLOCK)
        assert 'href="../index.html"' in page

    def test_every_row_reaches_the_payload(self):
        payload = build_comparison_payload(_comparison([10.0], [20.0]), CLOCK)
        assert len(payload["rows"]) == len(METRIC_SPECS)
