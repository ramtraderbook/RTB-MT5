"""Declared Monte Carlo risk policy (T2a, odd/tasks/monte-carlo-robustness.md S3/S6).

The policy is versioned and explicit: every operational value is supplied by
the operator, no example default exists, and an absent policy leaves every
legacy serialization byte-identical.
"""

from __future__ import annotations

import dataclasses
import json
import math

import pytest

from rtb.campaign.montecarlo_gate import (
    default_monte_carlo_criterion,
    evaluate_monte_carlo_policy,
    monte_carlo_criterion_from_config,
)
from rtb.campaign_schema import campaign_creation_schema
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.pipeline_config import load_profile
from rtb.robustness.config import MonteCarloConfig, MonteCarloRiskPolicy
from rtb.robustness.engine import run_monte_carlo, run_monte_carlo_with_visualization
from rtb.robustness.errors import DegradedInputError, RobustnessError, UnevidencedCapitalError
from rtb.robustness.input import PnLSeries, extract_pnl_series
from rtb.robustness.models import MonteCarloResult
from rtb.serialization import canonical_monte_carlo_json
from rtb.storage.repositories import Deal

# Test-only operational values. They are deliberately not the user's examples
# and are never used as defaults anywhere in the program.
_POLICY = {
    "version": 1,
    "max_drawdown_pct": 12.5,
    "drawdown_percentile": 90,
    "min_profit_p10_pct": -2.0,
    "ruin_enabled": True,
    "ruin_critical_loss_pct": 40.0,
    "ruin_max_frequency_pct": 5.0,
}

# The exact bytes an absent-policy default config canonicalized to before
# the policy field existed. Pinned literally so the comparison never depends
# on the code under test.
_LEGACY_CANONICAL = (
    '{"dropout_rate":0.1,"methods":["cost","reorder","bootstrap","dropout"],'
    '"min_trades":30,"n_simulations":1000,"per_trade_cost":0.0,'
    '"risk_of_ruin_ceiling":null,"ruin_threshold_pct":50.0,"seed":null,'
    '"slippage_max":0.0,"starting_balance":10000.0}'
)


def _policy(**changes: object) -> dict[str, object]:
    return {**_POLICY, **changes}


def _config(**changes: object) -> MonteCarloConfig:
    params: dict[str, object] = {
        "n_simulations": 200,
        "seed": 7,
        "ruin_threshold_pct": 60.0,
        "risk_policy": _policy(),
    }
    params.update(changes)
    return MonteCarloConfig(**params)


def _result(**changes: object) -> MonteCarloResult:
    values: dict[str, object] = {
        "n_simulations": 100, "seed": 1, "methods": ("reorder",), "starting_balance": 10000.0,
        "dd_p50": 500.0, "dd_p80": 900.0, "dd_p90": 1000.0, "dd_p95": 1400.0,
        "profit_p10": -100.0, "profit_p50": 300.0, "profit_p90": 900.0,
        "losing_streak_p50": 3.0, "losing_streak_p90": 6.0, "losing_streak_max": 9,
        "risk_of_ruin": 0.02, "expectancy_ci_low": -1.0, "expectancy_ci_mid": 1.0,
        "expectancy_ci_high": 3.0, "prob_end_negative": 0.2,
    }
    values.update(changes)
    return MonteCarloResult(**values)


def _deal(seq: int, type_: str, direction: str | None, profit: float = 0.0,
          balance: float | None = None) -> Deal:
    return Deal(
        id=seq + 1, backtest_id=1, seq=seq, time_value="2020-05-01T00:00:00",
        deal_ticket=1000 + seq, symbol="EURUSD", type=type_, direction=direction,
        volume=1.0, price=1.1, order_ticket=2000 + seq, commission=0.0, swap=0.0,
        profit=profit, balance=balance, comment="",
    )


def _deals(*, deposit: float | None) -> list[Deal]:
    deals: list[Deal] = []
    seq = 0
    if deposit is not None:
        deals.append(_deal(seq, "balance", None, profit=deposit, balance=deposit))
        seq += 1
    for profit in [-100.0] * 15 + [90.0] * 15:
        deals.append(_deal(seq, "buy", "in"))
        deals.append(_deal(seq + 1, "sell", "out", profit=profit))
        seq += 2
    return deals


class TestPolicyDeclaration:
    def test_a_mapping_is_parsed_into_the_versioned_policy(self) -> None:
        policy = _config().risk_policy
        assert isinstance(policy, MonteCarloRiskPolicy)
        assert dataclasses.asdict(policy) == _POLICY

    @pytest.mark.parametrize("key", sorted(_POLICY))
    def test_every_value_is_required_with_no_default(self, key: str) -> None:
        incomplete = {name: value for name, value in _POLICY.items() if name != key}
        with pytest.raises(RobustnessError, match=key):
            _config(risk_policy=incomplete)

    @pytest.mark.parametrize(
        "changes",
        [
            {"version": 2}, {"version": True}, {"extra": 1},
            {"max_drawdown_pct": 0.0}, {"max_drawdown_pct": 100.5},
            {"max_drawdown_pct": math.inf}, {"max_drawdown_pct": True},
            {"max_drawdown_pct": "12.5"},
            {"drawdown_percentile": 85}, {"drawdown_percentile": 90.0},
            {"drawdown_percentile": True},
            {"min_profit_p10_pct": -100.0}, {"min_profit_p10_pct": math.nan},
            {"ruin_enabled": 1},
            {"ruin_critical_loss_pct": None}, {"ruin_max_frequency_pct": 100.5},
            {"ruin_critical_loss_pct": 100.0},
            {"ruin_enabled": False},
        ],
        ids=repr,
    )
    def test_malformed_or_unknown_policy_is_refused(self, changes: dict[str, object]) -> None:
        with pytest.raises(RobustnessError):
            _config(risk_policy=_policy(**changes))

    def test_disabled_ruin_requires_both_values_absent(self) -> None:
        policy = _policy(ruin_enabled=False, ruin_critical_loss_pct=None,
                         ruin_max_frequency_pct=None)
        assert _config(risk_policy=policy).risk_policy.ruin_enabled is False

    def test_a_policy_refuses_the_unenforced_legacy_ruin_ceiling(self) -> None:
        with pytest.raises(RobustnessError, match="risk_of_ruin_ceiling"):
            _config(risk_of_ruin_ceiling=0.05)

    def test_critical_loss_must_match_the_remaining_balance_floor(self) -> None:
        # A 40% critical loss is a 60% remaining-balance floor; 50 conflicts.
        with pytest.raises(RobustnessError, match="ruin_threshold_pct"):
            _config(ruin_threshold_pct=50.0)
        assert _config(ruin_threshold_pct=60.0).ruin_threshold_pct == 60.0

    def test_a_non_mapping_policy_is_refused(self) -> None:
        with pytest.raises(RobustnessError):
            _config(risk_policy="strict")


class TestLegacySerializationIsByteIdentical:
    def test_absent_policy_canonical_bytes_are_unchanged(self) -> None:
        assert canonical_monte_carlo_json(MonteCarloConfig()) == _LEGACY_CANONICAL

    def test_absent_policy_provenance_bytes_are_unchanged(self) -> None:
        series = PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10000.0)
        config = MonteCarloConfig(n_simulations=25, seed=3, min_trades=30)
        _, artifact = run_monte_carlo_with_visualization(series, config)
        expected = _LEGACY_CANONICAL.replace(
            '"n_simulations":1000', '"n_simulations":25').replace('"seed":null', '"seed":3')
        assert artifact.provenance.config_json == expected

    def test_a_declared_policy_is_part_of_the_canonical_identity(self) -> None:
        text = canonical_monte_carlo_json(_config())
        assert json.loads(text)["risk_policy"] == _POLICY
        assert text != canonical_monte_carlo_json(_config(risk_policy=_policy(
            max_drawdown_pct=12.0)))

    def test_the_campaign_form_schema_offers_the_nested_policy_without_defaults(self) -> None:
        fields = {item["path"]: item for item in campaign_creation_schema()["fields"]}
        prefix = "robustness_config.monte_carlo.risk_policy"
        # The nested object is described field by field; the opaque scalar is not.
        assert prefix not in fields
        assert "robustness_config.monte_carlo.seed" not in fields
        policy = {path[len(prefix) + 1:]: item for path, item in fields.items()
                  if path.startswith(prefix + ".")}
        assert set(policy) == set(_POLICY)
        assert all(item["required"] is True for item in policy.values())
        # No operational value is offered: only the format version is fixed metadata.
        assert all("default" not in item and "default_literal" not in item
                   for item in policy.values())
        assert policy["version"]["fixed"] == 1
        assert [name for name, item in policy.items() if "fixed" in item] == ["version"]
        assert policy["drawdown_percentile"]["choices"] == [50, 80, 90, 95]
        assert [name for name, item in policy.items() if "choices" in item] == [
            "drawdown_percentile"]
        assert policy["ruin_enabled"]["kind"] == "boolean"
        assert {name for name, item in policy.items() if item["nullable"]} == {
            "ruin_critical_loss_pct", "ruin_max_frequency_pct"}
        assert {policy[name]["kind"] for name in (
            "max_drawdown_pct", "min_profit_p10_pct", "ruin_critical_loss_pct",
            "ruin_max_frequency_pct")} == {"number"}


class TestPublicLoaders:
    def _profile(self, tmp_path, monte_carlo: dict[str, object]):
        path = tmp_path / "profile.json"
        path.write_text(json.dumps({
            "walk_forward": {},
            "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
            "monte_carlo": monte_carlo,
            "optimization": {"axes": [{"name": "period", "step": 1.0}],
                             "promotion_shortlist_k": 2},
            "smoke": {"window_days": 1},
        }), encoding="utf-8")
        return path

    def test_pipeline_profile_freezes_the_declared_policy(self, tmp_path) -> None:
        profile = load_profile(self._profile(
            tmp_path, {"ruin_threshold_pct": 60.0, "risk_policy": _POLICY}))
        assert dataclasses.asdict(profile.monte_carlo.risk_policy) == _POLICY

    def test_pipeline_profile_refuses_an_unknown_policy_version(self, tmp_path) -> None:
        with pytest.raises(RobustnessError, match="version"):
            load_profile(self._profile(tmp_path, {"risk_policy": _policy(version=9)}))

    def test_driver_config_loader_freezes_the_declared_policy(self) -> None:
        configs = load_pipeline_configs({
            "walk_forward": {},
            "sensitivity": {"perturbations": [{"name": "period", "step": 1}]},
            "monte_carlo": {"ruin_threshold_pct": 60.0, "risk_policy": _POLICY},
            "optimization": {"axes": [{"name": "period", "step": 1}], "promotion_shortlist_k": 2},
            "smoke": {"window_days": 1},
        })
        assert dataclasses.asdict(configs.monte_carlo.risk_policy) == _POLICY


class TestEvidencedCapital:
    def test_a_declared_policy_refuses_the_inferred_default_capital(self) -> None:
        with pytest.raises(UnevidencedCapitalError) as raised:
            extract_pnl_series(_deals(deposit=None), _config())
        assert isinstance(raised.value, DegradedInputError)

    def test_a_declared_policy_uses_the_recorded_deposit(self) -> None:
        assert extract_pnl_series(_deals(deposit=25000.0), _config()).starting_balance == 25000.0

    def test_absent_policy_keeps_the_legacy_fallback(self) -> None:
        series = extract_pnl_series(_deals(deposit=None), MonteCarloConfig())
        assert series.starting_balance == 10000.0


class TestPolicyEvaluation:
    def test_drawdown_budget_is_inclusive_on_the_declared_percentile(self) -> None:
        policy = _config().risk_policy  # 12.5% of 10000 = 1250 on dd_p90
        assert evaluate_monte_carlo_policy(_result(dd_p90=1250.0), policy).passed
        outcome = evaluate_monte_carlo_policy(_result(dd_p90=1250.01), policy)
        assert not outcome.passed and outcome.failed_checks == ("drawdown",)

    def test_the_declared_drawdown_level_is_the_one_read(self) -> None:
        policy = _config(risk_policy=_policy(drawdown_percentile=95)).risk_policy
        assert not evaluate_monte_carlo_policy(_result(dd_p90=1.0, dd_p95=1300.0), policy).passed
        policy = _config(risk_policy=_policy(drawdown_percentile=50)).risk_policy
        assert evaluate_monte_carlo_policy(_result(dd_p50=1250.0, dd_p95=9999.0), policy).passed

    def test_profit_p10_minimum_is_inclusive(self) -> None:
        policy = _config().risk_policy  # -2% of 10000 = -200 on profit_p10
        assert evaluate_monte_carlo_policy(_result(profit_p10=-200.0), policy).passed
        outcome = evaluate_monte_carlo_policy(_result(profit_p10=-200.01), policy)
        assert outcome.failed_checks == ("profit_p10",)
        # Profit is fixed to P10: an excellent P50 cannot rescue it.
        assert not evaluate_monte_carlo_policy(
            _result(profit_p10=-500.0, profit_p50=99999.0), policy).passed

    def test_ruin_frequency_percent_is_compared_as_a_fraction(self) -> None:
        policy = _config().risk_policy  # 5% maximum frequency
        assert evaluate_monte_carlo_policy(_result(risk_of_ruin=0.05), policy).passed
        assert evaluate_monte_carlo_policy(
            _result(risk_of_ruin=0.0501), policy).failed_checks == ("ruin",)

    def test_disabled_ruin_is_not_scored(self) -> None:
        policy = _config(risk_policy=_policy(
            ruin_enabled=False, ruin_critical_loss_pct=None, ruin_max_frequency_pct=None,
        )).risk_policy
        assert evaluate_monte_carlo_policy(_result(risk_of_ruin=1.0), policy).passed

    def test_every_failing_check_is_named_and_nan_never_passes(self) -> None:
        outcome = evaluate_monte_carlo_policy(
            _result(dd_p90=math.nan, profit_p10=-9999.0, risk_of_ruin=0.9), _config().risk_policy)
        assert outcome.failed_checks == ("drawdown", "profit_p10", "ruin")

    def test_percentages_use_the_result_starting_capital(self) -> None:
        policy = _config().risk_policy
        assert evaluate_monte_carlo_policy(
            _result(starting_balance=20000.0, dd_p90=2500.0, profit_p10=-400.0), policy).passed


class TestCriterionFromConfig:
    def test_absent_policy_keeps_the_legacy_criterion(self) -> None:
        criterion = monte_carlo_criterion_from_config(MonteCarloConfig())
        assert criterion is default_monte_carlo_criterion

    def test_declared_policy_ignores_the_observed_drawdown_comparison(self) -> None:
        criterion = monte_carlo_criterion_from_config(_config())
        assert criterion(_result(), 0.0) is True
        assert criterion(_result(dd_p90=5000.0), 0.0) is False
        assert criterion(_result(), 99999.0) is True


def test_more_adverse_cost_never_turns_fail_into_pass() -> None:
    series = PnLSeries(
        net_pnl=tuple([-120.0] * 20 + [150.0] * 25 + [-60.0] * 10), starting_balance=10000.0
    )
    verdicts = []
    for cost in (0.0, 5.0, 10.0, 20.0, 40.0, 80.0):
        config = _config(n_simulations=300, seed=11, per_trade_cost=cost, slippage_max=3.0,
                         min_trades=30, risk_policy=_policy(max_drawdown_pct=30.0,
                                                            min_profit_p10_pct=-10.0))
        verdicts.append(evaluate_monte_carlo_policy(run_monte_carlo(series, config),
                                                    config.risk_policy).passed)
    assert verdicts[0] is True and verdicts[-1] is False
    assert all(earlier or not later for earlier, later in zip(verdicts, verdicts[1:], strict=False))


class TestRecordedOpeningCapital:
    """Real MT5 reports keep the deposit row OUT of deals and persist it as the
    backtest's opening pair; a declared policy measures against that record."""

    def test_a_declared_policy_uses_the_recorded_opening_balance(self) -> None:
        series = extract_pnl_series(_deals(deposit=None), _config(), opening_balance=25000.0)
        assert series.starting_balance == 25000.0

    def test_an_agreeing_deposit_row_and_recorded_opening_are_accepted(self) -> None:
        series = extract_pnl_series(_deals(deposit=25000.0), _config(), opening_balance=25000.0)
        assert series.starting_balance == 25000.0

    def test_a_deposit_row_conflicting_with_the_recorded_opening_is_refused(self) -> None:
        with pytest.raises(UnevidencedCapitalError, match="disagree"):
            extract_pnl_series(_deals(deposit=12000.0), _config(), opening_balance=25000.0)

    @pytest.mark.parametrize("opening", (None, 0.0, -1.0, math.nan, math.inf))
    def test_a_missing_or_unusable_opening_is_refused_under_a_policy(self, opening) -> None:
        with pytest.raises(UnevidencedCapitalError):
            extract_pnl_series(_deals(deposit=None), _config(), opening_balance=opening)

    def test_absent_policy_ignores_the_opening_and_keeps_the_legacy_fallback(self) -> None:
        series = extract_pnl_series(
            _deals(deposit=None), MonteCarloConfig(), opening_balance=25000.0
        )
        assert series.starting_balance == 10000.0


class TestNativeReportOpeningThroughIngestion:
    """parse_report -> ingest_report -> extraction, on the committed real report:
    the deposit row is absent from deals and present only as the opening pair."""

    _REPORT = (
        __import__("pathlib").Path(__file__).resolve().parent
        / "fixtures" / "tester_reports" / "real_backtest_report.htm"
    )

    def _ingest(self, conn, report, strategy_id: str, magic: int) -> int:
        from rtb.storage.ingest import StrategyBinding, ingest_report
        from rtb.storage.repositories import StrategyRepository

        symbol = report.deals[0].symbol
        StrategyRepository(conn).register(
            strategy_id=strategy_id, version=1, magic_number=magic, symbol=symbol,
            timeframe="D1", created_at_utc="2020-01-01T00:00:00Z",
        )
        return ingest_report(
            conn, report, StrategyBinding(strategy_id, 1, magic, symbol, "D1"),
            ingested_at_utc="2020-01-01T00:00:00Z",
        ).backtest_id

    def test_policy_capital_is_the_same_backtests_recorded_opening(self, tmp_path) -> None:
        import dataclasses as dc

        from rtb.robustness.input import opening_balance_for
        from rtb.storage import db
        from rtb.storage.repositories import DealRepository
        from rtb.tester.report import parse_report

        report = parse_report(self._REPORT)
        assert report.opening_balance is not None
        assert all(deal.type != "balance" for deal in report.deals)
        conn = db.connect(tmp_path / "native.db")
        try:
            with_opening = self._ingest(conn, report, "native-a", 901)
            # A second backtest of the same deals with no recorded opening.
            other = dc.replace(report, opening_balance=None, opening_balance_at=None)
            without_opening = self._ingest(conn, other, "native-b", 902)
            config = _config(min_trades=1)
            deals = DealRepository(conn).list_for_backtest(with_opening)
            series = extract_pnl_series(
                deals, config, opening_balance=opening_balance_for(conn, with_opening)
            )
            assert series.starting_balance == report.opening_balance
            # Never borrowed from another backtest: B's own (absent) record decides.
            with pytest.raises(UnevidencedCapitalError):
                extract_pnl_series(
                    DealRepository(conn).list_for_backtest(without_opening), config,
                    opening_balance=opening_balance_for(conn, without_opening),
                )
            # Legacy extraction of the same deals is unchanged by the opening.
            legacy = extract_pnl_series(deals, MonteCarloConfig(min_trades=1),
                                        opening_balance=opening_balance_for(conn, with_opening))
            assert legacy.starting_balance == MonteCarloConfig().starting_balance
        finally:
            conn.close()
