"""T4.2: the simulated metric distribution retained beside the Monte Carlo result.

Every expected number below is hand-derived from a tiny fully known matrix
(arithmetic plus `numpy.percentile(..., method="linear")` on the listed arrays),
never captured from the engine. Imports of the new contract happen inside the
tests so the module collects on a tree without it (behavioral RED, not a
collection error).
"""

from __future__ import annotations

import copy
import dataclasses
import json
from types import SimpleNamespace

import numpy as np
import pytest

from rtb.robustness import engine as engine_module
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo, run_monte_carlo_with_visualization
from rtb.robustness.input import PnLSeries
from rtb.robustness.models import MonteCarloResult

LEVELS = [50, 60, 70, 80, 90, 92, 95, 97, 98, 99]
METRIC_ORDER = [
    "net_profit", "net_profit_pct", "max_drawdown", "max_drawdown_pct", "profit_factor",
    "win_rate_pct", "return_to_drawdown", "max_losing_streak", "expectancy", "stagnation",
]

# row 0: plain mix; row 1: drops inside a losing run; row 2: five genuine
# breakevens (kept); row 3: every trade dropped. Starting capital 100.
_MATRIX = np.array([
    [10.0, -5.0, -5.0, 20.0, -5.0],
    [-3.0, 0.0, -3.0, 0.0, -3.0],
    [0.0, 0.0, 0.0, 0.0, 0.0],
    [0.0, 0.0, 0.0, 0.0, 0.0],
])
_KEEP = np.array([
    [True, True, True, True, True],
    [True, False, True, False, True],
    [True, True, True, True, True],
    [False, False, False, False, False],
])
_ORIGINAL = (10.0, -5.0, -5.0, 20.0, -5.0)


def _reduced(matrix=_MATRIX, keep=_KEEP, original=_ORIGINAL, start=100.0):
    config = MonteCarloConfig(n_simulations=matrix.shape[0], seed=1, min_trades=1)
    return engine_module._reduce_to_result(
        matrix, keep, start, config, original_net_pnl=original)


def _metric(result, name):
    distribution = result.distribution
    assert distribution is not None
    return next(item for item in distribution["metrics"] if item["name"] == name)


class TestDefinitionsOnAKnownMatrix:
    def test_the_distribution_is_versioned_with_the_requested_levels(self) -> None:
        distribution = _reduced().distribution
        assert distribution["version"] == 1
        assert distribution["levels"] == LEVELS
        assert distribution["capital"] == {"amount": 100.0, "basis": "initial_capital"}
        assert [item["name"] for item in distribution["metrics"]] == METRIC_ORDER

    def test_net_profit_uses_the_lower_tail_and_the_initial_capital_percent(self) -> None:
        net = _metric(_reduced(), "net_profit")
        assert (net["unit"], net["tail"]) == ("account_currency", "lower")
        # values [15, -9, 0, 0]; level 50 -> P50 = 0; level 90 -> P10 = -6.3
        assert net["quantiles"][0] == pytest.approx(0.0)
        assert net["quantiles"][LEVELS.index(90)] == pytest.approx(-6.3)
        assert net["worst_observed"] == -9.0
        assert net["original"] == 15.0
        pct = _metric(_reduced(), "net_profit_pct")
        assert pct["unit"] == "percent_of_initial_capital"
        assert pct["worst_observed"] == pytest.approx(-9.0)  # 100 x (-9 / 100)

    def test_drawdown_uses_the_upper_tail_and_initial_capital_not_peak(self) -> None:
        dd = _metric(_reduced(), "max_drawdown")
        assert dd["tail"] == "upper"
        # values [10, 9, 0, 0]; level 90 -> P90 = 9.7; worst = 10
        assert dd["quantiles"][LEVELS.index(90)] == pytest.approx(9.7)
        assert dd["worst_observed"] == 10.0
        # Row 0's drop is 10 from a peak of 110: 10 % of initial capital, not
        # the 9.09 % a peak-relative basis would report.
        assert _metric(_reduced(), "max_drawdown_pct")["worst_observed"] == pytest.approx(10.0)

    def test_win_rate_counts_kept_breakevens_but_never_dropped_trades(self) -> None:
        win = _metric(_reduced(), "win_rate_pct")
        # defined rows: 40 % (2/5), 0 % (0/3 kept), 0 % (0/5 kept breakevens)
        assert (win["defined"], win["unavailable"]) == (3, 1)
        assert win["unavailable_reasons"] == {"no_kept_trades": 1}
        assert win["worst_observed"] == 0.0
        assert win["original"] == pytest.approx(40.0)

    def test_profit_factor_is_undefined_without_losses_and_zero_without_wins(self) -> None:
        pf = _metric(_reduced(), "profit_factor")
        # row 0: 30/15 = 2.0; row 1: 0/9 = 0.0; row 2: no losses; row 3: nothing kept
        assert (pf["defined"], pf["unavailable"], pf["evaluated"]) == (2, 2, 4)
        assert pf["unavailable_reasons"] == {"no_losing_trades": 1, "no_kept_trades": 1}
        assert pf["quantiles"][0] == pytest.approx(1.0)
        assert pf["worst_observed"] == 0.0

    def test_return_to_drawdown_is_a_per_simulation_ratio(self) -> None:
        ratio = _metric(_reduced(), "return_to_drawdown")
        # per simulation: 15/10 = 1.5 and -9/9 = -1.0; zero drawdowns undefined.
        assert ratio["unavailable_reasons"] == {"zero_drawdown": 2}
        assert ratio["quantiles"][0] == pytest.approx(0.25)
        # The ratio of the medians (0 / 4.5 = 0.0) would be a different claim.
        assert ratio["quantiles"][0] != 0.0

    def test_streak_and_expectancy_use_kept_trades_only(self) -> None:
        streak = _metric(_reduced(), "max_losing_streak")
        assert (streak["unit"], streak["tail"]) == ("kept_trades", "upper")
        assert streak["worst_observed"] == 3.0  # drops do not break row 1's run
        assert streak["unavailable_reasons"] == {"no_kept_trades": 1}
        expectancy = _metric(_reduced(), "expectancy")
        assert expectancy["worst_observed"] == pytest.approx(-3.0)
        assert expectancy["unavailable_reasons"] == {"no_kept_trades": 1}

    def test_stagnation_counts_trade_slots_including_flat_repeats(self) -> None:
        stagnation = _metric(_reduced(), "stagnation")
        assert (stagnation["unit"], stagnation["tail"]) == ("trade_slots", "upper")
        # row 0: two slots after 110, one after 120 -> 2; rows 1-3: never a new high -> 5
        assert stagnation["worst_observed"] == 5.0
        assert stagnation["original"] == 2.0
        assert stagnation["defined"] == 4

    def test_all_wins_and_all_losses_are_not_miscounted(self) -> None:
        wins = _reduced(np.array([[1.0, 2.0]]), np.array([[True, True]]), (1.0, 2.0))
        assert _metric(wins, "win_rate_pct")["worst_observed"] == 100.0
        assert _metric(wins, "profit_factor")["unavailable_reasons"] == {"no_losing_trades": 1}
        losses = _reduced(np.array([[-1.0, -2.0]]), np.array([[True, True]]), (-1.0, -2.0))
        assert _metric(losses, "profit_factor")["worst_observed"] == 0.0
        assert _metric(losses, "return_to_drawdown")["worst_observed"] == pytest.approx(-1.0)

    def test_an_undefined_original_value_carries_its_reason(self) -> None:
        result = _reduced(original=(0.0, 0.0, 0.0, 0.0, 0.0))
        pf = _metric(result, "profit_factor")
        assert pf["original"] is None
        assert pf["original_unavailable_reason"] == "no_losing_trades"

    def test_every_value_is_finite_or_null_and_json_strict(self) -> None:
        text = json.dumps(_reduced().distribution, allow_nan=False)
        assert "NaN" not in text and "Infinity" not in text


class TestEngineIntegration:
    _SERIES = PnLSeries(net_pnl=tuple([-40.0, 25.0, 30.0, -10.0, 55.0] * 8),
                        starting_balance=1000.0)

    def _config(self, **changes):
        return MonteCarloConfig(n_simulations=200, seed=7, min_trades=3, **changes)

    def test_existing_scalars_and_draws_are_unchanged(self) -> None:
        result = run_monte_carlo(self._SERIES, self._config())
        stripped = dataclasses.replace(result, distribution=None)
        matrix, keep = engine_module._simulate_matrix(self._SERIES, self._config())
        legacy = engine_module._reduce_to_result(matrix, keep, 1000.0, self._config())
        assert dataclasses.replace(legacy, distribution=None) == stripped

    def test_the_original_row_is_the_unshuffled_unstressed_sequence(self) -> None:
        result = run_monte_carlo(self._SERIES, self._config())
        assert _metric(result, "net_profit")["original"] == pytest.approx(sum(self._SERIES.net_pnl))

    def test_visualization_and_plain_runs_agree(self) -> None:
        plain = run_monte_carlo(self._SERIES, self._config())
        with_viz, _ = run_monte_carlo_with_visualization(self._SERIES, self._config())
        assert plain == with_viz

    def test_the_result_json_round_trips(self) -> None:
        result = run_monte_carlo(self._SERIES, self._config())
        payload = json.loads(result.to_json())
        payload["methods"] = tuple(payload["methods"])
        assert MonteCarloResult(**payload) == result

    def test_a_legacy_result_keeps_its_exact_serialization(self) -> None:
        result = dataclasses.replace(run_monte_carlo(self._SERIES, self._config()),
                                     distribution=None)
        assert "distribution" not in json.loads(result.to_json())


class TestDeclaredExtensionValidation:
    def _payload(self):
        return copy.deepcopy(_reduced().distribution)

    @pytest.mark.parametrize("mutate", [
        lambda d: d.update(version=2),
        lambda d: d.update(levels=d["levels"][:-1]),
        lambda d: d["metrics"].pop(),
        lambda d: d["metrics"][0].update(unit="percent"),
        lambda d: d["metrics"][0].update(tail="upper"),
        lambda d: d["metrics"][0]["quantiles"].__setitem__(0, float("nan")),
        lambda d: d["metrics"][0]["quantiles"].__setitem__(0, None),
        lambda d: d["metrics"][4].update(unavailable=1),
        lambda d: d["metrics"][4]["unavailable_reasons"].update(invented=1),
        lambda d: d["metrics"][2]["quantiles"].reverse(),
        lambda d: d["metrics"][0].update(extra=1),
        lambda d: d["metrics"][0].update(worst_observed=True),
    ], ids=["version", "levels", "metric-count", "unit", "tail", "nan", "null-quantile",
            "count-sum", "reason", "monotonic", "extra-key", "bool"])
    def test_a_malformed_distribution_is_refused(self, mutate) -> None:
        from rtb.reports_root import validate_monte_carlo_distribution

        payload = self._payload()
        mutate(payload)
        with pytest.raises(ValueError):
            validate_monte_carlo_distribution(payload)

    def test_a_malformed_distribution_cannot_be_constructed_into_a_result(self) -> None:
        payload = json.loads(_reduced().to_json())
        payload["methods"] = tuple(payload["methods"])
        payload["distribution"]["version"] = 9
        with pytest.raises(ValueError):
            MonteCarloResult(**payload)


# --------------------------------------------------------------------------
# gate, persistence, reload and recall
# --------------------------------------------------------------------------


@pytest.fixture
def conn():
    from rtb.storage import db

    return db.connect(":memory:")


def _gate_setup(conn):
    from tests import test_montecarlo_gate as g

    config = g._config()
    campaign = g._make_campaign(conn, campaign_id="camp_dist")
    result, visualization = run_monte_carlo_with_visualization(g._series(), config)
    candidate, backtest_id = g._make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id="cand_dist", real_max_drawdown=result.dd_p90 - 1.0)
    return g, config, campaign, candidate, backtest_id, result, visualization


def test_the_gate_persists_the_distribution_once_and_reload_and_recall_read_it(conn) -> None:
    from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
    from rtb.orchestrator.driver import _load_persisted_monte_carlo_result
    from rtb.reporting.recall import recall_monte_carlo
    from rtb.storage.campaigns import MonteCarloResultRepository

    g, config, campaign, candidate, backtest_id, result, visualization = _gate_setup(conn)
    assert result.distribution is not None
    updated = evaluate_monte_carlo_gate(
        conn, campaign=campaign, candidate=candidate, result=result,
        visualization=visualization, real_max_drawdown=result.dd_p90 - 1.0,
        series=g._series(), config=config, usage=g._SAFE_USAGE,
        now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id)
    stored = MonteCarloResultRepository(conn).get(updated.id)
    assert json.loads(stored.result_json)["distribution"] == result.distribution
    reloaded = _load_persisted_monte_carlo_result(
        conn, campaign=campaign, candidate=updated, configs=SimpleNamespace(monte_carlo=config))
    assert reloaded[0] == result
    assert recall_monte_carlo(conn, "cand_dist").distribution == result.distribution


def test_a_tampered_distribution_is_refused_before_any_write(conn) -> None:
    from rtb.campaign.errors import AggregateMismatchError
    from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
    from rtb.storage.campaigns import CandidateRepository, MonteCarloResultRepository

    g, config, campaign, candidate, backtest_id, result, visualization = _gate_setup(conn)
    forged = copy.deepcopy(result.distribution)
    forged["metrics"][0]["worst_observed"] = forged["metrics"][0]["quantiles"][-1]
    forged["metrics"][0]["original"] = (forged["metrics"][0]["original"] or 0.0) + 1.0
    tampered = dataclasses.replace(result, distribution=forged)
    with pytest.raises(AggregateMismatchError):
        evaluate_monte_carlo_gate(
            conn, campaign=campaign, candidate=candidate, result=tampered,
            visualization=visualization, real_max_drawdown=result.dd_p90 - 1.0,
            series=g._series(), config=config, usage=g._SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id)
    assert MonteCarloResultRepository(conn).get(candidate.id) is None
    assert CandidateRepository(conn).get("cand_dist").state == candidate.state


def test_a_legacy_stored_row_reads_back_without_a_distribution(conn) -> None:
    from rtb.reporting.recall import recall_monte_carlo
    from tests import recall_fixtures as fixtures

    fixtures._seed_campaign(conn)
    fixtures._insert_monte_carlo(conn, real_drawdown=150.0)
    view = recall_monte_carlo(conn, "cand-recall")
    assert view.distribution is None


def test_a_malformed_stored_distribution_is_refused_on_recall(conn) -> None:
    from rtb.reporting.recall import MalformedRow, recall_monte_carlo
    from tests import recall_fixtures as fixtures

    fixtures._seed_campaign(conn)
    broken = {**fixtures._MONTE_CARLO_RESULT, "distribution": {"version": 1}}
    fixtures._insert_monte_carlo(conn, real_drawdown=150.0, result=broken)
    with pytest.raises(MalformedRow):
        recall_monte_carlo(conn, "cand-recall")
