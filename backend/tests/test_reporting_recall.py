"""Rebuilding the three robustness pages from the persisted rows.

Every fixture here is written by the REAL repositories into a REAL
database, because the whole point of this path is that the rows are all
that survives: a campaign that finished before the emitters existed
cannot be re-run to produce them (walk-forward and sensitivity would
spend a fresh set of real backtests, and Monte Carlo resamples the deals
of a write-once out-of-sample look).

The two behaviours worth the most here are refusals:

- the rebuilt aggregates must match the ones the row stores beside the
  per-item metrics, and
- the panel's own verdict must match the `passed` the gate recorded.

Both raise rather than render. For a finished campaign that row is the
only surviving record of what the pipeline decided, so a page quietly
disagreeing with it has no second source to be checked against.
"""

from __future__ import annotations

import json
import re
import sqlite3

import pytest

from rtb.campaign.pipeline import generate_candidate
from rtb.campaign.states import CandidateState
from rtb.reporting.models import RunIdentity
from rtb.reporting.recall import (
    STAGES,
    MalformedRow,
    RecallError,
    recall_monte_carlo,
    recall_sensitivity,
    recall_view,
    recall_walk_forward,
)
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
)
from tests.recall_fixtures import (
    _LIMITS,
    _MONTE_CARLO_CONFIG,
    _MONTE_CARLO_RESULT,
    _SENSITIVITY_CONFIG,
    _USAGE,
    _at_state,
    _insert_monte_carlo,
    _insert_sensitivity,
    _insert_walk_forward,
    _seed_campaign,
    _seed_out_of_sample,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    _seed_campaign(connection)
    return connection


class TestWalkForwardComesBackWhole:
    def test_the_folds_and_their_windows_survive_the_round_trip(self, conn):
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        view = recall_walk_forward(conn, "cand-recall")
        assert [fold.index for fold in view.folds] == [1, 2, 3]
        assert view.folds[0].from_date == "2019-01-01"
        assert view.total_net_profit == pytest.approx(82.1)

    def test_the_thresholds_come_from_the_campaigns_pinned_config(self, conn):
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        view = recall_walk_forward(conn, "cand-recall")
        by_key = {item.key: item for item in view.criteria}
        assert by_key["wf_c_profitable_fraction"].threshold == pytest.approx(0.6)
        assert by_key["wf_c_profit_share"].threshold == pytest.approx(0.65)

    def test_the_concentration_share_is_the_engines_own_statistic(self, conn):
        """Rebuilt through `build_walk_forward_result`, never read out of
        the stored column -- reading it would put a second implementation
        of that denominator in a presentation path, and the two would
        drift."""
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        view = recall_walk_forward(conn, "cand-recall")
        assert view.concentration_fold.index == 3
        assert view.concentration_fold.share_of_total == pytest.approx(60.0 / 102.1)
        # And the losing fold contributed no share OF PROFIT at all.
        assert view.folds[1].share_of_total is None

    def test_the_identity_is_read_from_the_rows(self, conn):
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        view = recall_walk_forward(conn, "cand-recall")
        assert view.identity.campaign_id == "camp-recall"
        assert view.identity.candidate_id == "cand-recall"
        assert view.identity.stage == "walk-forward"

    def test_a_caller_may_supply_the_symbol_the_schema_does_not_carry(self, conn):
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        view = recall_walk_forward(
            conn, "cand-recall", identity=RunIdentity(symbol="EURUSD", period="D1")
        )
        assert view.identity.symbol == "EURUSD"
        assert view.identity.period == "D1"


class TestARowThatDisagreesIsRefused:
    def test_a_stored_aggregate_that_does_not_match_the_metrics(self, conn):
        """The row carries the per-fold metrics AND the derived share. If
        the two disagree the row was edited or written by something that
        computed the share differently, and a page drawn from it would
        state a number the pipeline never produced."""
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0], share=0.99)
        with pytest.raises(RecallError, match="profit share"):
            recall_walk_forward(conn, "cand-recall")

    def test_a_panel_that_disagrees_with_the_recorded_verdict(self, conn):
        """THE ONE THAT MATTERS. For a finished campaign this row is the
        only surviving record of what the gate decided, so a page that
        disagrees with it has no second source to be checked against."""
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0], passed=False)
        with pytest.raises(RecallError, match="disagree"):
            recall_walk_forward(conn, "cand-recall")

    def test_a_losing_run_agrees_when_the_row_says_it_failed(self, conn):
        """The other side of the same check: the panel must FAIL when the
        gate failed, which is what makes the assertion above meaningful
        rather than a one-directional rubber stamp."""
        _insert_walk_forward(conn, nets=[10.0, 10.0, 10.0, -40.0], passed=False)
        view = recall_walk_forward(conn, "cand-recall")
        by_key = {item.key: item for item in view.criteria}
        assert by_key["wf_c_total_net"].passed is False


class TestAMissingThresholdIsRefusedRatherThanDefaulted:
    def test_a_config_without_a_declared_line(self, conn):
        """An absent threshold makes its criterion an unscored context
        row, which changes how many criteria the panel judges and
        therefore what verdict it reaches. Defaulting would be a silent
        downgrade on the surface the operator uses to check the row.

        A SECOND CAMPAIGN rather than an edited one: the config table is
        write-once and refuses UPDATE outright, which is the guarantee
        that makes a pinned config worth reading back at all.
        """
        campaign = CampaignRepository(conn).create(
            campaign_id="camp-partial",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z",
            oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=json.dumps({"max_fold_profit_share": 0.65}),
            sensitivity_json=json.dumps(_SENSITIVITY_CONFIG, sort_keys=True),
            monte_carlo_json=json.dumps(_MONTE_CARLO_CONFIG, sort_keys=True),
            optimization_json="{}",
            recorded_at_utc="2026-08-04T00:00:00Z",
        )
        generate_candidate(
            conn,
            campaign=campaign,
            usage=_USAGE,
            candidate_id="cand-partial",
            params_json='{"period": 14}',
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        conn.commit()
        _insert_walk_forward(
            conn, nets=[42.1, -20.0, 60.0],
            campaign_id="camp-partial", candidate_id="cand-partial",
        )
        with pytest.raises(RecallError, match="min_profitable_fold_fraction"):
            recall_walk_forward(conn, "cand-partial")


class TestPinnedDistributionCriterionIsRecalled:
    """A distribution-v1 pin is recalled with its own criterion, not the legacy rule."""

    def _seed(self, conn, *, neighbours, passed):
        from rtb.sensitivity.config import ParameterPerturbation
        from rtb.sensitivity.profile_config import DistributionCriterion, DistributionOatConfig
        from rtb.serialization import canonical_config_json
        from tests.recall_fixtures import _seed_campaign, _seed_out_of_sample

        pinned = json.loads(canonical_config_json(DistributionOatConfig(
            perturbations=(ParameterPerturbation(name="period", step=1.0, n_steps=2),),
            criterion=DistributionCriterion("distribution-v1"),
        )))
        _seed_campaign(conn, campaign_id="camp-dist", candidate_id="cand-dist",
                       sensitivity=pinned)
        _seed_out_of_sample(conn, "camp-dist", "cand-dist")
        _insert_sensitivity(conn, baseline=100.0, neighbours=neighbours, passed=passed,
                            campaign_id="camp-dist", candidate_id="cand-dist")

    def test_a_distribution_pass_that_the_legacy_rule_fails_is_recalled(self, conn):
        # Legacy robust fraction 0.6, yet distribution-v1 passes (all profitable,
        # median 60 >= 50, P25 20 > 0): the recalled panel must agree with the gate.
        self._seed(conn, neighbours=[20.0, 20.0, 60.0, 60.0, 60.0], passed=True)
        view = recall_sensitivity(conn, "cand-dist")
        keys = {item.key for item in view.criteria}
        assert {"sn_c_profitable_fraction", "sn_c_median_retention", "sn_c_p25_profit"} <= keys

    def test_a_distribution_fail_is_recalled_as_a_fail(self, conn):
        # Median 40 < 50: distribution-v1 fails although every neighbour is profitable.
        self._seed(conn, neighbours=[40.0, 40.0, 40.0], passed=False)
        view = recall_sensitivity(conn, "cand-dist")
        by_key = {item.key: item for item in view.criteria}
        assert by_key["sn_c_median_retention"].passed is False


class TestSensitivityComesBackWhole:
    def test_the_perturbed_value_survives_on_the_grid_point(self, conn):
        """`GridPoint.params` is the only carrier of the value, and it is
        a different JSON column from the metrics every other cell in the
        row comes from."""
        _insert_sensitivity(conn, baseline=155.3, neighbours=[140.0, 150.0])
        view = recall_sensitivity(conn, "cand-recall")
        assert len(view.curves) == 1
        assert [point.value for point in view.curves[0].points] == ["12", "15"]

    def test_the_baseline_is_counted_but_belongs_to_no_curve(self, conn):
        _insert_sensitivity(conn, baseline=155.3, neighbours=[140.0, 150.0])
        view = recall_sensitivity(conn, "cand-recall")
        assert view.curve_point_count == 2
        assert view.measured_count == 3

    def test_a_losing_baseline_fails_the_fixed_term(self, conn):
        _insert_sensitivity(conn, baseline=-50.0, neighbours=[30.0, 30.0], passed=False)
        view = recall_sensitivity(conn, "cand-recall")
        by_key = {item.key: item for item in view.criteria}
        assert by_key["sn_c_baseline_profit"].passed is False


class TestMonteCarloComesBackWhole:
    def test_the_bands_and_the_real_drawdown_survive(self, conn):
        _insert_monte_carlo(conn, real_drawdown=150.0)
        view = recall_monte_carlo(conn, "cand-recall")
        assert [point[1] for point in view.drawdown.points] == [142.0, 196.0, 208.0, 241.0]
        assert view.drawdown.observed == pytest.approx(150.0)
        assert view.drawdown_verdict == "within"

    def test_methods_comes_back_a_tuple_not_a_list(self, conn):
        """JSON has no tuple, and the model is a frozen slots dataclass:
        a list here builds an object that compares unequal to the one the
        engine produced."""
        _insert_monte_carlo(conn, real_drawdown=150.0)
        view = recall_monte_carlo(conn, "cand-recall")
        assert view.methods == ("cost", "reorder")

    def test_a_drawdown_past_p90_agrees_with_a_failed_row(self, conn):
        _insert_monte_carlo(conn, real_drawdown=215.10, passed=False)
        view = recall_monte_carlo(conn, "cand-recall")
        assert view.drawdown_verdict == "beyond"
        assert view.drawdown.observed_percentile_label == "p90"

    def test_a_result_json_missing_a_field_names_it(self, conn):
        broken = dict(_MONTE_CARLO_RESULT)
        del broken["dd_p90"]
        _insert_monte_carlo(conn, real_drawdown=150.0, result=broken)
        with pytest.raises(RecallError, match="MonteCarloResult"):
            recall_monte_carlo(conn, "cand-recall")


class TestTheAbsencesAreNamed:
    def test_an_unknown_candidate(self, conn):
        with pytest.raises(RecallError, match="no candidate"):
            recall_walk_forward(conn, "cand-nope")

    def test_a_stage_the_candidate_never_reached(self, conn):
        with pytest.raises(RecallError, match="no walk_forward_results row"):
            recall_walk_forward(conn, "cand-recall")

    def test_an_unknown_stage_is_named_with_the_valid_ones(self, conn):
        with pytest.raises(RecallError, match=re.escape(", ".join(STAGES))):
            recall_view(conn, "cand-recall", "montecarlo")


class TestTheFixRoundsOwnBehavioursArePinned:
    """Four things the correction round added and did not cover.

    Each is a path a re-judgment found unreachable from any test, which
    in this repository is the shape a defect survives in: a guard whose
    absence nothing notices.
    """

    def test_a_config_without_a_ruin_threshold_is_refused(self, conn):
        """It does not change the panel's verdict -- which is what an
        earlier draft justified DEFAULTING it on -- but it is RENDERED:
        the page prints "tocar el {pct} del balance inicial", and an
        absent key fell through to 0.0, stating that ruin meant touching
        0 % of the initial balance."""
        _seed_campaign(
            conn, campaign_id="camp-noruin", candidate_id="cand-noruin",
            monte_carlo={},
        )
        _insert_monte_carlo(
            conn, real_drawdown=150.0, campaign_id="camp-noruin",
            candidate_id="cand-noruin",
        )
        with pytest.raises(RecallError, match="ruin_threshold_pct"):
            recall_monte_carlo(conn, "cand-noruin")

    def test_methods_that_is_json_null_is_refused(self, conn):
        """THE ONE THE GUARD'S OWN COMMENT NAMES. An earlier revision
        guarded with `is not None and not isinstance(...)`, which let
        null through to a `MonteCarloResult(methods=None)` rendering a
        page that says the simulation used no resampling methods."""
        broken = dict(_MONTE_CARLO_RESULT, methods=None)
        _insert_monte_carlo(conn, real_drawdown=150.0, result=broken)
        with pytest.raises(MalformedRow, match="methods"):
            recall_monte_carlo(conn, "cand-recall")

    def test_methods_that_is_a_string_is_refused_not_exploded(self, conn):
        """`tuple("cost")` is `('c','o','s','t')` -- four fabricated
        method names rendered on the page with no refusal at all."""
        broken = dict(_MONTE_CARLO_RESULT, methods="cost")
        _insert_monte_carlo(conn, real_drawdown=150.0, result=broken)
        with pytest.raises(MalformedRow, match="methods"):
            recall_monte_carlo(conn, "cand-recall")

    def test_an_ambiguous_lineage_renders_dashes_rather_than_a_guess(self, conn):
        """`strategies` is UNIQUE(strategy_id, version), and a new
        version may declare a different symbol or timeframe. `candidates`
        carries no version, so nothing can say which row a recalled run
        belongs to -- and a bare LIMIT 1 would label the page with
        whichever row SQLite returned first."""
        from rtb.storage.repositories import StrategyRepository

        for version, (symbol, timeframe) in enumerate(
            (("EURUSD", "M15"), ("GBPUSD", "H1")), start=1
        ):
            StrategyRepository(conn).register(
                strategy_id="strat-two",
                version=version,
                magic_number=990100 + version,
                symbol=symbol,
                timeframe=timeframe,
                created_at_utc="2020-01-01T00:00:00Z",
            )
        _seed_campaign(
            conn, campaign_id="camp-two", candidate_id="cand-two",
            lineage_strategy_id="strat-two",
        )
        _insert_walk_forward(
            conn, nets=[42.1, -20.0, 60.0],
            campaign_id="camp-two", candidate_id="cand-two",
        )
        view = recall_walk_forward(conn, "cand-two")
        assert view.identity.symbol is None
        assert view.identity.period is None

    def test_one_version_is_unambiguous_and_is_used(self, conn):
        """The other side, so the refusal above is a real discrimination
        rather than a blanket refusal to read the column at all."""
        from rtb.storage.repositories import StrategyRepository

        StrategyRepository(conn).register(
            strategy_id="strat-one", version=1, magic_number=990200,
            symbol="EURUSD", timeframe="D1",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        _seed_campaign(
            conn, campaign_id="camp-one", candidate_id="cand-one",
            lineage_strategy_id="strat-one",
        )
        _insert_walk_forward(
            conn, nets=[42.1, -20.0, 60.0],
            campaign_id="camp-one", candidate_id="cand-one",
        )
        view = recall_walk_forward(conn, "cand-one")
        assert view.identity.symbol == "EURUSD"
        assert view.identity.period == "D1"


class TestTheProfitMarkerComesFromTheOosBacktest:
    """`real_net_profit` was never supplied, so the recalled page showed
    LESS than the page it claims to reproduce.

    Every fixture wrote `backtest_id=None`, which made the join
    unreachable from any test -- the shape a defect survives in.
    """

    def _with_backtest(self, conn, net: float) -> int:
        from rtb.storage.repositories import BacktestRepository

        return BacktestRepository(conn).create(
            run_hash="hash-recall",
            strategy_id="strat-recall",
            strategy_version=1,
            magic_number=990300,
            symbol="EURUSD",
            timeframe="D1",
            ingested_at_utc="2026-08-04T00:00:00Z",
            total_net_profit=net,
            gross_profit=net + 100.0,
            gross_loss=-100.0,
            profit_factor=1.4,
            expected_payoff=net / 40.0,
            total_trades=40,
            max_drawdown=215.10,
            max_drawdown_percent=2.15,
        ).id

    def test_the_profit_band_carries_the_real_runs_net(self, conn):
        from rtb.storage.repositories import StrategyRepository

        StrategyRepository(conn).register(
            strategy_id="strat-recall", version=1, magic_number=990300,
            symbol="EURUSD", timeframe="D1",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        backtest_id = self._with_backtest(conn, 151.0)
        # 150.0 clears dd_p90 = 208, so `passed=True` is the truth --
        # `_check_verdict` refuses a fixture that claims otherwise, which
        # it did on the first draft of this test.
        _insert_monte_carlo(conn, real_drawdown=150.0, backtest_id=backtest_id)
        view = recall_monte_carlo(conn, "cand-recall")
        assert view.profit.observed == pytest.approx(151.0)

    def test_a_row_with_no_backtest_id_renders_without_the_marker(self, conn):
        """Absent, never a fabricated zero -- which is what the band's
        `observed=None` already means to the view."""
        _insert_monte_carlo(conn, real_drawdown=150.0)
        view = recall_monte_carlo(conn, "cand-recall")
        assert view.profit.observed is None


class TestAPositionallyInconsistentRowIsRefusedThroughRecall:
    """The engine's grid checks, reached through the path they were
    added for.

    `build_sensitivity_result`'s positional and uniqueness checks live in
    `rtb.sensitivity.models` and are pinned there. What is pinned HERE is
    the boundary: that a persisted row tripping them surfaces as this
    module's own `MalformedRow` -- which the CLI reports as a per-stage
    REFUSED with exit 4 -- rather than as a `GridSpecError` escaping
    every handler and aborting the whole run.

    The live path cannot write such a row. This module rebuilds the two
    lists from two SEPARATE JSON columns, which is how they could come
    apart, and is why the checks were added.
    """

    def _row_with(self, conn, grid_points):
        from rtb.storage.campaigns import SensitivityResultRepository

        _insert_sensitivity(conn, baseline=100.0, neighbours=[80.0, 90.0])
        # Write a SECOND campaign's row rather than editing this one:
        # `sensitivity_results` is write-once and refuses UPDATE.
        _seed_campaign(conn, campaign_id="camp-bad", candidate_id="cand-bad")
        _seed_out_of_sample(conn, "camp-bad", "cand-bad")
        _insert_walk_forward(
            conn, nets=[40.0, 50.0, 60.0],
            campaign_id="camp-bad", candidate_id="cand-bad",
        )
        _at_state(conn, CandidateState.WALK_FORWARD_PASSED, "cand-bad")
        metrics = [
            {"index": 0, "param_name": None, "offset": 0, "net_profit": 100.0,
             "profit_factor": 1.3, "expected_payoff": 2.5, "total_trades": 40,
             "max_drawdown": 180.0, "max_drawdown_percent": 1.8},
            {"index": 1, "param_name": "period", "offset": -1, "net_profit": 80.0,
             "profit_factor": 1.1, "expected_payoff": 2.0, "total_trades": 40,
             "max_drawdown": 200.0, "max_drawdown_percent": 2.0},
            {"index": 2, "param_name": "period", "offset": 1, "net_profit": 90.0,
             "profit_factor": 1.2, "expected_payoff": 2.2, "total_trades": 40,
             "max_drawdown": 190.0, "max_drawdown_percent": 1.9},
        ]
        SensitivityResultRepository(conn).insert(
            candidate_id=CandidateRepository(conn).get("cand-bad").id,
            base_params_json=json.dumps({"period": 14}),
            grid_points_json=json.dumps(grid_points),
            grid_metrics_json=json.dumps(metrics),
            robust_point_fraction=1.0,
            baseline_net_profit=100.0,
            evaluation_from_utc="2020-01-01T00:00:00Z",
            evaluation_to_utc="2021-01-01T00:00:00Z",
            passed=True,
            recorded_at_utc="2026-08-04T00:00:00Z",
        )
        conn.commit()

    def test_a_mis_joined_grid_becomes_a_named_refusal(self, conn):
        self._row_with(conn, [
            {"index": 0, "param_name": None, "offset": 0, "params": {"period": 14}},
            {"index": 2, "param_name": "period", "offset": 1, "params": {"period": 15}},
            {"index": 1, "param_name": "period", "offset": -1, "params": {"period": 13}},
        ])
        with pytest.raises(MalformedRow, match="could not be read back"):
            recall_sensitivity(conn, "cand-bad")

    def test_a_repeated_index_becomes_a_named_refusal(self, conn):
        """The shape that renders a wrong parameter value, and the one
        the positional comparison alone cannot see."""
        self._row_with(conn, [
            {"index": 0, "param_name": None, "offset": 0, "params": {"period": 14}},
            {"index": 1, "param_name": "period", "offset": -1, "params": {"period": 8}},
            {"index": 1, "param_name": "period", "offset": 1, "params": {"period": 12}},
        ])
        with pytest.raises(MalformedRow, match="could not be read back"):
            recall_sensitivity(conn, "cand-bad")


class TestADeclaredRiskPolicyComesBackFromThePin:
    """Recall rebuilds the frozen Monte Carlo config, policy included (T2a)."""

    def _gate_db(self, conn: sqlite3.Connection, candidate_id: str, **changes):
        from tests import test_montecarlo_gate as gate

        return gate.TestDeclaredRiskPolicyGate()._evaluate(
            conn, gate._policy_config(**changes), candidate_id=candidate_id
        )

    def test_a_gate_persisted_policy_pass_is_recalled_with_the_policy_rows(self, conn):
        updated, _, _ = self._gate_db(conn, "cand-pass")
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
        view = recall_monte_carlo(conn, "cand-pass")
        rows = {row.key: row for row in view.criteria}
        assert view.policy_declared is True
        assert rows["mc_c_policy_drawdown"].threshold == pytest.approx(2000.0)
        assert rows["mc_c_policy_profit_p10"].threshold == pytest.approx(-1500.0)
        assert rows["mc_c_real_vs_p90"].passed is None

    def test_a_gate_persisted_policy_rejection_keeps_its_failing_rows(self, conn):
        updated, _, _ = self._gate_db(
            conn, "cand-reject", max_drawdown_pct=0.5, min_profit_p10_pct=50.0
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        rows = {row.key: row for row in recall_monte_carlo(conn, "cand-reject").criteria}
        assert rows["mc_c_policy_drawdown"].passed is False
        assert rows["mc_c_policy_profit_p10"].passed is False

    @pytest.mark.parametrize(
        "policy",
        [None, {"version": 2}, "strict"],
        ids=["explicit-null", "unknown-version", "not-an-object"],
    )
    def test_a_corrupt_pinned_policy_is_refused_not_read_as_legacy(self, conn, policy):
        _seed_campaign(conn, campaign_id="camp-corrupt", candidate_id="cand-corrupt",
                       monte_carlo={**_MONTE_CARLO_CONFIG, "risk_policy": policy})
        _insert_monte_carlo(conn, real_drawdown=150.0, campaign_id="camp-corrupt",
                            candidate_id="cand-corrupt")
        with pytest.raises(RecallError, match="could not be read back|risk_policy"):
            recall_monte_carlo(conn, "cand-corrupt")


class TestAnExplicitNullDistributionIsCorruption:
    """T4.2: a stored `distribution: null` is a present-but-invalid
    declaration, never the omitted key an older result carries. Reading it
    as "not recorded" would render a page that states nothing was kept when
    the row says something else; it is refused like every other malformed
    Monte Carlo field, and an omitted key keeps reading as not recorded."""

    @staticmethod
    def _database(tmp_path, distribution_present: bool):
        path = tmp_path / "recall.db"
        connection = db.connect(path)
        _seed_campaign(connection)
        result = dict(_MONTE_CARLO_RESULT)
        if distribution_present:
            result["distribution"] = None
        _insert_monte_carlo(connection, real_drawdown=150.0, result=result)
        connection.commit()
        return path, connection

    @staticmethod
    def _logical(connection) -> str:
        import hashlib

        return hashlib.sha256("\n".join(connection.iterdump()).encode()).hexdigest()

    def test_the_library_refuses_a_null_distribution(self, tmp_path):
        _path, connection = self._database(tmp_path, distribution_present=True)
        before = self._logical(connection)
        with pytest.raises(MalformedRow, match="distribution"):
            recall_monte_carlo(connection, "cand-recall")
        assert self._logical(connection) == before

    def test_the_cli_exits_refused_and_writes_no_monte_carlo_page(self, tmp_path):
        import subprocess
        import sys

        path, connection = self._database(tmp_path, distribution_present=True)
        before = self._logical(connection)
        reports = tmp_path / "reports"
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "rtb.reporting", "robustness", "--db", str(path),
             "--candidate-id", "cand-recall", "--stage", "monte-carlo",
             "--reports-root", str(reports)],
            capture_output=True, text=True, check=False,
        )
        assert completed.returncode == 4, completed.stdout + completed.stderr
        assert "distribution" in completed.stdout + completed.stderr
        assert not list(reports.rglob("monte-carlo-*.html"))
        assert self._logical(connection) == before

    def test_an_omitted_distribution_still_reads_as_not_recorded(self, tmp_path):
        _path, connection = self._database(tmp_path, distribution_present=False)
        view = recall_monte_carlo(connection, "cand-recall")
        assert view.distribution is None
