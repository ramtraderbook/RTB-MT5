"""The three robustness views against the REAL engine models.

`test_reporting_robustness.py` builds its inputs from namespaces, which
is what lets those tests state one property per case without carrying a
whole `WalkForwardResult` into every one of them. It is also exactly what
`getattr`-based readers cannot be trusted on: a namespace answers every
attribute the reader asks for, including the ones the real dataclass
spells differently.

That is a defect this repository has already shipped once -- two halves
each tested, and the call site between them untested (see the `TypeError`
that died inside a correct `except` and killed a working report). So this
module reads the ACTUAL frozen dataclasses `rtb.walkforward`,
`rtb.sensitivity` and `rtb.robustness` produce, and the actual configs
the driver hands alongside them.

It deliberately asserts on the FIELDS THAT ONLY THE REAL MODEL CAN
SUPPLY -- a fold's window dates, a perturbed parameter's value (which
lives on `GridPoint.params`, NOT on `GridPointResult`), the percentile
rungs -- because those are the ones a namespace would have invented.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from rtb.reporting.models import RunIdentity
from rtb.reporting.robustness import (
    monte_carlo_view,
    sensitivity_view,
    walk_forward_view,
)
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.models import MonteCarloResult
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.models import GridPoint, GridPointResult, SensitivityResult
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.models import (
    FoldResult,
    FoldWindow,
    WalkForwardResult,
    build_walk_forward_result,
)

IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")
STAMP = datetime(2026, 8, 4, 14, 0, 0, tzinfo=UTC)

SENSITIVITY_CONFIG = SensitivityConfig(
    perturbations=(ParameterPerturbation(name="period", step=1.0, n_steps=1),)
)


def _fold(index: int, net: float) -> FoldResult:
    return FoldResult(
        index=index,
        from_date=f"{2018 + index}-01-01",
        to_date=f"{2018 + index}-12-31",
        net_profit=net,
        profit_factor=1.2,
        expected_payoff=net / 20.0,
        total_trades=20,
        max_drawdown=100.0,
        max_drawdown_percent=1.0,
    )


def _walk_forward() -> WalkForwardResult:
    """Built by the ENGINE's own aggregator, not hand-assembled.

    An earlier revision constructed `WalkForwardResult` directly and set
    `max_fold_profit_share = 112.0 / 65.7 = 1.705` -- a value
    `build_walk_forward_result` can never produce, since it divides by
    the sum of the WINNING folds (112.0 / 154.1 = 0.727). A module whose
    entire premise is "use the real dataclasses" was feeding the view a
    field the real pipeline cannot emit, and reproducing on its own
    fixture the exact 170,5 %-beside-72,7 % divergence the share fix
    removed.
    """
    results = (_fold(1, 42.1), _fold(2, -88.4), _fold(3, 112.0))
    windows = tuple(
        FoldWindow(index=r.index, from_date=r.from_date, to_date=r.to_date) for r in results
    )
    return build_walk_forward_result(windows, results)


class TestTheWalkForwardViewReadsTheRealResult:
    def test_it_carries_each_folds_own_window(self):
        """The whole reason this stage has its own page: the folds sit on
        a real time axis. A view that lost the dates would still render,
        as an unlabelled bar chart."""
        view = walk_forward_view(_walk_forward(), WalkForwardConfig(), IDENTITY)
        assert [f.index for f in view.folds] == [1, 2, 3]
        assert view.folds[0].from_date == "2019-01-01"
        assert view.folds[2].to_date == "2021-12-31"

    def test_the_criteria_come_from_the_config_the_driver_passes(self):
        config = WalkForwardConfig()
        view = walk_forward_view(_walk_forward(), config, IDENTITY)
        by_key = {c.key: c for c in view.criteria}
        assert by_key["wf_c_profitable_fraction"].measured == pytest.approx(2 / 3)
        assert by_key["wf_c_profitable_fraction"].threshold == pytest.approx(
            config.min_profitable_fold_fraction
        )
        assert by_key["wf_c_profit_share"].threshold == pytest.approx(
            config.max_fold_profit_share
        )

    def test_the_concentration_fold_is_the_one_that_carried_the_run(self):
        result = _walk_forward()
        view = walk_forward_view(result, WalkForwardConfig(), IDENTITY)
        assert view.concentration_fold is not None
        assert view.concentration_fold.index == 3
        assert view.profitable_count == 2
        # The KPI and the criterion are ONE number, against the real
        # engine's own field rather than a hand-set one.
        assert view.concentration_fold.share_of_total == pytest.approx(
            result.max_fold_profit_share
        )
        assert view.folds[1].share_of_total is None


def _sensitivity() -> SensitivityResult:
    """A baseline point plus one perturbation on each side of `period`.

    `GridPoint.params` is the ONLY carrier of the perturbed value --
    `GridPointResult` does not have it -- so a view that read the value
    off the result would report a dash for every row.
    """
    points = (
        GridPoint(index=0, param_name=None, offset=0, params={"period": 14}),
        GridPoint(index=1, param_name="period", offset=-1, params={"period": 13}),
        GridPoint(index=2, param_name="period", offset=1, params={"period": 15}),
    )
    results = (
        GridPointResult(
            index=0,
            param_name=None,
            offset=0,
            net_profit=155.3,
            profit_factor=1.3,
            expected_payoff=3.9,
            total_trades=40,
            max_drawdown=180.0,
            max_drawdown_percent=1.8,
        ),
        GridPointResult(
            index=1,
            param_name="period",
            offset=-1,
            net_profit=96.4,
            profit_factor=1.1,
            expected_payoff=2.4,
            total_trades=40,
            max_drawdown=210.0,
            max_drawdown_percent=2.1,
        ),
        GridPointResult(
            index=2,
            param_name="period",
            offset=1,
            net_profit=171.8,
            profit_factor=1.4,
            expected_payoff=4.3,
            total_trades=40,
            max_drawdown=175.0,
            max_drawdown_percent=1.75,
        ),
    )
    return SensitivityResult(
        n_points=3,
        base_params={"period": 14},
        grid_points=points,
        point_results=results,
        baseline_net_profit=155.3,
        robust_point_fraction=1.0,
        neighbor_degradation_threshold=0.30,
        worst_point_net_profit=96.4,
    )


class TestTheSensitivityViewReadsTheRealResult:
    def test_the_perturbed_value_is_recovered_from_the_grid_point(self):
        """THE ONE A NAMESPACE CANNOT CATCH. The value lives on
        `GridPoint.params[param_name]`, one model away from the result
        row every other column comes from.

        Carried as TEXT, and that is the declared shape rather than a
        slip: `params` is `Mapping[str, object]`, so the value can be a
        bool or a string as easily as a number.
        """
        view = sensitivity_view(_sensitivity(), SENSITIVITY_CONFIG, IDENTITY)
        assert len(view.curves) == 1
        values = [p.value for p in view.curves[0].points]
        assert values == ["13", "15"]

    def test_the_unperturbed_point_is_not_a_curve_of_its_own(self):
        """`param_name is None` marks the centre. Threading it into the
        curves would draw a one-point chart titled `None`."""
        view = sensitivity_view(_sensitivity(), SENSITIVITY_CONFIG, IDENTITY)
        assert [c.param_name for c in view.curves] == ["period"]
        assert view.baseline_net_profit == pytest.approx(155.3)

    def test_degradation_is_a_fall_from_the_baseline(self):
        """Positive means the perturbation did WORSE. The page inverts
        the colour on this one column, and that inversion is only correct
        if the sign means this."""
        view = sensitivity_view(_sensitivity(), SENSITIVITY_CONFIG, IDENTITY)
        points = {p.offset: p for p in view.curves[0].points}
        assert points[-1].degradation == pytest.approx((155.3 - 96.4) / 155.3)
        assert points[1].degradation is not None
        assert points[1].degradation < 0


def _monte_carlo() -> MonteCarloResult:
    return MonteCarloResult(
        n_simulations=1000,
        seed=8134729,
        methods=("cost", "reorder"),
        starting_balance=10000.0,
        dd_p50=142.0,
        dd_p80=196.0,
        dd_p90=208.0,
        dd_p95=241.0,
        profit_p10=-58.0,
        profit_p50=151.0,
        profit_p90=372.0,
        losing_streak_p50=5.0,
        losing_streak_p90=8.0,
        losing_streak_max=13,
        risk_of_ruin=0.0,
        expectancy_ci_low=-0.09,
        expectancy_ci_mid=1.16,
        expectancy_ci_high=2.41,
        prob_end_negative=0.21,
    )


class TestTheMonteCarloViewReadsTheRealResult:
    def test_the_three_bands_come_off_the_real_percentile_fields(self):
        view = monte_carlo_view(_monte_carlo(), MonteCarloConfig(), IDENTITY)
        assert [p[1] for p in view.drawdown.points] == [142.0, 196.0, 208.0, 241.0]
        assert [p[1] for p in view.profit.points] == [-58.0, 151.0, 372.0]
        assert [p[1] for p in view.losing_streak.points] == [5.0, 8.0, 13.0]

    def test_the_observed_label_names_a_rung_it_cleared(self):
        """215.10 is past p90 and short of p95, so the label is `p90` --
        NOT an interpolated 92nd percentile, which the result does not
        carry the simulations to compute."""
        view = monte_carlo_view(
            _monte_carlo(), MonteCarloConfig(), IDENTITY, real_max_drawdown=215.10
        )
        assert view.drawdown.observed_percentile_label == "p90"

    def test_the_expectancy_interval_is_read_whole(self):
        view = monte_carlo_view(_monte_carlo(), MonteCarloConfig(), IDENTITY)
        assert view.expectancy_low == pytest.approx(-0.09)
        assert view.expectancy_high == pytest.approx(2.41)
        assert view.expectancy_crosses_zero is True

    def test_the_gate_criterion_compares_the_real_drawdown_to_p90(self):
        """This test is the reason to distrust a restatement.

        It shipped as `..._to_p95` asserting `passed is True` for exactly
        these numbers -- and the gate REJECTS them: 215.10 is past
        `dd_p90 = 208`. A test named after the gate pinned the opposite
        of what the gate does, so the wrong contract was frozen rather
        than caught. The structural answer is
        `test_reporting_gate_agreement.py`, which runs the real criterion
        instead of naming it.
        """
        view = monte_carlo_view(
            _monte_carlo(), MonteCarloConfig(), IDENTITY, real_max_drawdown=215.10
        )
        by_key = {c.key: c for c in view.criteria}
        assert by_key["mc_c_real_vs_p90"].measured == pytest.approx(215.10)
        assert by_key["mc_c_real_vs_p90"].threshold == pytest.approx(208.0)
        assert by_key["mc_c_real_vs_p90"].passed is False


class TestEveryViewSurvivesTheRenderer:
    """A view that builds and then cannot be rendered is worth nothing.

    `embed_json(allow_nan=False)` refuses a non-finite number and costs
    the WHOLE page, so the assembly is only proven once the page exists.
    """

    def test_all_three_pages_render_from_the_real_models(self):
        from rtb.reporting.html_robustness import (
            render_monte_carlo_page,
            render_sensitivity_page,
            render_walk_forward_page,
        )

        pages = (
            render_walk_forward_page(
                walk_forward_view(_walk_forward(), WalkForwardConfig(), IDENTITY),
                generated_at=STAMP,
            ),
            render_sensitivity_page(
                sensitivity_view(_sensitivity(), SENSITIVITY_CONFIG, IDENTITY),
                generated_at=STAMP,
            ),
            render_monte_carlo_page(
                monte_carlo_view(
                    _monte_carlo(),
                    MonteCarloConfig(),
                    IDENTITY,
                    real_max_drawdown=215.10,
                ),
                generated_at=STAMP,
            ),
        )
        for page in pages:
            assert page.lstrip().startswith("<!doctype html>")
            assert "report-data" in page
            # `html_robustness._label()` returns `f"?{key}"` for a key
            # `copy_es.COPY` does not define, and that string reaches the
            # generated HTML verbatim.
            #
            # THIS USED TO CHECK `"?rb_"` ALONE AND COULD NOT FAIL: no
            # `rb_` key is read at RENDER time at all -- the two that
            # exist are read by the page scripts, in the browser. So the
            # one prefix it tested was the one prefix that could never
            # appear. It now refuses the fallback outright, whatever the
            # key, which is the only version of this assertion that
            # cannot be satisfied by choosing the wrong prefix.
            assert not re.search(r"\?[a-z][a-z0-9_]{3,}", page), (
                "an unresolved copy key reached the rendered page"
            )
