"""The panels must AGREE with the gates. Checked, not asserted in prose.

`rtb.reporting.criteria`'s module docstring has always said the page and
the gate may never disagree. That was an aspiration and it was wrong
within one review round: two blind judges independently found that all
THREE panels restated their gate from memory and all three restatements
were wrong.

- walk-forward omitted the fixed `total_net_profit > 0` term, so folds
  netting `[+10, +10, +10, -40]` rendered a green `cumple 3/3` for a run
  the gate rejected;
- sensitivity omitted the fixed `baseline_net_profit > 0` term (same
  false PASS) AND scored the worst single point against a band the gate
  applies to a FRACTION of points (a false FAIL, in the other direction);
- Monte Carlo compared the real drawdown against `dd_p95` while
  `default_monte_carlo_criterion` -- the one the driver installs, by
  passing no `criterion=` at all -- compares against `dd_p90`. On the
  reference numbers the page printed `cumple` with a +25.90 margin
  directly beneath a headline correctly reading "supera el p90".

Correcting three thresholds would leave the same restatement, one round
younger. So this module runs the REAL gate criterion and the panel over
the SAME result and asserts they reach the same verdict -- including on
both sides of every boundary, which is where a restatement drifts first.

## What "the panel's verdict" means here

The pages compute it as `RTBCriteria.tally()`: judged = criteria with a
non-None `passed`, and the stage is clean when every judged one passed.
`_panel_verdict()` below is that same rule in Python. If the JS and this
diverge the page lies again, which is why `test_the_tally_rule_matches_
the_page` pins the JS source against it.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime

import pytest

from rtb.campaign.montecarlo_gate import (
    default_monte_carlo_criterion,
    monte_carlo_criterion_from_config,
)
from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionPolicy,
    evaluate_oos_promotion,
)
from rtb.campaign.sensitivity_gate import sensitivity_criterion_from_config
from rtb.campaign.walk_forward_gate import walk_forward_criterion_from_config
from rtb.orchestrator.driver import _oos_promotion_passes, _oos_significance_evidence
from rtb.reporting.models import RunIdentity
from rtb.reporting.robustness import (
    monte_carlo_view,
    sensitivity_view,
    true_walk_forward_view,
    walk_forward_view,
)
from rtb.reporting.significance import NORMAL_APPROXIMATION_MINIMUM_COUNT
from rtb.reporting.sink import ReportWriter, scan_reports
from rtb.reports_root import parse_report_stem
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.models import MonteCarloResult
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    build_sensitivity_result,
)
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.models import FoldResult, FoldWindow, build_walk_forward_result
from rtb.walkforward.professional import (
    ForwardMetrics,
    FrozenSelection,
    ProfessionalWalkForwardConfig,
    WalkForwardMode,
    build_forward_windows,
    run_true_walk_forward,
    true_walk_forward_verdict,
)

IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")


_OOS_POLICY = OOSPromotionPolicy.calibrated_defaults()
_OOS_PASSING_METRICS: dict[str, object] = {
    "trades": 50,
    "net_results": (1.0,) * 45 + (-1.0,) * 5,
    "net_profit": 1.0,
    "stressed_net_expectancy": 0.1,
    "max_drawdown_pct": 20.0,
    "max_profit_concentration": 0.5,
    "profitable_subperiod_fraction": 0.6,
    "is_degradation": 0.5,
}
_OOS_BOUNDARIES = {
    "minimum_stressed_net_expectancy": (0.0, 0.000001),
    "maximum_drawdown_pct": (20.000001, 20.0),
    "maximum_profit_concentration": (0.500001, 0.5),
    "minimum_profitable_subperiod_fraction": (0.599999, 0.6),
    "maximum_is_degradation": (0.500001, 0.5),
    "net_profit": (0.0, 0.000001),
}
_OOS_METRIC_FOR_BOUNDARY = {
    "minimum_stressed_net_expectancy": "stressed_net_expectancy",
    "maximum_drawdown_pct": "max_drawdown_pct",
    "maximum_profit_concentration": "max_profit_concentration",
    "minimum_profitable_subperiod_fraction": "profitable_subperiod_fraction",
    "maximum_is_degradation": "is_degradation",
    "net_profit": "net_profit",
}
_POLICY_THRESHOLD_FIELDS = {
    field.name for field in dataclasses.fields(_OOS_POLICY) if field.name != "version"
}
assert set(_OOS_BOUNDARIES) == (
    _POLICY_THRESHOLD_FIELDS - {"minimum_normal_approximation_count"}
) | {"net_profit"}
assert _OOS_POLICY.minimum_normal_approximation_count == NORMAL_APPROXIMATION_MINIMUM_COUNT
assert set(_OOS_METRIC_FOR_BOUNDARY) == set(_OOS_BOUNDARIES)


@pytest.mark.parametrize("boundary", tuple(_OOS_BOUNDARIES))
@pytest.mark.parametrize("side", (0, 1), ids=("rejecting-side", "passing-side"))
def test_installed_oos_promotion_agrees_with_policy_on_every_boundary(
    boundary: str, side: int
) -> None:
    metrics = dict(_OOS_PASSING_METRICS)
    metrics[_OOS_METRIC_FOR_BOUNDARY[boundary]] = _OOS_BOUNDARIES[boundary][side]
    evaluated = evaluate_oos_promotion(
        metrics, policy=_OOS_POLICY, search_cost=1,
        significance=_oos_significance_evidence(tuple(metrics["net_results"]), policy=_OOS_POLICY),
    )
    installed = _oos_promotion_passes(metrics, policy=_OOS_POLICY, search_cost=1)
    assert installed is (evaluated.verdict is EvidenceVerdict.PASS)
    assert installed is bool(side)


def _panel_verdict(view: object) -> bool:
    """The page's own rule, in Python.

    `frontend/report/shared/criteria.js`: a criterion counts as JUDGED
    when `passed` is not null, and the stage reads clean when there is at
    least one judged criterion and every one of them passed.
    """
    judged = [c for c in view.criteria if c.passed is not None]
    return bool(judged) and all(c.passed for c in judged)


# --------------------------------------------------------------------------
# walk-forward
# --------------------------------------------------------------------------


def _fold(index: int, net: float, trades: int = 30) -> FoldResult:
    return FoldResult(
        index=index,
        from_date=f"{2018 + index}-01-01",
        to_date=f"{2018 + index}-12-31",
        net_profit=net,
        profit_factor=1.2,
        expected_payoff=net / max(trades, 1),
        total_trades=trades,
        max_drawdown=100.0,
        max_drawdown_percent=1.0,
    )


def _walk_forward(nets: list[float]):
    results = tuple(_fold(i + 1, net) for i, net in enumerate(nets))
    windows = tuple(
        FoldWindow(index=r.index, from_date=r.from_date, to_date=r.to_date) for r in results
    )
    return build_walk_forward_result(windows, results)


WALK_FORWARD_CASES = [
    pytest.param([40.0, 50.0, 60.0, -10.0, 30.0], id="healthy"),
    # THE ONE THE OMISSION LET THROUGH. Profitable fraction 0.75 and
    # concentration 0.33 both clear comfortably; the total is -10.
    pytest.param([10.0, 10.0, 10.0, -40.0], id="clears-both-but-loses-money"),
    pytest.param([10.0, 10.0, 10.0, -30.0], id="nets-exactly-zero"),
    pytest.param([-80.0, -10.0, -10.0], id="every-fold-loses"),
    pytest.param([200.0, 5.0, 5.0, 5.0, 5.0], id="one-fold-carries-it"),
    pytest.param([1.0, 1.0, 1.0, -1.0, -1.0], id="fraction-exactly-at-the-floor"),
    # CONCENTRATION EXACTLY AT THE 0.65 CEILING: 65 / (65+35) = 0.65.
    # Without this case, setting `strict=True` on `wf_c_profit_share` --
    # the exact error class this module exists to catch -- leaves the
    # whole suite green. The prose claimed "both sides of every boundary"
    # before this case existed, which was an overclaim about the guard.
    pytest.param([65.0, 20.0, 15.0], id="concentration-exactly-at-the-ceiling"),
    pytest.param([66.0, 20.0, 14.0], id="concentration-just-past-the-ceiling"),
    pytest.param([100.0], id="single-fold"),
]


class TestWalkForwardAgrees:
    @pytest.mark.parametrize("nets", WALK_FORWARD_CASES)
    def test_the_panel_reaches_the_gates_verdict(self, nets):
        config = WalkForwardConfig()
        result = _walk_forward(nets)
        gate = walk_forward_criterion_from_config(config)(result)
        panel = _panel_verdict(walk_forward_view(result, config, IDENTITY))
        assert panel is gate

    def test_the_concentration_kpi_is_the_gates_own_statistic(self):
        """The KPI naming the fold and the criterion scoring it must be
        the SAME NUMBER. They were not: one divided by the gross profit
        and the other by the absolute total, so the reference fold set
        put 170,5 % in the KPI beside 72,7 % in the criteria row."""
        result = _walk_forward([42.1, -88.4, 112.0])
        view = walk_forward_view(result, WalkForwardConfig(), IDENTITY)
        assert view.concentration_fold is not None
        assert view.concentration_fold.share_of_total == pytest.approx(
            result.max_fold_profit_share
        )
        assert view.concentration_fold.index == 3

    def test_a_losing_fold_has_no_share_of_the_profit(self):
        view = walk_forward_view(_walk_forward([42.1, -88.4, 112.0]), WalkForwardConfig(), IDENTITY)
        assert view.folds[1].share_of_total is None

    def test_an_all_losing_run_names_no_largest_contributor(self):
        """The inversion the old signed denominator carried: shares
        `[-0.80, -0.10, -0.10]` made a signed `max()` name the fold that
        lost the LEAST as the largest contributor."""
        result = _walk_forward([-80.0, -10.0, -10.0])
        view = walk_forward_view(result, WalkForwardConfig(), IDENTITY)
        assert view.concentration_fold is None
        assert all(fold.share_of_total is None for fold in view.folds)


def _true_walk_forward(nets: list[float], *, trades: int = 10):
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, len(nets), 20, 5, 5)
    windows = build_forward_windows("2020-01-01", "2021-06-01", config)
    return config, run_true_walk_forward(
        windows,
        select_fn=lambda window: FrozenSelection(
            {}, window.train_from, window.train_to, "a" * 64
        ),
        evaluate_fn=lambda window, _params: ForwardMetrics(nets[window.index], trades),
    )


@pytest.mark.parametrize(
    "nets,trades",
    [
        ([0.0, 0.0, 0.0], 10),
        ([65.0, 20.0, 15.0], 10),
        ([66.0, 20.0, 14.0], 10),
        ([40.0, 35.0, 25.0], 9),
    ],
)
def test_true_walk_forward_panel_agrees_with_promotion_verdict(nets, trades):
    config, result = _true_walk_forward(nets, trades=trades)
    view = true_walk_forward_view(result, config, IDENTITY)
    assert _panel_verdict(view) is (true_walk_forward_verdict(result, config) == "PASS")
    concentration = next(item for item in view.criteria if item.key == "twf_c_profit_share")
    assert concentration.margin == pytest.approx(
        config.max_fold_profit_share - concentration.measured
    )


def test_true_walk_forward_sink_keeps_forward_measurement_distinct(tmp_path):
    config, result = _true_walk_forward([40.0, -5.0, 25.0], trades=9)
    identity = dataclasses.replace(IDENTITY, stage="true-walk-forward")
    writer = ReportWriter(root=tmp_path, clock=lambda: datetime(2026, 8, 22, 12, 0, 0))
    outcome = writer.emit_true_walk_forward(true_walk_forward_view(result, config, identity))
    page = outcome.page_path.read_text(encoding="utf-8")
    assert "<title>True walk-forward · EURUSD · cand-001</title>" in page
    assert '"title_key": "twf_title"' in page
    assert '"verdict": "INCONCLUSIVE"' in page
    assert '"twf_c_profitable_fraction": "Fracción de ventanas forward en positivo"' in page
    assert '"twf_c_profit_share": "Concentración: mayor aporte de una ventana forward"' in page
    assert '"twf_c_min_trades": "Operaciones en la ventana forward más flaca"' in page
    assert 'verdict === "INCONCLUSIVE"' in page


# --------------------------------------------------------------------------
# sensitivity
# --------------------------------------------------------------------------

SENSITIVITY_CONFIG = SensitivityConfig(
    perturbations=(ParameterPerturbation(name="period", step=1.0, n_steps=2),)
)


def _sensitivity(baseline: float, neighbours: list[float]):
    points = [GridPoint(index=0, param_name=None, offset=0, params={"period": 14})]
    results = [
        GridPointResult(
            index=0,
            param_name=None,
            offset=0,
            net_profit=baseline,
            profit_factor=1.3,
            expected_payoff=baseline / 40.0,
            total_trades=40,
            max_drawdown=180.0,
            max_drawdown_percent=1.8,
        )
    ]
    for position, net in enumerate(neighbours, start=1):
        offset = position if position % 2 else -position
        points.append(
            GridPoint(
                index=position, param_name="period", offset=offset, params={"period": 14 + offset}
            )
        )
        results.append(
            GridPointResult(
                index=position,
                param_name="period",
                offset=offset,
                net_profit=net,
                profit_factor=1.1,
                expected_payoff=net / 40.0,
                total_trades=40,
                max_drawdown=200.0,
                max_drawdown_percent=2.0,
            )
        )
    return build_sensitivity_result(
        base_params={"period": 14},
        grid_points=tuple(points),
        point_results=tuple(results),
        max_neighbor_profit_degradation=SENSITIVITY_CONFIG.max_neighbor_profit_degradation,
    )


SENSITIVITY_CASES = [
    pytest.param(155.3, [140.0, 150.0, 160.0, 145.0], id="healthy"),
    # THE FALSE PASS: a losing baseline makes every degradation None, so
    # the panel used to score a clean sweep on a rejected candidate.
    pytest.param(-50.0, [30.0, 30.0, 30.0, 30.0], id="baseline-loses-money"),
    pytest.param(0.0, [30.0, 30.0, 30.0, 30.0], id="baseline-exactly-zero"),
    # THE FALSE FAIL: one point far outside the band, but the FRACTION
    # inside it still clears, which is what the gate scores.
    pytest.param(100.0, [95.0, 95.0, 95.0, 95.0, 95.0, 95.0, 95.0, 95.0, 95.0, 5.0],
                 id="one-bad-point-fraction-still-clears"),
    pytest.param(100.0, [10.0, 10.0, 10.0, 10.0], id="collapses-off-the-peak"),
    pytest.param(100.0, [200.0, 190.0, 180.0, 170.0], id="neighbours-all-beat-the-centre"),
    # ROBUST FRACTION EXACTLY AT THE 0.70 FLOOR: 7 of 10 inside the band.
    # Same reason as the walk-forward ceiling case above.
    pytest.param(100.0, [95.0] * 7 + [5.0] * 3, id="fraction-exactly-at-the-floor"),
    pytest.param(100.0, [95.0] * 6 + [5.0] * 4, id="fraction-just-under-the-floor"),
]


class TestSensitivityAgrees:
    @pytest.mark.parametrize("baseline,neighbours", [p.values for p in SENSITIVITY_CASES],
                             ids=[p.id for p in SENSITIVITY_CASES])
    def test_the_panel_reaches_the_gates_verdict(self, baseline, neighbours):
        result = _sensitivity(baseline, neighbours)
        gate = sensitivity_criterion_from_config(SENSITIVITY_CONFIG)(result)
        panel = _panel_verdict(sensitivity_view(result, SENSITIVITY_CONFIG, IDENTITY))
        assert panel is gate

    def test_the_worst_point_is_shown_but_never_scored(self):
        """It stays on the page -- it is a real and useful number -- and
        it carries no threshold, because the gate does not apply the
        degradation band to it."""
        result = _sensitivity(100.0, [95.0] * 9 + [5.0])
        view = sensitivity_view(result, SENSITIVITY_CONFIG, IDENTITY)
        worst = next(c for c in view.criteria if c.key == "sn_c_degradation")
        assert worst.measured == pytest.approx(0.95)
        assert worst.threshold is None
        assert worst.passed is None


@pytest.mark.parametrize(
    "baseline,neighbours,expected",
    [
        (100.0, [100.0] * 4 + [0.0], True),
        (100.0, [100.0] * 3 + [0.0] * 2, False),
        (100.0, [50.0] * 5, True),
        (100.0, [49.9] * 5, False),
        (100.0, [0.0, 0.0, 100.0, 100.0, 100.0], False),
        (100.0, [0.1, 0.1, 100.0, 100.0, 100.0], True),
        (0.0, [100.0] * 5, False),
        (100.0, [46.7] + [89.5] * 17, True),
    ],
)
def test_distribution_policy_gate_and_panel_agree(baseline, neighbours, expected):
    from rtb.sensitivity.profile_config import parse_sensitivity_config

    config = parse_sensitivity_config({
        "mode": "distribution-oat-v1",
        "perturbations": [{"name": "period", "step": 1.0, "n_steps": 2}],
        "criterion": {"version": "distribution-v1"},
    })
    result = _sensitivity(baseline, neighbours)
    assert sensitivity_criterion_from_config(config)(result) is expected
    assert _panel_verdict(sensitivity_view(result, config, IDENTITY)) is expected
    if len(neighbours) == 18:
        legacy = dataclasses.replace(SENSITIVITY_CONFIG, min_robust_point_fraction=1.0)
        assert sensitivity_criterion_from_config(legacy)(result) is False


def test_distribution_type7_and_report_labels():
    from rtb.reporting.html_robustness import build_sensitivity_payload
    from rtb.sensitivity.profile_config import distribution_statistics, parse_sensitivity_config

    result = _sensitivity(100.0, [20.0, 40.0, 60.0, 80.0])
    assert distribution_statistics(result) == (1.0, 50.0, 35.0)
    config = parse_sensitivity_config({
        "mode": "distribution-oat-v1",
        "perturbations": [{"name": "period", "step": 1.0}],
        "criterion": {"version": "distribution-v1"},
    })
    view = sensitivity_view(result, config, IDENTITY)
    payload = build_sensitivity_payload(view, datetime(2026, 1, 1))
    for key in ("sn_c_profitable_fraction", "sn_c_median_retention", "sn_c_p25_profit"):
        assert payload["copy"][key] != key
    assert next(row for row in view.criteria if row.key == "sn_c_worst_point").threshold is None
    zero_view = sensitivity_view(_sensitivity(100.0, [0.0, 0.0, 100.0, 100.0, 100.0]),
                                 config, IDENTITY)
    p25 = next(row for row in zero_view.criteria if row.key == "sn_c_p25_profit")
    assert p25.measured == 0.0 and p25.strict and p25.passed is False


# --------------------------------------------------------------------------
# monte carlo
# --------------------------------------------------------------------------


def _monte_carlo(*, dd_p90: float, dd_p95: float, ruin: float = 0.0) -> MonteCarloResult:
    return MonteCarloResult(
        n_simulations=1000,
        seed=8134729,
        methods=("cost", "reorder"),
        starting_balance=10000.0,
        dd_p50=142.0,
        dd_p80=196.0,
        dd_p90=dd_p90,
        dd_p95=dd_p95,
        profit_p10=-58.0,
        profit_p50=151.0,
        profit_p90=372.0,
        losing_streak_p50=5.0,
        losing_streak_p90=8.0,
        losing_streak_max=13,
        risk_of_ruin=ruin,
        expectancy_ci_low=-0.09,
        expectancy_ci_mid=1.16,
        expectancy_ci_high=2.41,
        prob_end_negative=0.21,
    )


MONTE_CARLO_CASES = [
    pytest.param(150.0, 0.0, id="comfortably-inside"),
    # THE ONE THE p95 RESTATEMENT GOT WRONG: between p90 and p95.
    pytest.param(215.10, 0.0, id="between-p90-and-p95"),
    pytest.param(208.0, 0.0, id="exactly-on-p90"),
    pytest.param(260.0, 0.0, id="past-p95"),
    # A ruin ceiling breach the INSTALLED criterion does not evaluate.
    pytest.param(150.0, 0.30, id="ruin-breach-that-the-gate-ignores"),
]


class TestMonteCarloAgrees:
    @pytest.mark.parametrize("real_dd,ruin", [p.values for p in MONTE_CARLO_CASES],
                             ids=[p.id for p in MONTE_CARLO_CASES])
    def test_the_panel_reaches_the_gates_verdict(self, real_dd, ruin):
        result = _monte_carlo(dd_p90=208.0, dd_p95=241.0, ruin=ruin)
        gate = default_monte_carlo_criterion(result, real_dd)
        panel = _panel_verdict(
            monte_carlo_view(
                result, MonteCarloConfig(), IDENTITY, real_max_drawdown=real_dd
            )
        )
        assert panel is gate

    def test_the_drawdown_row_names_p90_and_compares_against_it(self):
        result = _monte_carlo(dd_p90=208.0, dd_p95=241.0)
        view = monte_carlo_view(
            result, MonteCarloConfig(), IDENTITY, real_max_drawdown=215.10
        )
        row = next(c for c in view.criteria if c.key == "mc_c_real_vs_p90")
        assert row.threshold == pytest.approx(208.0)
        assert row.passed is False
        assert not any(c.key == "mc_c_real_vs_p95" for c in view.criteria)

    def test_the_ruin_ceiling_is_context_because_the_driver_does_not_install_it(self):
        view = monte_carlo_view(
            _monte_carlo(dd_p90=208.0, dd_p95=241.0, ruin=0.30),
            MonteCarloConfig(),
            IDENTITY,
            real_max_drawdown=150.0,
        )
        row = next(c for c in view.criteria if c.key == "mc_c_risk_of_ruin")
        assert row.measured == pytest.approx(0.30)
        assert row.threshold is None
        assert row.passed is None


class TestTheMonteCarloPanelAgreesToo:
    """The Monte Carlo page does NOT call `tally()`.

    Its outcome panel is a statement about ONE comparison -- the real
    drawdown against the rung the gate refuses on -- so `_panel_verdict`
    above does not describe what that page renders, and a re-judgment
    caught the panel disagreeing with the gate on the boundary while the
    tally test stayed green. `drawdown_verdict` is the value the page
    actually branches on, so it is what has to agree.
    """

    @pytest.mark.parametrize(
        "real_dd,expected",
        [
            (150.0, "within"),
            (207.99, "within"),
            # THE BOUNDARY. `observed_percentile_label` is inclusive and
            # returns "p90" here, which is what used to paint the panel
            # amber -- while the gate's `<=` passes the candidate.
            (208.0, "within"),
            (208.01, "beyond"),
            (215.10, "beyond"),
            (260.0, "beyond"),
        ],
    )
    def test_the_panels_tone_follows_the_gate_across_the_boundary(self, real_dd, expected):
        result = _monte_carlo(dd_p90=208.0, dd_p95=241.0)
        view = monte_carlo_view(
            result, MonteCarloConfig(), IDENTITY, real_max_drawdown=real_dd
        )
        assert view.drawdown_verdict == expected
        assert (view.drawdown_verdict == "within") is default_monte_carlo_criterion(
            result, real_dd
        )

    def test_an_unsupplied_drawdown_is_absent_not_ordinary(self):
        """"Nobody passed the real drawdown" and "the real drawdown was
        ordinary" are different statements, and `real_max_drawdown` is
        optional on this view. Collapsing them printed a confident,
        flattering claim about a comparison that never happened."""
        view = monte_carlo_view(
            _monte_carlo(dd_p90=208.0, dd_p95=241.0), MonteCarloConfig(), IDENTITY
        )
        assert view.drawdown_verdict == "absent"


def _policy_config(**changes: object) -> MonteCarloConfig:
    # Test-only operational values; never program defaults.
    policy = {
        "version": 1, "max_drawdown_pct": 2.0, "drawdown_percentile": 90,
        "min_profit_p10_pct": -1.0, "ruin_enabled": True,
        "ruin_critical_loss_pct": 40.0, "ruin_max_frequency_pct": 5.0,
    }
    policy.update(changes)
    return MonteCarloConfig(ruin_threshold_pct=60.0, risk_policy=policy)


POLICY_CASES = [
    # dd_p90, profit_p10, ruin -- the budget is 200.0, the P10 floor -100.0, ruin 5 %.
    pytest.param(200.0, -100.0, 0.05, id="every-boundary-inclusive"),
    pytest.param(200.01, 0.0, 0.0, id="drawdown-over-budget"),
    pytest.param(150.0, -100.01, 0.0, id="profit-p10-under-floor"),
    pytest.param(150.0, 0.0, 0.0501, id="ruin-frequency-over-maximum"),
]


class TestTheDeclaredPolicyPanelAgreesWithTheGate:
    @pytest.mark.parametrize("dd_p90,profit_p10,ruin", [p.values for p in POLICY_CASES],
                             ids=[p.id for p in POLICY_CASES])
    def test_the_panel_reaches_the_policy_verdict(self, dd_p90, profit_p10, ruin):
        config = _policy_config()
        result = dataclasses.replace(
            _monte_carlo(dd_p90=dd_p90, dd_p95=999.0, ruin=ruin), profit_p10=profit_p10
        )
        gate = monte_carlo_criterion_from_config(config)(result, 9999.0)
        view = monte_carlo_view(result, config, IDENTITY, real_max_drawdown=9999.0)
        assert _panel_verdict(view) is gate

    def test_policy_rows_state_their_declared_lines(self):
        view = monte_carlo_view(_monte_carlo(dd_p90=150.0, dd_p95=999.0), _policy_config(),
                                IDENTITY, real_max_drawdown=9999.0)
        rows = {row.key: row for row in view.criteria}
        assert rows["mc_c_policy_drawdown"].threshold == pytest.approx(200.0)
        assert rows["mc_c_policy_drawdown"].measured == pytest.approx(150.0)
        assert rows["mc_c_policy_profit_p10"].threshold == pytest.approx(-100.0)
        assert rows["mc_c_policy_ruin_frequency"].threshold == pytest.approx(0.05)
        # The legacy comparison stays visible as context and no longer decides.
        assert rows["mc_c_real_vs_p90"].passed is None
        assert "mc_c_risk_of_ruin" not in rows

    def test_disabled_ruin_is_context_only(self):
        config = _policy_config(ruin_enabled=False, ruin_critical_loss_pct=None,
                                ruin_max_frequency_pct=None)
        view = monte_carlo_view(_monte_carlo(dd_p90=150.0, dd_p95=999.0, ruin=0.9), config,
                                IDENTITY, real_max_drawdown=9999.0)
        rows = {row.key: row for row in view.criteria}
        assert "mc_c_policy_ruin_frequency" not in rows
        assert rows["mc_c_risk_of_ruin"].passed is None
        assert _panel_verdict(view) is True

    def test_the_real_drawdown_reading_stays_descriptive_under_a_policy(self):
        result = _monte_carlo(dd_p90=208.0, dd_p95=241.0)
        assert monte_carlo_view(result, _policy_config(), IDENTITY,
                                real_max_drawdown=215.10).drawdown_verdict == "beyond"
        assert monte_carlo_view(result, _policy_config(), IDENTITY,
                                real_max_drawdown=208.0).drawdown_verdict == "within"


class TestTheExpectancyVerdictPartitionsTheInterval:
    """The Python half of the fix that C4 produced, which had no test.

    Reverting `expectancy_verdict` to the two-valued form left every
    Python AND every JavaScript suite green -- the page tests inject the
    verdict string into their payload rather than deriving it, so the
    only thing that could have caught a regression was this.
    """

    @pytest.mark.parametrize(
        "low,high,expected",
        [
            (0.20, 2.40, "above"),
            (-0.09, 2.41, "crosses"),
            # THE ONE A BOOLEAN COULD NOT CARRY.
            (-2.40, -0.20, "below"),
            # Both boundaries belong to `crosses`: an interval touching
            # zero has not excluded it.
            (0.0, 2.40, "crosses"),
            (-2.40, 0.0, "crosses"),
            (0.0, 0.0, "crosses"),
        ],
    )
    def test_every_interval_lands_in_exactly_one_branch(self, low, high, expected):
        result = dataclasses.replace(
            _monte_carlo(dd_p90=208.0, dd_p95=241.0),
            expectancy_ci_low=low,
            expectancy_ci_mid=(low + high) / 2.0,
            expectancy_ci_high=high,
        )
        view = monte_carlo_view(result, MonteCarloConfig(), IDENTITY)
        assert view.expectancy_verdict == expected

    def test_below_is_never_reported_as_above(self):
        """The specific regression, stated on its own so a future reader
        sees the failure rather than the taxonomy."""
        result = dataclasses.replace(
            _monte_carlo(dd_p90=208.0, dd_p95=241.0),
            expectancy_ci_low=-2.40,
            expectancy_ci_mid=-1.10,
            expectancy_ci_high=-0.20,
        )
        assert monte_carlo_view(
            result, MonteCarloConfig(), IDENTITY
        ).expectancy_verdict != "above"


class TestTheTallyRuleMatchesThePage:
    """`_panel_verdict` is only meaningful if it IS the page's rule.

    A source-text check, and the weakest thing in this module -- naming a
    symbol is not running it. It is here because the three page tests
    already EXECUTE `RTBCriteria.tally()` under jsdom; what this adds is
    that the Python mirror above cannot drift from the JS silently.
    """

    def test_the_js_counts_judged_as_passed_not_null(self):
        from pathlib import Path

        source = (
            Path(__file__).resolve().parents[2]
            / "frontend"
            / "report"
            / "shared"
            / "criteria.js"
        ).read_text(encoding="utf-8")
        # The two halves of the rule `_panel_verdict` mirrors.
        assert "item.passed !== null" in source
        assert "judged" in source and "passed" in source


def test_durable_reports_reuse_timestamped_pages_and_remain_parseable(tmp_path):
    """Durable evidence re-drives reuse one readable report page."""
    writer = ReportWriter(root=tmp_path, clock=lambda: datetime(2026, 8, 22, 12, 0, 0))
    true_config, true_result = _true_walk_forward([40.0, -5.0, 25.0], trades=9)
    true_view = true_walk_forward_view(
        true_result, true_config, dataclasses.replace(IDENTITY, stage="true-walk-forward")
    )
    sensitivity_view_value = sensitivity_view(
        _sensitivity(155.3, [140.0, 150.0, 160.0, 145.0]),
        SENSITIVITY_CONFIG,
        dataclasses.replace(IDENTITY, stage="sensitivity"),
    )

    true_first = writer.emit_true_walk_forward(true_view)
    true_second = writer.emit_true_walk_forward(true_view)
    sensitivity_first = writer.emit_sensitivity(sensitivity_view_value)
    sensitivity_second = writer.emit_sensitivity(sensitivity_view_value)

    assert true_first.page_path == true_second.page_path
    assert sensitivity_first.page_path == sensitivity_second.page_path
    assert parse_report_stem(true_first.page_path.stem) == (
        "true-walk-forward", "2026-08-22 12:00:00"
    )
    assert parse_report_stem(sensitivity_first.page_path.stem) == (
        "sensitivity", "2026-08-22 12:00:00"
    )
    entries = {entry.name: entry for entry in scan_reports(tmp_path)}
    assert entries[true_first.page_path.name].stage == "true-walk-forward"
    assert entries[sensitivity_first.page_path.name].stage == "sensitivity"

    ordinary = writer.emit_walk_forward(
        walk_forward_view(_walk_forward([40.0, 50.0, 60.0]), WalkForwardConfig(), IDENTITY)
    )
    ordinary_retry = writer.emit_walk_forward(
        walk_forward_view(_walk_forward([40.0, 50.0, 60.0]), WalkForwardConfig(), IDENTITY)
    )
    assert ordinary.page_path != ordinary_retry.page_path


def test_durable_report_rerenders_legacy_or_different_verdict_pages(tmp_path):
    writer = ReportWriter(root=tmp_path, clock=lambda: datetime(2026, 8, 22, 12, 0, 0))
    config, result = _true_walk_forward([40.0, -5.0, 25.0], trades=9)
    view = true_walk_forward_view(
        result, config, dataclasses.replace(IDENTITY, stage="true-walk-forward")
    )
    legacy = tmp_path / IDENTITY.slug / "true-walk-forward-20260821-113000.html"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("legacy", encoding="utf-8")

    outcome = writer.emit_true_walk_forward(view)
    sensitivity = sensitivity_view(
        _sensitivity(155.3, [140.0, 150.0, 160.0, 145.0]),
        SENSITIVITY_CONFIG,
        dataclasses.replace(IDENTITY, stage="sensitivity"),
    )
    legacy_sensitivity = legacy.with_name("sensitivity-20260821-113001.html")
    legacy_sensitivity.write_text("legacy sensitivity", encoding="utf-8")
    sensitivity_outcome = writer.emit_sensitivity(sensitivity)

    assert outcome.page_path != legacy
    assert sensitivity_outcome.page_path != legacy_sensitivity
    assert legacy.read_text(encoding="utf-8") == "legacy"
    assert legacy_sensitivity.read_text(encoding="utf-8") == "legacy sensitivity"
    assert len(list(legacy.parent.glob("true-walk-forward-*.html"))) == 2
    assert len(list(legacy.parent.glob("sensitivity-*.html"))) == 2

    passing_config, passing_result = _true_walk_forward([40.0, -5.0, 25.0], trades=10)
    rerendered = writer.emit_true_walk_forward(
        true_walk_forward_view(
            passing_result,
            passing_config,
            dataclasses.replace(IDENTITY, stage="true-walk-forward"),
        )
    )
    assert rerendered.page_path != outcome.page_path
    assert '"verdict": "PASS"' in rerendered.page_path.read_text(encoding="utf-8")
