"""Tests for `rtb.reporting.robustness` and the three pages it feeds.

Structured around what each stage's view can get WRONG, because all three
failures produce a page that renders perfectly:

- a fold SHARE divided by a negative total inverts, so the fold that lost
  the most reports the smallest contribution -- backwards for a criterion
  about concentration;
- a sensitivity BASELINE point folded into every curve makes each sweep
  look one step wider than it is;
- a Monte Carlo band that interpolates a percentile claims a precision
  four points cannot support.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from rtb.reporting.html_robustness import (
    build_monte_carlo_payload,
    build_sensitivity_payload,
    build_walk_forward_payload,
    render_monte_carlo_page,
    render_sensitivity_page,
    render_walk_forward_page,
)
from rtb.reporting.models import RunIdentity
from rtb.reporting.robustness import (
    monte_carlo_view,
    sensitivity_view,
    walk_forward_view,
)

CLOCK = datetime(2026, 8, 4, 14, 0, 0)
IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")


def _fold(index, net, trades=20, from_date=None, to_date=None):
    return SimpleNamespace(
        index=index,
        from_date=from_date or f"{2018 + index}-01-01",
        to_date=to_date or f"{2018 + index}-12-31",
        net_profit=net,
        profit_factor=1.1,
        expected_payoff=net / max(trades, 1),
        total_trades=trades,
        max_drawdown=100.0,
        max_drawdown_percent=1.0,
    )


def _wf_result(folds, total, **overrides):
    fields = {
        "total_net_profit": total,
        "profitable_fold_fraction": 0.6,
        "max_fold_profit_share": 0.5,
        "worst_fold_net_profit": min((f.net_profit for f in folds), default=0.0),
        "fold_results": tuple(folds),
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


WF_CONFIG = SimpleNamespace(
    min_profitable_fold_fraction=0.6, max_fold_profit_share=0.65, min_trades_per_fold=10
)


# --------------------------------------------------------------------------
# walk-forward
# --------------------------------------------------------------------------


class TestTheFoldShare:
    def test_a_run_with_no_winning_fold_names_no_contributor(self):
        """REPLACES `test_it_is_taken_against_the_absolute_total`, and the
        reason it was replaced is the interesting part.

        That test pinned `share_of_total = net / abs(total)`, chosen so a
        losing run's shares would not flip sign. It defended against a
        real inversion and then shipped one anyway: it left the SELECTION
        a signed `max()`, so on `[-80, -10, -10]` it named the fold that
        lost the LEAST as the largest contributor -- and its own
        assertion, `index == 2 or index == 3`, was written loosely enough
        to accept exactly that. Both judges found it.

        What decided the change was the denominator, not the sign. The
        gate's `max_fold_profit_share` divides by the sum of the WINNING
        folds, so the page's own KPI and the criterion scoring it were
        two different statistics under one label -- 170,5 % beside
        72,7 % on the reference fold set. Sharing the gate's denominator
        removes the second inversion for free: a losing fold has no share
        OF PROFIT, so there is nothing to take a signed maximum over.
        """
        folds = [_fold(1, -80.0), _fold(2, -10.0), _fold(3, -10.0)]
        view = walk_forward_view(_wf_result(folds, -100.0), WF_CONFIG, IDENTITY)
        assert all(fold.share_of_total is None for fold in view.folds)
        assert view.concentration_fold is None

    def test_a_losing_fold_has_no_share_of_the_profit(self):
        """`None`, never `0.0`. A fold that lost 50 did not contribute
        nothing to the profit -- it is not in that sum at all, which is a
        different statement and the one this package spends `| None` on
        everywhere else."""
        folds = [_fold(1, 50.0), _fold(2, -50.0)]
        view = walk_forward_view(_wf_result(folds, 0.0), WF_CONFIG, IDENTITY)
        shares = {fold.index: fold.share_of_total for fold in view.folds}
        assert shares[1] == pytest.approx(1.0)
        assert shares[2] is None
        assert view.concentration_fold.index == 1

    def test_the_concentration_fold_is_named(self):
        """"The run failed on profit share" is far less useful than "one
        fold produced 72% of it, and it was fold 3"."""
        folds = [_fold(1, 10.0), _fold(2, 10.0), _fold(3, 80.0)]
        view = walk_forward_view(_wf_result(folds, 100.0), WF_CONFIG, IDENTITY)
        assert view.concentration_fold.index == 3
        assert view.concentration_fold.share_of_total == pytest.approx(0.80)


class TestWalkForwardCriteria:
    def test_the_thresholds_come_from_the_campaigns_own_config(self):
        folds = [_fold(1, 10.0, trades=21), _fold(2, -5.0, trades=30)]
        view = walk_forward_view(
            _wf_result(folds, 5.0, profitable_fold_fraction=0.5, max_fold_profit_share=0.72),
            WF_CONFIG,
            IDENTITY,
        )
        by_key = {item.key: item for item in view.criteria}
        assert by_key["wf_c_profitable_fraction"].threshold == pytest.approx(0.6)
        assert by_key["wf_c_profitable_fraction"].passed is False
        assert by_key["wf_c_profit_share"].threshold == pytest.approx(0.65)
        assert by_key["wf_c_profit_share"].passed is False
        # The floor is measured on the THINNEST fold, not the average --
        # and it carries NO THRESHOLD. It used to be scored against
        # `min_trades_per_fold`, which cannot fail: the runner raises
        # `InsufficientFoldTradesError` before a below-floor fold can
        # reach a result, so scoring it only inflated the tally with a
        # guaranteed pass. Shown, not judged.
        assert by_key["wf_c_min_trades"].measured == pytest.approx(21.0)
        assert by_key["wf_c_min_trades"].threshold is None
        assert by_key["wf_c_min_trades"].passed is None
        # THE FIXED TERM, absent for one review round. Every criterion
        # `walk_forward_criterion()` builds carries `total_net_profit > 0`
        # and no campaign can configure it away.
        assert by_key["wf_c_total_net"].measured == pytest.approx(5.0)
        assert by_key["wf_c_total_net"].passed is True

    def test_the_worst_fold_is_reported_with_no_threshold(self):
        folds = [_fold(1, 10.0), _fold(2, -88.4)]
        view = walk_forward_view(_wf_result(folds, -78.4), WF_CONFIG, IDENTITY)
        worst = {item.key: item for item in view.criteria}["wf_c_worst_fold"]
        assert worst.measured == pytest.approx(-88.4)
        assert worst.threshold is None
        assert worst.passed is None

    def test_the_folds_keep_window_order(self):
        """Time order IS the page's subject, so it is never re-sorted by
        result."""
        folds = [_fold(1, -50.0), _fold(2, 200.0), _fold(3, 10.0)]
        view = walk_forward_view(_wf_result(folds, 160.0), WF_CONFIG, IDENTITY)
        assert [fold.index for fold in view.folds] == [1, 2, 3]


# --------------------------------------------------------------------------
# sensitivity
# --------------------------------------------------------------------------


def _sens(entries, baseline=100.0, include_baseline_point=True):
    grid = []
    points = []
    index = 0
    if include_baseline_point:
        grid.append(SimpleNamespace(index=index, params={}))
        points.append(
            SimpleNamespace(
                index=index, param_name=None, offset=0, net_profit=baseline,
                profit_factor=1.2, expected_payoff=1.0, total_trades=100,
                max_drawdown=50.0, max_drawdown_percent=0.5,
            )
        )
        index += 1
    for name, offset, net in entries:
        grid.append(SimpleNamespace(index=index, params={name: 10 + offset}))
        points.append(
            SimpleNamespace(
                index=index, param_name=name, offset=offset, net_profit=net,
                profit_factor=1.1, expected_payoff=1.0, total_trades=100 + offset,
                max_drawdown=50.0, max_drawdown_percent=0.5,
            )
        )
        index += 1
    return SimpleNamespace(
        n_points=len(points), base_params={}, grid_points=tuple(grid),
        point_results=tuple(points), baseline_net_profit=baseline,
        robust_point_fraction=0.8, neighbor_degradation_threshold=0.5,
        worst_point_net_profit=min((net for _n, _o, net in entries), default=0.0),
    )


SN_CONFIG = SimpleNamespace(
    min_robust_point_fraction=0.7, max_neighbor_profit_degradation=0.5,
    min_trades_per_point=10,
)


class TestTheSweepIsGroupedByParameter:
    def test_the_baseline_point_belongs_to_no_curve(self):
        """It carries `param_name is None` because it moved nothing.

        Adding it to every curve would draw the same point once per
        parameter and make each sweep look one step wider than it is.
        """
        result = _sens([("a", -1, 80.0), ("a", 1, 90.0), ("b", -1, 70.0), ("b", 1, 95.0)])
        view = sensitivity_view(result, SN_CONFIG, IDENTITY)
        assert {curve.param_name for curve in view.curves} == {"a", "b"}
        assert all(len(curve.points) == 2 for curve in view.curves)
        # FOUR CURVE POINTS, FIVE MEASURED RUNS. The baseline belongs to
        # no curve and was a full dispatched backtest all the same, so
        # `measured_count` reads the engine's own `n_points` -- it
        # reported 4 under a KPI labelled "Puntos medidos" for one round.
        assert view.curve_point_count == 4
        assert view.measured_count == 5

    def test_points_are_ordered_by_offset_not_by_result(self):
        """The SHAPE is the reading, and a curve sorted by result has no
        shape."""
        result = _sens([("a", 2, 10.0), ("a", -2, 90.0), ("a", 0, 100.0)])
        view = sensitivity_view(result, SN_CONFIG, IDENTITY)
        assert [point.offset for point in view.curves[0].points] == [-2, 0, 2]

    def test_the_parameter_value_travels_with_the_point(self):
        result = _sens([("a", 1, 90.0)])
        point = sensitivity_view(result, SN_CONFIG, IDENTITY).curves[0].points[0]
        assert point.value == "11"


class TestDegradation:
    def test_it_is_a_fall_from_the_baseline(self):
        result = _sens([("a", 1, 80.0)], baseline=100.0)
        point = sensitivity_view(result, SN_CONFIG, IDENTITY).curves[0].points[0]
        assert point.degradation == pytest.approx(0.20)

    def test_a_neighbour_that_beat_the_centre_reports_a_negative_fall(self):
        """Worth seeing rather than clamping: a sweep whose neighbours
        beat the centre says the optimization stopped short, not that the
        strategy is robust."""
        result = _sens([("a", 1, 130.0)], baseline=100.0)
        point = sensitivity_view(result, SN_CONFIG, IDENTITY).curves[0].points[0]
        assert point.degradation == pytest.approx(-0.30)

    def test_a_baseline_that_made_no_money_has_no_degradation(self):
        """A fall from zero is not a proportion, and this package does not
        invent one."""
        result = _sens([("a", 1, -20.0)], baseline=0.0)
        point = sensitivity_view(result, SN_CONFIG, IDENTITY).curves[0].points[0]
        assert point.degradation is None
        worst = {c.key: c for c in sensitivity_view(result, SN_CONFIG, IDENTITY).criteria}
        assert worst["sn_c_degradation"].measured is None
        assert worst["sn_c_degradation"].passed is None

    def test_the_deepest_fall_is_shown_but_never_scored(self):
        """RENAMED from `test_the_criterion_takes_the_DEEPEST_fall`, which
        pinned a threshold the gate does not apply here.

        `max_neighbor_profit_degradation` feeds
        `SensitivityResult.robust_point_fraction` -- the FRACTION of
        neighbours inside the band -- and the gate scores that fraction.
        Scoring the WORST single point against the same number failed the
        panel in the opposite direction from the omitted fixed terms:
        nine points at 10% and one at 90% gives a robust fraction of 0.9,
        which the gate PASSES, while this row read "no cumple" and
        painted the whole stage amber.

        The measurement stays -- it is real and useful. The verdict goes.
        """
        result = _sens([("a", -1, 90.0), ("a", 1, 40.0)], baseline=100.0)
        view = sensitivity_view(result, SN_CONFIG, IDENTITY)
        item = {c.key: c for c in view.criteria}["sn_c_degradation"]
        assert item.measured == pytest.approx(0.60)
        assert item.threshold is None
        assert item.passed is None


# --------------------------------------------------------------------------
# monte carlo
# --------------------------------------------------------------------------


def _mc(**overrides):
    fields = {
        "n_simulations": 1000, "seed": 7, "methods": ("reorder",),
        "starting_balance": 10000.0,
        "dd_p50": 100.0, "dd_p80": 150.0, "dd_p90": 180.0, "dd_p95": 240.0,
        "profit_p10": -50.0, "profit_p50": 150.0, "profit_p90": 380.0,
        "losing_streak_p50": 5.0, "losing_streak_p90": 8.0, "losing_streak_max": 13,
        "risk_of_ruin": 0.0, "expectancy_ci_low": 0.2, "expectancy_ci_mid": 1.1,
        "expectancy_ci_high": 2.0, "prob_end_negative": 0.2,
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


MC_CONFIG = SimpleNamespace(ruin_threshold_pct=50.0, risk_of_ruin_ceiling=0.05)


class TestTheObservedPosition:
    def test_it_names_the_highest_percentile_it_clears(self):
        view = monte_carlo_view(
            _mc(), MC_CONFIG, IDENTITY, real_max_drawdown=200.0
        )
        assert view.drawdown.observed_percentile_label == "p90"

    def test_it_is_a_label_not_an_interpolated_percentile(self):
        """Four points do not define a distribution, so "the real
        drawdown is at the 87th percentile" would be a precision the
        input cannot support."""
        view = monte_carlo_view(_mc(), MC_CONFIG, IDENTITY, real_max_drawdown=200.0)
        assert view.drawdown.observed_percentile_label in {"p50", "p80", "p90", "p95"}

    def test_a_drawdown_below_every_rung_clears_none(self):
        view = monte_carlo_view(_mc(), MC_CONFIG, IDENTITY, real_max_drawdown=40.0)
        assert view.drawdown.observed_percentile_label is None

    def test_no_observed_value_leaves_the_band_unmarked(self):
        view = monte_carlo_view(_mc(), MC_CONFIG, IDENTITY)
        assert view.drawdown.observed is None
        assert view.drawdown.observed_percentile_label is None


class TestMonteCarloCriteria:
    def test_the_gate_comparison_is_the_real_drawdown_against_p90(self):
        """RENAMED AND RE-POINTED, from `..._against_p95`.

        `default_monte_carlo_criterion` is `real_max_drawdown <=
        result.dd_p90`, and `rtb.orchestrator.driver` installs it by
        OMISSION -- it passes no `criterion=` at all. The p95 version of
        this test froze the wrong contract under a name claiming it was
        the gate's, which is how the defect survived to a blind review:
        on the reference numbers the row printed `cumple` with a +25.90
        margin three centimetres under a headline correctly reading
        "supera el p90".

        `test_reporting_gate_agreement.py` is the structural half of this
        fix -- it runs the real criterion rather than restating it.
        """
        view = monte_carlo_view(
            _mc(), MC_CONFIG, IDENTITY, real_max_drawdown=260.0
        )
        by_key = {c.key: c for c in view.criteria}
        assert "mc_c_real_vs_p95" not in by_key
        item = by_key["mc_c_real_vs_p90"]
        assert item.measured == pytest.approx(260.0)
        assert item.threshold == pytest.approx(_mc().dd_p90)
        assert item.passed is False

    def test_the_ruin_ceiling_is_never_scored(self):
        """WIDENED from `test_an_absent_ruin_ceiling_yields_no_verdict`.

        The old test covered only a config that declared no ceiling. A
        DECLARED one was still scored, and the default gate never
        consults `risk_of_ruin` at all -- the ceiling is opt-in via
        `monte_carlo_criterion_with_ruin_ceiling()` and the driver does
        not opt in. So a breach failed the panel on a stage the pipeline
        passed. Context now, whether or not the config declares one.
        """
        for ceiling in (None, 0.05):
            config = SimpleNamespace(ruin_threshold_pct=50.0, risk_of_ruin_ceiling=ceiling)
            view = monte_carlo_view(_mc(risk_of_ruin=0.3), config, IDENTITY)
            item = {c.key: c for c in view.criteria}["mc_c_risk_of_ruin"]
            assert item.measured == pytest.approx(0.3)
            assert item.threshold is None
            assert item.passed is None

    def test_the_expectancy_interval_crossing_zero_is_reported(self):
        """`expectancy_crosses_zero` is the two-valued predicate; the
        page branches on `expectancy_verdict`, which is three-valued and
        pinned in `test_reporting_gate_agreement.py`. Both exist because
        "does it contain zero" is a real question and "which side is it
        on" is a different one."""
        assert monte_carlo_view(
            _mc(expectancy_ci_low=-0.1), MC_CONFIG, IDENTITY
        ).expectancy_crosses_zero is True
        assert monte_carlo_view(
            _mc(expectancy_ci_low=0.2), MC_CONFIG, IDENTITY
        ).expectancy_crosses_zero is False


# --------------------------------------------------------------------------
# the pages
# --------------------------------------------------------------------------


class TestThePages:
    def _views(self):
        wf = walk_forward_view(
            _wf_result([_fold(1, 10.0), _fold(2, -5.0)], 5.0), WF_CONFIG, IDENTITY
        )
        sn = sensitivity_view(_sens([("a", -1, 80.0), ("a", 1, 90.0)]), SN_CONFIG, IDENTITY)
        mc = monte_carlo_view(_mc(), MC_CONFIG, IDENTITY, real_max_drawdown=200.0)
        return wf, sn, mc

    def test_rendering_is_pure_given_a_fixed_clock(self):
        wf, sn, mc = self._views()
        for view, render in (
            (wf, render_walk_forward_page),
            (sn, render_sensitivity_page),
            (mc, render_monte_carlo_page),
        ):
            assert render(view, generated_at=CLOCK) == render(view, generated_at=CLOCK)

    def test_every_page_links_back_to_the_index(self):
        wf, sn, mc = self._views()
        for view, render in (
            (wf, render_walk_forward_page),
            (sn, render_sensitivity_page),
            (mc, render_monte_carlo_page),
        ):
            assert 'href="../index.html"' in render(view, generated_at=CLOCK)

    def test_no_page_makes_a_network_request(self):
        """The same guarantee every other generated page carries: these
        are archival artefacts that must open with no server."""
        import re

        wf, sn, mc = self._views()
        for view, render in (
            (wf, render_walk_forward_page),
            (sn, render_sensitivity_page),
            (mc, render_monte_carlo_page),
        ):
            page = render(view, generated_at=CLOCK)
            for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket", "@import", "<link"):
                assert forbidden not in page, forbidden
            assert set(re.findall(r"https?://[^\s\"'<>)]+", page)) == {
                "http://www.w3.org/2000/svg"
            }

    def test_the_criteria_reach_every_payload_with_their_margins(self):
        wf, sn, mc = self._views()
        for view, build in (
            (wf, build_walk_forward_payload),
            (sn, build_sensitivity_payload),
            (mc, build_monte_carlo_payload),
        ):
            payload = build(view, CLOCK)
            assert payload["criteria"]
            for item in payload["criteria"]:
                assert set(item) >= {"key", "measured", "threshold", "margin", "passed"}

    def test_the_monte_carlo_payload_carries_all_three_bands(self):
        _wf, _sn, mc = self._views()
        payload = build_monte_carlo_payload(mc, CLOCK)
        for band in ("drawdown", "profit", "losing_streak"):
            assert payload[band]["points"]
            assert "observed_percentile_label" in payload[band]


class TestDeclaredPolicyCopy:
    """A declared policy page names its own rows and note; legacy is untouched."""

    _POLICY_CONFIG = SimpleNamespace(
        ruin_threshold_pct=60.0, risk_of_ruin_ceiling=None,
        risk_policy=SimpleNamespace(
            version=1, max_drawdown_pct=2.0, drawdown_percentile=90, min_profit_p10_pct=-1.0,
            ruin_enabled=True, ruin_critical_loss_pct=40.0, ruin_max_frequency_pct=5.0,
        ),
    )

    def test_legacy_payload_embeds_the_unchanged_copy(self):
        from rtb.reporting.copy_es import COPY
        from rtb.reporting.document import escape_html

        view = monte_carlo_view(_mc(), MC_CONFIG, IDENTITY, real_max_drawdown=200.0)
        assert build_monte_carlo_payload(view, CLOCK)["copy"] is COPY
        page = render_monte_carlo_page(view, generated_at=CLOCK)
        assert escape_html(str(COPY["sec_mc_drawdown_note"])) in page

    def test_policy_rows_and_note_have_their_own_labels(self):
        from rtb.reporting.copy_es import COPY, MONTE_CARLO_POLICY_COPY
        from rtb.reporting.document import escape_html

        view = monte_carlo_view(_mc(), self._POLICY_CONFIG, IDENTITY, real_max_drawdown=200.0)
        copy = build_monte_carlo_payload(view, CLOCK)["copy"]
        for row in view.criteria:
            assert isinstance(copy.get(row.key), str), row.key
        policy_note = MONTE_CARLO_POLICY_COPY["sec_mc_drawdown_note_policy"]
        assert copy["sec_mc_drawdown_note"] == policy_note
        assert copy["sec_mc_drawdown_note"] != COPY["sec_mc_drawdown_note"]
        page = render_monte_carlo_page(view, generated_at=CLOCK)
        assert "?mc_c_policy" not in page
        assert escape_html(MONTE_CARLO_POLICY_COPY["sec_mc_drawdown_note_policy"]) in page
        assert escape_html(str(COPY["sec_mc_drawdown_note"])) not in page


# --------------------------------------------------------------------------
# T4.2: the metric distribution on the Monte Carlo page
# --------------------------------------------------------------------------


def _distribution_view(
    *, recorded: bool = True, source: str = "plain source", declared: bool = True
):
    import dataclasses

    from rtb.robustness.config import MonteCarloConfig
    from rtb.robustness.engine import run_monte_carlo
    from rtb.robustness.input import PnLSeries

    series = PnLSeries(net_pnl=tuple([-40.0, 25.0, 30.0, -10.0, 55.0] * 8),
                       starting_balance=1000.0)
    config = MonteCarloConfig(n_simulations=100, seed=3, min_trades=3, risk_policy={
        "version": 1, "max_drawdown_pct": 35.0, "drawdown_percentile": 90,
        "min_profit_p10_pct": -30.0, "ruin_enabled": False,
        "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
    } if declared else None)
    result = run_monte_carlo(series, config)
    record = {
        "model": "additional_adverse_cost_v1",
        "declaration": {"source": source},
        "instrument": {"account_currency": "USD"},
        "coverage": {},
        "limitations": [],
    }
    result = dataclasses.replace(
        result, distribution=result.distribution if recorded else None, cost_stress=None)
    view = monte_carlo_view(result, config, IDENTITY, real_max_drawdown=200.0)
    return dataclasses.replace(view, currency=record["instrument"]["account_currency"])


class TestDistributionSection:
    def test_the_page_shows_every_level_the_original_row_and_coverage(self) -> None:
        from rtb.reporting.html_robustness import render_monte_carlo_page

        page = render_monte_carlo_page(_distribution_view(), generated_at=datetime(2020, 1, 1))
        assert "Distribución simulada de métricas" in page
        for label in ("Secuencia original", "Peor observado",
                      "Simulaciones definidas / evaluadas", "99 %", "92 %", "50 %"):
            assert label in page
        assert "Beneficio neto (USD)" in page
        assert "Estancamiento (posiciones de operación)" in page
        assert "no son días" in page
        assert "Política de riesgo congelada" in page
        assert "Drawdown máximo permitido (% capital inicial)" in page

    def test_the_payload_carries_the_stored_distribution_verbatim(self) -> None:
        from rtb.reporting.html_robustness import build_monte_carlo_payload

        view = _distribution_view()
        payload = build_monte_carlo_payload(view, datetime(2020, 1, 1))
        assert payload["distribution"] == view.distribution
        assert payload["risk_policy"]["max_drawdown_pct"] == 35.0

    def test_an_older_result_says_not_recorded_and_keeps_its_payload(self) -> None:
        from rtb.reporting.html_robustness import build_monte_carlo_payload, render_monte_carlo_page

        view = _distribution_view(recorded=False)
        page = render_monte_carlo_page(view, generated_at=datetime(2020, 1, 1))
        assert "Distribución no registrada" in page
        payload = build_monte_carlo_payload(view, datetime(2020, 1, 1))
        assert not {"distribution", "risk_policy", "currency"} & set(payload)

    def test_an_unevidenced_currency_is_named_not_defaulted(self) -> None:
        import dataclasses

        from rtb.reporting.html_robustness import render_monte_carlo_page

        view = dataclasses.replace(_distribution_view(), currency=None)
        page = render_monte_carlo_page(view, generated_at=datetime(2020, 1, 1))
        assert "Beneficio neto (divisa no documentada)" in page
        assert "(USD)" not in page

    def test_the_calculation_capital_is_named_by_its_provenance(self) -> None:
        """T8: only a declared policy guarantees the evidenced opening capital
        (`robustness/input.py`); a legacy page names the amount it used as a
        reference. The stored distribution and the payload are unchanged."""
        from rtb.reporting.copy_es import MONTE_CARLO_DISTRIBUTION_COPY as COPY
        from rtb.reporting.html_robustness import build_monte_carlo_payload, render_monte_carlo_page

        declared = render_monte_carlo_page(_distribution_view(), generated_at=datetime(2020, 1, 1))
        assert "<dt>Capital inicial registrado</dt><dd>1.000,00 USD</dd>" in declared
        assert "Beneficio neto (% capital inicial)" in declared
        assert "capital de referencia" not in declared
        legacy_view = _distribution_view(declared=False)
        legacy = render_monte_carlo_page(legacy_view, generated_at=datetime(2020, 1, 1))
        assert (f"<dt>{COPY['mc_dist_capital_reference']}</dt><dd>1.000,00 USD</dd>"
                in legacy)
        assert COPY["mc_dist_basis_note_reference"] in legacy
        assert "Beneficio neto (% capital de referencia)" in legacy
        assert "Drawdown máximo (% capital de referencia)" in legacy
        assert "Capital inicial registrado" not in legacy
        assert "sobre el capital inicial registrado" not in legacy
        payload = build_monte_carlo_payload(legacy_view, datetime(2020, 1, 1))
        assert payload["distribution"] == legacy_view.distribution
        assert payload["distribution"]["capital"] == {"amount": 1000.0, "basis": "initial_capital"}

    def test_hostile_identity_text_is_escaped(self) -> None:
        import dataclasses

        from rtb.reporting.html_robustness import render_monte_carlo_page

        view = dataclasses.replace(_distribution_view(), currency="<img src=x onerror=1>")
        page = render_monte_carlo_page(view, generated_at=datetime(2020, 1, 1))
        assert "<img src=x" not in page
        assert "&lt;img src=x onerror=1&gt;" in page
