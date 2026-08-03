"""Tests for `rtb.reporting` -- the operator CLI block and the
self-contained HTML report.

Structured around the failure modes the package exists to prevent rather
than around its module list, so a test that fails names a defect:

- a value that is NOT MEASURABLE must never render as a zero;
- an analysis that COULD NOT RUN must never read as "nothing found";
- a degenerate input (no trades, one trade, every trade identical) must
  produce a report rather than a `ZeroDivisionError`;
- the embedded payload must not be able to terminate its own `<script>`;
- the CLI block must survive the cp1252 console it is printed to;
- rendering must be a PURE function of its inputs plus an injected clock.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest

from rtb.reporting import (
    OrphanPolicy,
    ReportWriter,
    RunIdentity,
    analyze_backtest_report,
    breakeven_win_rate_percent,
    build_histogram,
    format_measurement,
    harvest_rejected_orders,
    payoff_ratio,
    reconcile_decisions,
    render_backtest_page,
    render_grid_page,
)
from rtb.reporting.analysis import _streaks
from rtb.reporting.assets import (
    DEFAULT_THEME,
    AssetsUnavailableError,
    available_themes,
    load_page_assets,
)
from rtb.reporting.document import (
    CSS_SLOT,
    JS_SLOT,
    PAYLOAD_SLOT,
    embed_json,
    inject_assets,
)
from rtb.reporting.integrity import (
    THRESHOLD_DECLARED,
    THRESHOLD_ROBUST_MEDIAN,
    UNAVAILABLE_DEGENERATE_MEDIAN,
    UNAVAILABLE_TOO_FEW_TRADES,
)
from rtb.reporting.models import GridPoint, GridSummary
from rtb.reporting.sink import scan_reports
from rtb.reporting.trades import build_balance_curve
from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal

CLOCK = datetime(2026, 8, 3, 12, 0, 0)


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------


def _deal(
    *,
    day: int,
    ticket: int,
    direction: str,
    deal_type: str,
    price: float,
    profit: float,
    balance: float,
    volume: float = 0.1,
    commission: float = 0.0,
    swap: float = 0.0,
    month: int = 1,
) -> TesterDeal:
    return TesterDeal(
        time=datetime(2024, month, day),
        deal=ticket,
        symbol="EURUSD",
        type=deal_type,
        direction=direction,
        volume=volume,
        price=price,
        order=ticket,
        commission=commission,
        swap=swap,
        profit=profit,
        balance=balance,
        comment="",
    )


def _report(deals: list[TesterDeal], *, trades: int, net: float = 0.0) -> BacktestReport:
    """A report whose summary grid AGREES with its deal rows.

    `trade_count` and `closing_profits` are cross-checked by
    `summarize_performance()`, so a fixture that disagreed would fail
    inside the code under test for a reason that has nothing to do with
    the behaviour being exercised.
    """
    return BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=net,
            gross_profit=sum(d.profit for d in deals if d.profit > 0),
            gross_loss=sum(d.profit for d in deals if d.profit < 0),
            profit_factor=1.0,
            expected_payoff=net / trades if trades else 0.0,
            total_trades=trades,
            max_drawdown=10.0,
            max_drawdown_percent=0.1,
            total_deals=len(deals),
        ),
        deals=tuple(deals),
        opening_balance=10_000.0,
        opening_balance_at=datetime(2024, 1, 1),
    )


def _round_trip(number: int, *, profit: float, entry_day: int, exit_day: int) -> list[TesterDeal]:
    balance = 10_000.0 + profit * number
    return [
        _deal(
            day=entry_day,
            ticket=number * 2,
            direction="in",
            deal_type="buy",
            price=1.1,
            profit=0.0,
            balance=balance - profit,
        ),
        _deal(
            day=exit_day,
            ticket=number * 2 + 1,
            direction="out",
            deal_type="sell",
            price=1.2,
            profit=profit,
            balance=balance,
        ),
    ]


IDENTITY = RunIdentity(
    symbol="EURUSD",
    period="D1",
    candidate_id="cand-001",
    stage="in-sample",
    in_sample_from="2024-01-01",
    in_sample_to="2024-12-31",
)


# --------------------------------------------------------------------------
# derived statistics
# --------------------------------------------------------------------------


class TestPayoffAndBreakeven:
    def test_breakeven_is_the_inverse_of_one_plus_the_payoff(self) -> None:
        # Verified independently of the implementation: a payoff of
        # 0.4276 requires 1/(1+0.4276) = 70.04% to break even, which is
        # the figure the approved D1 report quotes as 70.0%.
        ratio = payoff_ratio(14.8925, -34.8248)
        assert ratio == pytest.approx(0.42764, abs=1e-5)
        assert breakeven_win_rate_percent(ratio) == pytest.approx(70.04, abs=0.01)

    def test_a_run_with_no_losing_trade_has_no_payoff_ratio(self) -> None:
        # `None`, never `inf`: an infinite ratio sorts to the top of any
        # ranking, so a strategy that took one winning trade and never
        # lost would outrank every real one.
        assert payoff_ratio(10.0, 0.0) is None
        assert payoff_ratio(10.0, None) is None
        assert breakeven_win_rate_percent(None) is None


class TestHistogram:
    def test_no_trades_produces_no_bins(self) -> None:
        assert build_histogram([]) == ()

    def test_a_single_trade_does_not_divide_by_a_zero_width(self) -> None:
        # The degenerate case the encargo names: one observation makes
        # the range zero, and an equal-width binning divides by it.
        bins = build_histogram([12.5])
        assert len(bins) == 1
        assert (bins[0].low, bins[0].high, bins[0].count) == (12.5, 12.5, 1)

    def test_every_trade_sharing_one_net_collapses_to_one_bin(self) -> None:
        bins = build_histogram([-4.0, -4.0, -4.0, -4.0])
        assert len(bins) == 1
        assert bins[0].count == 4

    def test_the_maximum_lands_in_the_last_bin_and_is_never_dropped(self) -> None:
        bins = build_histogram([0.0, 10.0], bins=4)
        assert sum(b.count for b in bins) == 2
        assert bins[-1].count == 1


class TestStreaks:
    def test_a_scratch_trade_breaks_both_streaks_and_starts_neither(self) -> None:
        # A zero-net trade is a real trade that neither won nor lost;
        # folding it into either run would report a streak longer than
        # the one that happened.
        assert _streaks([1.0, 1.0, 0.0, 1.0]) == (2, 0)
        assert _streaks([-1.0, -1.0, 0.0, -1.0, -1.0, -1.0]) == (0, 3)


# --------------------------------------------------------------------------
# orphan policy -- the threshold must never be magic
# --------------------------------------------------------------------------


class TestOrphanPolicy:
    def test_a_declared_bound_is_used_verbatim(self) -> None:
        threshold, kind, median, unavailable = OrphanPolicy.declared(3.0).resolve([1.0] * 20)
        assert (threshold, kind, median, unavailable) == (3.0, THRESHOLD_DECLARED, None, None)

    def test_a_non_positive_declared_bound_is_refused(self) -> None:
        # It would classify every trade as an orphan.
        with pytest.raises(ValueError, match="must be positive"):
            OrphanPolicy.declared(0.0)

    def test_the_robust_fallback_is_five_times_the_median(self) -> None:
        holds = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 400.0]
        threshold, kind, median, unavailable = OrphanPolicy().resolve(holds)
        assert kind == THRESHOLD_ROBUST_MEDIAN
        assert unavailable is None
        assert median == pytest.approx(5.5)
        assert threshold == pytest.approx(27.5)

    def test_too_few_trades_reports_unavailable_never_no_orphans(self) -> None:
        # The direction is the whole point: a median over four trades is
        # noise, and a noisy threshold that happens to find nothing would
        # read as a clean bill of health.
        threshold, _, _, unavailable = OrphanPolicy().resolve([1.0, 2.0, 3.0, 4.0])
        assert threshold is None
        assert unavailable == UNAVAILABLE_TOO_FEW_TRADES

    def test_a_zero_median_cannot_scale_and_reports_unavailable(self) -> None:
        threshold, _, median, unavailable = OrphanPolicy().resolve([0.0] * 12)
        assert threshold is None
        assert median == 0.0
        assert unavailable == UNAVAILABLE_DEGENERATE_MEDIAN

    def test_the_analysis_layer_never_produces_prose(self) -> None:
        # Every user-visible sentence must come from `copy_es`; an
        # English explanation emitted here printed English into the
        # middle of a Spanish operator report.
        for value in OrphanPolicy().resolve([1.0] * 12):
            assert not (isinstance(value, str) and " " in value)


# --------------------------------------------------------------------------
# journal harvesting -- the detector that found the defect
# --------------------------------------------------------------------------


class TestRejectedOrderHarvest:
    JOURNAL = (
        "LI\t2\t09:22:34.042\tCore 01\t2017.10.18 00:00:00   "
        "failed market buy 0.03 EURUSD sl: 1.16380 [Market closed]\n"
        "LI\t2\t09:22:35.100\tCore 01\t2018.03.27 00:01:00   "
        "failed market sell 0.02 EURUSD, close #2 buy 0.02 EURUSD 1.22859 [Market closed]\n"
        "LI\t2\t09:22:36.000\tCore 01\t2018.06.28 00:01:00   "
        "failed instant buy 1.5 GBPUSD.pro [Not enough money]\n"
    )

    def test_the_close_fragment_is_what_separates_an_exit_from_an_entry(self) -> None:
        # A rejected EXIT is strictly worse than a rejected entry: it
        # leaves the position open past the signal meant to close it.
        orders = harvest_rejected_orders(self.JOURNAL)
        assert [order.is_exit for order in orders] == [False, True, False]

    def test_the_symbol_never_swallows_the_comma_before_close(self) -> None:
        # The defect this pins: a greedy `\\S+` for the symbol consumed
        # `EURUSD,` and every exit rejection then read as an entry.
        exit_order = harvest_rejected_orders(self.JOURNAL)[1]
        assert exit_order.is_exit is True
        assert exit_order.operation == "sell"
        assert exit_order.volume == pytest.approx(0.02)

    def test_the_reason_is_matched_by_shape_not_by_a_known_vocabulary(self) -> None:
        # A closed vocabulary would silently harvest nothing against a
        # broker that words its journal differently -- and nothing is
        # also what a healthy run looks like.
        assert harvest_rejected_orders(self.JOURNAL)[2].reason == "Not enough money"

    def test_a_journal_with_no_rejections_yields_an_empty_tuple(self) -> None:
        assert harvest_rejected_orders("nothing interesting here\n") == ()

    def test_one_malformed_date_does_not_destroy_the_whole_harvest(self) -> None:
        broken = "2017.13.45 00:00:00   failed market buy 0.03 EURUSD [Market closed]\n"
        assert harvest_rejected_orders(broken + self.JOURNAL) != ()


class TestDecisionReconciliation:
    def test_missing_is_signed_so_a_surplus_is_visible_too(self) -> None:
        # Clamping to zero would hide the opposite defect: more trades
        # than decisions means something traded without a decision.
        assert reconcile_decisions([], reported_trades=3).missing == -3
        assert reconcile_decisions([], reported_trades=0).reconciled is True


# --------------------------------------------------------------------------
# balance curve
# --------------------------------------------------------------------------


class TestBalanceCurve:
    def test_the_opening_deposit_seeds_the_series(self) -> None:
        # Without the seed the running peak starts at the first closed
        # trade's post-cost balance -- already below where the account
        # began -- and the whole first decline is invisible.
        report = _report(_round_trip(1, profit=-50.0, entry_day=2, exit_day=3), trades=1, net=-50.0)
        curve = build_balance_curve(report)
        assert curve[0][0] == datetime(2024, 1, 1)
        assert curve[0][1] == 10_000.0
        assert curve[0][2] == 0.0
        assert curve[-1][2] == pytest.approx(-50.0)

    def test_a_non_finite_balance_is_refused_rather_than_plotted(self) -> None:
        # Such a level freezes the running peak permanently, so every
        # later drawdown would be measured from a reference that stopped
        # updating -- a plausible curve with no visible symptom.
        deals = _round_trip(1, profit=1.0, entry_day=2, exit_day=3)
        broken = deals[:-1] + [
            _deal(
                day=3,
                ticket=99,
                direction="out",
                deal_type="sell",
                price=1.2,
                profit=1.0,
                balance=float("nan"),
            )
        ]
        with pytest.raises(ValueError, match="frozen reference"):
            build_balance_curve(_report(broken, trades=1, net=1.0))


# --------------------------------------------------------------------------
# end-to-end analysis over degenerate reports
# --------------------------------------------------------------------------


class TestDegenerateReports:
    def test_a_report_with_only_the_deposit_row_still_analyses(self) -> None:
        report = _report([], trades=0, net=0.0)
        analysis = analyze_backtest_report(report, IDENTITY)
        assert analysis.trades == ()
        assert analysis.histogram == ()
        assert analysis.extremes.payoff_ratio is None
        # Not measurable, never zero.
        assert analysis.extremes.median_hold_days is None
        assert analysis.integrity.orphan_unavailable_kind == UNAVAILABLE_TOO_FEW_TRADES

    def test_a_single_trade_renders_a_whole_page(self) -> None:
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        analysis = analyze_backtest_report(report, IDENTITY)
        page = render_backtest_page(analysis, generated_at=CLOCK)
        assert "<!doctype html>" in page
        assert len(analysis.histogram) == 1

    def test_a_year_with_no_trades_is_present_and_flagged_empty(self) -> None:
        # Omitting it would redraw the axis around the data and suggest a
        # continuous series that does not exist.
        identity = RunIdentity(in_sample_from="2022-01-01", in_sample_to="2024-12-31")
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        analysis = analyze_backtest_report(report, identity)
        by_year = {bucket.key: bucket for bucket in analysis.by_year}
        assert set(by_year) == {"2022", "2023", "2024"}
        assert by_year["2022"].is_empty is True
        assert by_year["2024"].is_empty is False

    def test_every_trade_sharing_one_net_collapses_the_histogram(self) -> None:
        deals: list[TesterDeal] = []
        for number in range(1, 5):
            deals.extend(_round_trip(number, profit=-3.0, entry_day=number, exit_day=number + 1))
        analysis = analyze_backtest_report(_report(deals, trades=4, net=-12.0), IDENTITY)
        assert len(analysis.histogram) == 1
        assert analysis.histogram[0].count == 4


class TestOptionalInputsAreDeclaredAbsentNeverSilent:
    def test_no_diagnostic_log_means_no_reconciliation_not_a_clean_one(self) -> None:
        analysis = analyze_backtest_report(_report([], trades=0), IDENTITY)
        assert analysis.integrity.reconciliation is None

    def test_no_journal_means_no_rejected_orders_section(self) -> None:
        analysis = analyze_backtest_report(_report([], trades=0), IDENTITY)
        assert analysis.integrity.rejected_orders == ()


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


class TestRendering:
    def _analysis(self):
        deals: list[TesterDeal] = []
        for number in range(1, 13):
            deals.extend(
                _round_trip(
                    number,
                    profit=5.0 if number % 2 else -3.0,
                    entry_day=number,
                    exit_day=number + 1,
                )
            )
        return analyze_backtest_report(_report(deals, trades=12, net=12.0), IDENTITY)

    def test_rendering_is_pure_given_the_same_clock(self) -> None:
        analysis = self._analysis()
        assert render_backtest_page(analysis, generated_at=CLOCK) == render_backtest_page(
            analysis, generated_at=CLOCK
        )

    def test_the_clock_is_injected_and_changes_the_output(self) -> None:
        analysis = self._analysis()
        other = render_backtest_page(analysis, generated_at=datetime(2027, 1, 1))
        assert other != render_backtest_page(analysis, generated_at=CLOCK)

    def test_the_page_makes_no_network_request(self) -> None:
        page = render_backtest_page(self._analysis(), generated_at=CLOCK)
        for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket", "@import", "<link", "<img"):
            assert forbidden not in page, forbidden
        # The ONLY absolute URL allowed anywhere in the document is the
        # SVG namespace, which is an XML identifier and is never
        # dereferenced. Asserted as an exact whitelist rather than as
        # "no http" so a real CDN reference cannot hide behind it.
        urls = set(re.findall(r"https?://[^\s\"'<>)]+", page))
        assert urls == {"http://www.w3.org/2000/svg"}, urls

    def test_the_page_carries_both_theme_selectors(self) -> None:
        # The viewer's toggle must win in BOTH directions, so the media
        # query alone is not enough.
        page = render_backtest_page(self._analysis(), generated_at=CLOCK)
        assert "prefers-color-scheme: dark" in page
        assert ':root[data-theme="dark"]' in page
        assert ':root[data-theme="light"]' in page

    def test_the_copy_dictionary_has_no_unresolved_keys(self) -> None:
        # `?key` is what `F.label()` renders for a missing entry; finding
        # one in the payload means the copy dict drifted from the
        # renderer.
        page = render_backtest_page(self._analysis(), generated_at=CLOCK)
        assert "?sec_" not in page
        assert "?m_" not in page


class TestPayloadCannotEscapeItsScriptTag:
    def test_a_closing_script_tag_in_the_data_is_unrepresentable(self) -> None:
        # An HTML parser ends the block at the first literal `</script`
        # in the TEXT, whatever the JSON quoting says.
        encoded = embed_json({"comment": "</script><img src=x onerror=alert(1)>"})
        assert "</script" not in encoded
        assert "\\u003c/script" in encoded

    def test_a_non_finite_value_is_refused_rather_than_written(self) -> None:
        # `NaN` is not valid JSON; `JSON.parse` rejects it and the page
        # would render blank with only a console error.
        with pytest.raises(ValueError):
            embed_json({"value": float("nan")})


class TestAssets:
    def test_both_pages_resolve_their_assets(self) -> None:
        for page in ("backtest", "grid"):
            assets = load_page_assets(page)
            assert "--blue" in assets.css
            assert "RTBFormat" in assets.js

    def test_an_unknown_page_fails_loudly_and_names_every_path_searched(self) -> None:
        with pytest.raises(AssetsUnavailableError) as caught:
            load_page_assets("no-such-page")
        assert "frontend" in str(caught.value)


# --------------------------------------------------------------------------
# the terminal block
# --------------------------------------------------------------------------


class TestCliBlock:
    def test_the_whole_block_survives_a_cp1252_console(self) -> None:
        # This is the defect it pins: a box-drawing rule or a thin space
        # raises `UnicodeEncodeError` from `print()` on a default Windows
        # console, turning a completed run into a traceback at the exact
        # moment it reports its results.
        deals: list[TesterDeal] = []
        for number in range(1, 13):
            deals.extend(
                _round_trip(number, profit=5.0 if number % 2 else -3.0,
                            entry_day=number, exit_day=number + 1)
            )
        analysis = analyze_backtest_report(_report(deals, trades=12, net=12.0), IDENTITY)
        block = format_measurement(analysis, page_path=Path("report.html"))
        block.encode("cp1252")

    def test_an_unmeasurable_value_prints_a_dash_never_a_zero(self) -> None:
        analysis = analyze_backtest_report(_report([], trades=0), IDENTITY)
        block = format_measurement(analysis)
        assert "\u2014" in block

    def test_a_long_value_wraps_onto_its_own_line_and_is_never_truncated(self) -> None:
        # Exercises the real branch: the traded range is the longest
        # value in the block and does not fit a column, so it must get a
        # line of its own rather than an ellipsis.
        deals: list[TesterDeal] = []
        for number in range(1, 13):
            deals.extend(
                _round_trip(number, profit=1.0, entry_day=number, exit_day=number + 1)
            )
        analysis = analyze_backtest_report(_report(deals, trades=12, net=12.0), IDENTITY)
        block = format_measurement(analysis)
        assert "\u2026" not in block
        traded = [line for line in block.splitlines() if line.startswith("Rango operado:")]
        assert traded, block
        assert "->" in traded[0]


# --------------------------------------------------------------------------
# identity, paths and the writer
# --------------------------------------------------------------------------


class TestRunIdentitySlug:
    def test_the_slug_falls_back_through_every_identifier(self) -> None:
        assert RunIdentity(candidate_id="cand-1", design_id="d").slug == "cand-1"
        assert RunIdentity(design_id="design/1").slug == "design-1"
        assert RunIdentity(symbol="EURUSD").slug == "EURUSD"

    def test_an_unidentified_run_still_gets_its_own_directory(self) -> None:
        # An empty segment would write every report from every candidate
        # into one shared directory.
        assert RunIdentity().slug == "unidentified"


class TestReportWriter:
    def test_the_path_is_deterministic_given_the_injected_clock(self, tmp_path: Path) -> None:
        writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        outcome = writer.emit_backtest(report, IDENTITY)
        assert outcome.page_path.name == "in-sample-20260803-120000.html"
        assert outcome.page_path.parent.name == "cand-001"

    def test_a_second_report_in_the_same_second_never_overwrites_the_first(
        self, tmp_path: Path
    ) -> None:
        # Second resolution alone is not enough: an optimization grid
        # followed immediately by its gate, or a retry, lands inside the
        # same wall-clock second. Overwriting would destroy exactly the
        # earlier attempt the timestamped name exists to preserve, with
        # no error.
        writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        first = writer.emit_backtest(report, IDENTITY)
        second = writer.emit_backtest(report, IDENTITY)
        assert first.page_path != second.page_path
        assert first.page_path.exists() and second.page_path.exists()
        assert second.page_path.name == "in-sample-20260803-120000-2.html"

    def test_the_written_bytes_are_the_rendered_bytes(self, tmp_path: Path) -> None:
        # Python's default text mode would translate every "\n" to
        # "\r\n" on Windows, changing the file's digest without changing
        # its content.
        writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        outcome = writer.emit_backtest(report, IDENTITY)
        assert outcome.page_path.read_bytes() == render_backtest_page(
            outcome.analysis, generated_at=CLOCK
        ).encode("utf-8")

    def test_the_cli_block_carries_a_working_file_url(self, tmp_path: Path) -> None:
        writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
        outcome = writer.emit_backtest(_report([], trades=0), IDENTITY)
        assert outcome.page_path.as_uri() in outcome.cli_text
        assert outcome.cli_text.startswith("--")


# --------------------------------------------------------------------------
# the aggregate grid page
# --------------------------------------------------------------------------


def _grid_point(label: str, net: float, *, selected: bool = False) -> GridPoint:
    return GridPoint(
        label=label,
        parameters=(("period", label),),
        net_profit=net,
        profit_factor=1.2,
        trade_count=40,
        max_drawdown=100.0,
        return_to_max_drawdown=net / 100.0,
        score=net / 100.0,
        selected=selected,
    )


class TestGridPage:
    def _summary(self, **overrides) -> GridSummary:
        defaults = dict(
            identity=IDENTITY,
            kind="optimization",
            points=(
                _grid_point("10", -50.0),
                _grid_point("14", 120.0, selected=True),
                _grid_point("18", -10.0),
            ),
            axis_names=("period",),
            selected_label="14",
            unselectable_reason=None,
        )
        defaults.update(overrides)
        return GridSummary(**defaults)  # type: ignore[arg-type]

    def test_one_page_covers_the_whole_structure(self) -> None:
        page = render_grid_page(self._summary(), generated_at=CLOCK)
        assert "<!doctype html>" in page
        for label in ("10", "14", "18"):
            assert f'"label":"{label}"' in page.replace(" ", "")

    def test_an_empty_structure_still_renders(self) -> None:
        page = render_grid_page(
            self._summary(points=(), selected_label=None), generated_at=CLOCK
        )
        assert "<!doctype html>" in page

    def test_an_unknown_kind_falls_back_instead_of_showing_a_missing_key(self) -> None:
        page = render_grid_page(self._summary(kind="something-new"), generated_at=CLOCK)
        assert '"kind":"generic"' in page.replace(" ", "")

    def test_counts_are_derived_not_asserted(self) -> None:
        summary = self._summary()
        assert summary.measured_count == 3
        assert summary.profitable_count == 1


class TestIntegrityEndToEnd:
    """The headline analyses, exercised through the WHOLE pipeline.

    Unit-testing `OrphanPolicy.resolve()` in isolation does not prove
    that a run containing an orphan is marked, attributed, rendered and
    printed -- and that is the package's reason to exist.
    """

    def _run(self, **kwargs):
        # Eleven ordinary trades of ~1 day plus one held 400 days: over
        # the 10-trade floor, and the long one is far past 5x the median.
        deals: list[TesterDeal] = []
        for number in range(1, 12):
            deals.extend(
                _round_trip(number, profit=-2.0, entry_day=number, exit_day=number + 1)
            )
        deals.extend(
            [
                _deal(day=1, ticket=100, direction="in", deal_type="buy",
                      price=1.1, profit=0.0, balance=9_000.0, month=2),
                _deal(day=8, ticket=101, direction="out", deal_type="sell",
                      price=1.0, profit=-500.0, balance=8_500.0, month=3),
            ]
        )
        report = _report(deals, trades=12, net=-522.0)
        identity = RunIdentity(
            candidate_id="cand-001", window_from="2024-01-01", window_to="2024-12-31"
        )
        return analyze_backtest_report(report, identity, **kwargs)

    def test_an_orphan_is_detected_attributed_and_marked_on_its_trade(self) -> None:
        integrity = self._run().integrity
        assert len(integrity.orphans) == 1
        assert integrity.orphans[0].hold_days > 30
        assert integrity.net_attributed_to_orphans == pytest.approx(-500.0)
        assert integrity.trades_excluding_orphans == 11
        assert integrity.net_excluding_orphans == pytest.approx(-22.0)

    def test_the_marked_trade_and_the_span_agree(self) -> None:
        analysis = self._run()
        marked = [trade for trade in analysis.trades if trade.is_orphan]
        assert len(marked) == 1
        assert marked[0].number == analysis.integrity.orphans[0].trade_number

    def test_exposure_is_measured_against_the_declared_window(self) -> None:
        integrity = self._run().integrity
        assert integrity.window_days == pytest.approx(365.0)
        # Real exposure excludes the orphan; nominal includes it.
        assert integrity.nominal_exposure_percent > integrity.real_exposure_percent

    def test_the_orphan_reaches_both_the_cli_block_and_the_page(self) -> None:
        analysis = self._run()
        block = format_measurement(analysis)
        assert "[!]" in block
        block.encode("cp1252")
        page = render_backtest_page(analysis, generated_at=CLOCK)
        assert '"is_orphan":true' in page.replace(" ", "")

    def test_a_reconciliation_gap_is_reported_not_smoothed(self) -> None:
        from rtb.flow.diagnostics import SignalDecision, SignalEvalRecord

        evals = tuple(
            SignalEvalRecord(
                sequence=index,
                bar_time=f"2024.01.{index + 1:02d} 00:00",
                shift=1,
                signal=SignalDecision.LONG,
                own_count=0,
                max_positions=1,
                lot=0.1,
                conditions={},
            )
            for index in range(20)
        )
        integrity = self._run(signal_evals=evals).integrity
        assert integrity.reconciliation is not None
        assert integrity.reconciliation.reported_trades == 12
        assert integrity.reconciliation.missing == 8
        assert integrity.has_findings is True

    def test_the_denominator_is_the_reports_count_not_the_paired_count(self) -> None:
        """The two counts must DIVERGE for this to prove anything.

        An earlier version of this test used a cleanly-pairing fixture,
        where `len(paired) == report.total_trades`, so it passed
        identically against the implementation that reconciled against
        the paired count -- the exact defect it was written to pin.

        Here one closing deal has no open leg: pairing resolves ZERO
        trades while the report declares two. Reconciling against the
        paired count would report a gap of 3 (3 decisions - 0 trades)
        and blame the broker for what is actually a pairing failure.
        """
        from rtb.flow.diagnostics import SignalDecision, SignalEvalRecord

        deals = _round_trip(1, profit=1.0, entry_day=2, exit_day=3)
        deals.append(
            _deal(day=6, ticket=99, direction="out", deal_type="sell",
                  price=1.2, profit=1.0, balance=10_002.0)
        )
        report = _report(deals, trades=2, net=2.0)
        evals = tuple(
            SignalEvalRecord(
                sequence=index, bar_time=f"2024.01.{index + 1:02d} 00:00", shift=1,
                signal=SignalDecision.LONG, own_count=0, max_positions=1, lot=0.1,
                conditions={},
            )
            for index in range(3)
        )
        analysis = analyze_backtest_report(report, IDENTITY, signal_evals=evals)
        integrity = analysis.integrity

        assert integrity.pairing_ok is False
        assert len(analysis.trades) == 1  # the paired count, deliberately different
        assert integrity.reconciliation is not None
        assert integrity.reconciliation.reported_trades == 2  # the REPORT's count
        assert integrity.reconciliation.missing == 1

    def test_a_run_with_no_journal_is_never_reported_as_fully_checked(self) -> None:
        # The contract: an analysis that could not run must not read as
        # "nothing found".
        integrity = self._run().integrity
        assert integrity.journal_available is False
        assert integrity.fully_analysed is False

    def test_a_supplied_clean_journal_is_distinguishable_from_no_journal(self) -> None:
        integrity = self._run(journal_text="nothing failed here\n").integrity
        assert integrity.journal_available is True
        assert integrity.rejected_orders == ()


class TestDegradedPairing:
    def test_an_unresolvable_deal_degrades_the_report_rather_than_inventing_a_trade(
        self,
    ) -> None:
        # A closing deal with no matching open leg. Pairing must refuse
        # it, the report must say so, and the trade list must not be
        # presented as complete.
        orphaned_exit = _deal(
            day=5, ticket=7, direction="out", deal_type="sell",
            price=1.2, profit=3.0, balance=10_003.0,
        )
        report = _report([orphaned_exit], trades=1, net=3.0)
        analysis = analyze_backtest_report(report, IDENTITY)
        assert analysis.integrity.pairing_ok is False
        assert analysis.integrity.ambiguous_deal_count == 1
        assert analysis.integrity.has_findings is True
        assert format_measurement(analysis).count("[!]") >= 1


class TestMeasuredWindow:
    def test_the_measured_window_overrides_the_campaign_in_sample_span(self) -> None:
        # The defect this pins: an out-of-sample report divided its time
        # in market by the campaign's seven-year TRAIN window, and drew
        # every train year as an empty bucket the run never covered.
        deals = _round_trip(1, profit=5.0, entry_day=2, exit_day=4)
        report = _report(deals, trades=1, net=5.0)
        identity = RunIdentity(
            in_sample_from="2018-01-01",
            in_sample_to="2024-12-31",
            window_from="2024-01-01",
            window_to="2024-01-31",
        )
        analysis = analyze_backtest_report(report, identity)
        assert analysis.integrity.window_days == pytest.approx(30.0)
        assert analysis.years_covered == (2024,)

    def test_the_in_sample_span_is_the_fallback_when_no_window_is_declared(self) -> None:
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        analysis = analyze_backtest_report(
            report, RunIdentity(in_sample_from="2024-01-01", in_sample_to="2024-01-31")
        )
        assert analysis.integrity.window_days == pytest.approx(30.0)


class TestSlotTokensCannotBeInjected:
    """Both assets, all three tokens.

    The guard is a nested loop over `(css, js)` x three tokens; a test
    covering one cell would stay green if either dimension were dropped.
    """

    @pytest.mark.parametrize("asset", ["css", "js"])
    @pytest.mark.parametrize("token", [CSS_SLOT, JS_SLOT, PAYLOAD_SLOT])
    def test_an_asset_carrying_any_slot_token_is_refused(
        self, asset: str, token: str
    ) -> None:
        # The substitutions are chained, so an asset containing a later
        # token would have that block injected into it.
        kwargs = {"css": "", "js": "", "payload": "{}"}
        kwargs[asset] = f"body{{}}{token}"
        with pytest.raises(ValueError, match="substitution token"):
            inject_assets("x", **kwargs)  # type: ignore[arg-type]

    def test_a_clean_pair_of_assets_substitutes_normally(self) -> None:
        # The refusal must not be so eager that ordinary assets fail.
        document = f"<style>{CSS_SLOT}</style><script>{JS_SLOT}</script>{PAYLOAD_SLOT}"
        rendered = inject_assets(document, css="body{}", js="var a=1;", payload="{}")
        assert "body{}" in rendered and "var a=1;" in rendered
        assert CSS_SLOT not in rendered


class TestReportIndexAndWebLink:
    """The index page and the shareable http link.

    A report is an archival artefact and reaches no network; the INDEX is
    a view of a directory and must be refreshable. That asymmetry is
    deliberate and is asserted here rather than left to the docstring.
    """

    def _writer(self, tmp_path: Path, **kwargs) -> ReportWriter:
        return ReportWriter(root=tmp_path, clock=lambda: CLOCK, **kwargs)

    def _report(self):
        return _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)

    def test_the_index_is_rebuilt_after_every_emission(self, tmp_path: Path) -> None:
        writer = self._writer(tmp_path)
        assert not (tmp_path / "index.html").exists()
        writer.emit_backtest(self._report(), IDENTITY)
        index = (tmp_path / "index.html").read_text(encoding="utf-8")
        assert "cand-001" in index

    def test_the_index_reflects_a_deleted_report(self, tmp_path: Path) -> None:
        # Regenerated from the directory, never accumulated: a report
        # removed by hand must disappear rather than be claimed forever.
        writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
        outcome = writer.emit_backtest(self._report(), IDENTITY)
        outcome.page_path.unlink()
        writer.emit_backtest(
            self._report(), RunIdentity(candidate_id="other", stage="smoke")
        )
        index = (tmp_path / "index.html").read_text(encoding="utf-8")
        assert "other" in index
        assert outcome.page_path.name not in index

    def test_scan_reports_reads_a_missing_root_as_empty(self, tmp_path: Path) -> None:
        assert scan_reports(tmp_path / "never-created") == ()

    def test_scan_reports_never_creates_the_root(self, tmp_path: Path) -> None:
        root = tmp_path / "never-created"
        scan_reports(root)
        assert not root.exists()

    def test_no_web_link_without_a_base_url(self, tmp_path: Path) -> None:
        outcome = self._writer(tmp_path).emit_backtest(self._report(), IDENTITY)
        assert "http://" not in outcome.cli_text

    def test_the_web_link_points_at_the_api_route(self, tmp_path: Path) -> None:
        writer = self._writer(tmp_path, public_base_url="http://127.0.0.1:8000/")
        outcome = writer.emit_backtest(self._report(), IDENTITY)
        assert (
            "http://127.0.0.1:8000/reports/cand-001/in-sample-20260803-120000.html"
            in outcome.cli_text
        )
        # The file:// path stays too: one is useless off this host, the
        # other is useless with no server up.
        assert outcome.page_path.as_uri() in outcome.cli_text

    def test_a_failed_index_rebuild_never_loses_the_report(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The report is already on disk when the index is rebuilt; losing
        # the run's output over a listing would be the worse trade.
        import rtb.reporting.sink as sink_module

        monkeypatch.setattr(
            sink_module, "render_index_page", lambda *a, **k: 1 / 0
        )
        outcome = self._writer(tmp_path).emit_backtest(self._report(), IDENTITY)
        assert outcome.page_path.is_file()

    def test_the_index_page_is_the_only_page_that_may_fetch(self) -> None:
        from rtb.reporting.index_page import ReportEntry, render_index_page

        index = render_index_page(
            [ReportEntry("cand-001", "in-sample-20260803-120000.html",
                         "in-sample", "2026-08-03 12:00:00", 1024,
                         "cand-001/in-sample-20260803-120000.html")],
            generated_at=CLOCK,
            root_label="/tmp/reports",
        )
        assert "fetch(" in index
        # ...and a REPORT still may not.
        analysis = analyze_backtest_report(_report([], trades=0), IDENTITY)
        assert "fetch(" not in render_backtest_page(analysis, generated_at=CLOCK)


class TestThemes:
    """Two looks, one set of numbers.

    The whole reason the look is separable is so two designs can be
    compared on identical data. These pin the properties that make the
    comparison meaningful — and the one that makes it honest: an unknown
    theme must fail, because a silent fallback would make "rendered with
    the new theme" and "the new theme does not exist" produce the same
    bytes.
    """

    def _analysis(self):
        deals: list[TesterDeal] = []
        for number in range(1, 13):
            deals.extend(
                _round_trip(number, profit=5.0 if number % 2 else -3.0,
                            entry_day=number, exit_day=number + 1)
            )
        return analyze_backtest_report(_report(deals, trades=12, net=12.0), IDENTITY)

    def test_the_approved_look_is_the_default(self) -> None:
        # A new theme earns the default by being chosen, not by existing.
        assert DEFAULT_THEME == "classic"
        analysis = self._analysis()
        assert render_backtest_page(analysis, generated_at=CLOCK) == render_backtest_page(
            analysis, generated_at=CLOCK, theme=DEFAULT_THEME
        )

    def test_every_installed_theme_renders_every_page(self) -> None:
        """All three pages, actually rendered, in every theme.

        An earlier version only asserted that `load_page_assets(...).css`
        was truthy for `grid` and `index` -- which `tokens.css` alone
        satisfies, so it would have passed against a theme whose
        `base.css` had been emptied, and it never rendered those two
        pages in a non-default theme at all.
        """
        from rtb.reporting.index_page import ReportEntry, render_index_page

        analysis = self._analysis()
        summary = GridSummary(
            identity=IDENTITY, kind="optimization",
            points=(_grid_point("10", -50.0), _grid_point("14", 120.0, selected=True)),
            axis_names=("period",), selected_label="14", unselectable_reason=None,
        )
        entries = (
            ReportEntry("cand-001", "in-sample-20260803-120000.html", "in-sample",
                        "2026-08-03 12:00:00", 1024,
                        "cand-001/in-sample-20260803-120000.html"),
        )
        for theme in available_themes():
            for page in (
                render_backtest_page(analysis, generated_at=CLOCK, theme=theme),
                render_grid_page(summary, generated_at=CLOCK, theme=theme),
                render_index_page(entries, generated_at=CLOCK, root_label="r", theme=theme),
            ):
                assert "<!doctype html>" in page
                # The theme's layout primitives, not just its tokens: a
                # `base.css` emptied of every rule would still leave the
                # custom properties behind and pass a truthiness check.
                assert ".panel" in page or "box-sizing" in page
            css = load_page_assets("backtest", theme).css
            for primitive in (".panel", ".kpi", "thead th", ".chart", ".tip"):
                assert primitive in css, (theme, primitive)

    def test_two_themes_differ_in_look_and_agree_on_data(self) -> None:
        # Same numbers, same sections, same DOM -- only the stylesheet
        # differs. That is what makes the two comparable rather than two
        # unrelated documents.
        analysis = self._analysis()
        pages = {
            theme: render_backtest_page(analysis, generated_at=CLOCK, theme=theme)
            for theme in ("classic", "instrument")
        }
        assert pages["classic"] != pages["instrument"]

        payloads = {
            theme: page.split('id="report-data"')[1].split("</script>")[0]
            for theme, page in pages.items()
        }
        assert payloads["classic"] == payloads["instrument"]

        skeletons = {
            theme: page.split("</style>")[1].split('<script id="report-data"')[0]
            for theme, page in pages.items()
        }
        assert skeletons["classic"] == skeletons["instrument"]

    def test_an_unknown_theme_fails_and_names_what_is_installed(self) -> None:
        with pytest.raises(AssetsUnavailableError) as caught:
            render_backtest_page(self._analysis(), generated_at=CLOCK, theme="no-such-theme")
        message = str(caught.value)
        assert "no-such-theme" in message
        for theme in available_themes():
            assert theme in message

    def test_every_theme_carries_both_directions_of_the_theme_toggle(self) -> None:
        # The viewer's toggle must beat the OS preference in BOTH
        # directions, which a bare media query cannot do.
        for theme in available_themes():
            css = load_page_assets("backtest", theme).css
            assert "prefers-color-scheme: dark" in css
            assert ':root[data-theme="dark"]' in css
            assert ':root[data-theme="light"]' in css

    def test_no_theme_reaches_the_network(self) -> None:
        # A report is archival: it must render identically years later
        # from a copied directory with no server anywhere.
        for theme in available_themes():
            css = load_page_assets("backtest", theme).css
            # No `url()` of ANY kind and no `@font-face`. Enumerating the
            # remote spellings (`http`, protocol-relative `//`, uppercase,
            # `image-set`) is a losing game; these stylesheets legitimately
            # need no URL at all, so the absence of the function is the
            # stronger and simpler property. It also catches `url(data:)`
            # and an inlined face, which reach no network but do blow up
            # the size of every archived report.
            compact = "".join(css.split()).lower()
            for forbidden in ("url(", "@import", "@font-face", "image-set("):
                assert forbidden not in compact, (theme, forbidden)

    def test_the_writer_emits_the_theme_it_was_given(self, tmp_path: Path) -> None:
        report = _report(_round_trip(1, profit=5.0, entry_day=2, exit_day=4), trades=1, net=5.0)
        written = {}
        for theme in ("classic", "instrument"):
            writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK, theme=theme)
            written[theme] = writer.emit_backtest(report, IDENTITY).page_path.read_text(
                encoding="utf-8"
            )
        # Both landed, neither overwrote the other, they differ -- and
        # each file carries ITS OWN theme, which "they differ" alone does
        # not establish.
        assert written["classic"] != written["instrument"]
        classic_only = load_page_assets("backtest", "classic").css
        instrument_only = load_page_assets("backtest", "instrument").css
        assert classic_only in written["classic"]
        assert instrument_only in written["instrument"]
        assert instrument_only not in written["classic"]


class TestGridBuilders:
    def test_walk_forward_folds_carry_windows_and_select_nothing(self) -> None:
        # Walk-forward does not choose a fold; highlighting one would
        # suggest a selection the engine never made.
        from rtb.reporting.builders import grid_from_walk_forward
        from rtb.walkforward.models import FoldResult, WalkForwardResult

        folds = tuple(
            FoldResult(
                index=index,
                from_date=f"2024-0{index + 1}-01",
                to_date=f"2024-0{index + 2}-01",
                net_profit=float(index),
                profit_factor=1.0,
                expected_payoff=0.5,
                total_trades=10,
                max_drawdown=5.0,
                max_drawdown_percent=0.5,
            )
            for index in range(2)
        )
        summary = grid_from_walk_forward(
            WalkForwardResult(
                n_folds=2,
                fold_windows=(),
                fold_results=folds,
                total_net_profit=1.0,
                profitable_fold_fraction=0.5,
                max_fold_profit_share=1.0,
                worst_fold_net_profit=0.0,
            ),
            IDENTITY,
        )
        assert summary.kind == "walk_forward"
        assert summary.axis_names == ()
        assert summary.selected_label is None
        assert summary.points[0].window_from == "2024-01-01"
