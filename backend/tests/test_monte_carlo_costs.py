"""Declared Monte Carlo cost stress (T3b): contract, exposure, engine, gate.

Every numeric value here is a deterministic TEST fixture. None of them is an
operational spread, swap or calendar choice, and none is offered as a default.
"""

from __future__ import annotations

import dataclasses
import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

from rtb.campaign.montecarlo_gate import (
    MonteCarloEvidenceError,
    evaluate_monte_carlo_gate,
    evaluate_monte_carlo_policy,
)
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.costs import (
    CostCoverageError,
    MonteCarloCostStress,
    bind_cost_exposure,
    cost_facts_from_profile,
)
from rtb.robustness.engine import (
    pnl_series_sha256,
    run_monte_carlo,
    run_monte_carlo_with_visualization,
)
from rtb.robustness.errors import DegradedInputError, RobustnessError
from rtb.robustness.input import cost_facts_for_campaign, extract_pnl_series
from rtb.robustness.models import MonteCarloResult
from rtb.serialization import canonical_monte_carlo_json, monte_carlo_provenance_json
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CandidateRepository,
    ExecutionProfileRepository,
    MonteCarloResultRepository,
)
from rtb.storage.repositories import Deal, DealRepository
from tests import test_montecarlo_gate as gate_fixtures
from tests.test_tester_profile import _profile as _base_profile

_STRESS: dict[str, object] = {
    "version": 1,
    "account_currency": "USD",
    "spread_extra_points_min": 2.0,
    "spread_extra_points_max": 6.0,
    "swap_extra_per_lot_night_min": 0.5,
    "swap_extra_per_lot_night_max": 1.5,
    "clock_basis": "broker_server",
    "rollover_cutoff": "00:00",
    # Monday..Sunday, keyed by the server weekday on which the cutoff occurs.
    "cutoff_weekday_multipliers": [1, 1, 1, 3, 1, 0, 0],
    "valid_from": "2020-01-01",
    "valid_to": "2020-12-31",
    "source": "test fixture: synthetic broker cost sheet",
    "observed_at_utc": "2020-01-01T00:00:00Z",
}


def _stress(**changes: object) -> dict[str, object]:
    return {**_STRESS, **changes}


def _profile(**changes: object):
    facts = {
        "trade_calc_mode": 0,
        "currency_profit": "USD",
        "swap_mode": 1,
        "swap_rollover3days": 3,
    }
    return dataclasses.replace(_base_profile(), **{**facts, **changes})


def _facts(**changes: object):
    profile = _profile(**changes)
    return cost_facts_from_profile(profile, profile_sha256=profile.canonical_sha256())


def _config(**changes: object) -> MonteCarloConfig:
    params: dict[str, object] = {
        "n_simulations": 25,
        "seed": 20261024,
        "min_trades": 3,
        "cost_stress": _stress(),
    }
    params.update(changes)
    return MonteCarloConfig(**params)


def _trade_deals(
    rows: list[tuple[str, str, float, float, float]], *, deposit: float | None = 10000.0
) -> list[Deal]:
    """`(entry_time, exit_time, volume, profit, swap)` round trips as `Deal` rows."""
    deals: list[Deal] = []
    seq = 0
    if deposit is not None:
        deals.append(Deal(0, 1, seq, "2020-01-01T00:00:00", 1, "", "balance", None, 0.0,
                          0.0, None, 0.0, 0.0, deposit, deposit, ""))
        seq += 1
    for entry, exit_, volume, profit, swap in rows:
        deals.append(Deal(0, 1, seq, entry, 100 + seq, "EURUSD", "buy", "in", volume,
                          1.1, 200 + seq, 0.0, 0.0, 0.0, None, ""))
        seq += 1
        deals.append(Deal(0, 1, seq, exit_, 100 + seq, "EURUSD", "sell", "out", volume,
                          1.1, 200 + seq, 0.0, swap, profit, None, ""))
        seq += 1
    return deals


def _trades(rows):
    from rtb.analytics.pairing import pair_deals

    return pair_deals(_trade_deals(rows, deposit=None)).trades


# --------------------------------------------------------------------------
# declaration
# --------------------------------------------------------------------------


class TestDeclaration:
    def test_a_mapping_is_parsed_into_the_versioned_declaration(self) -> None:
        stress = _config().cost_stress
        assert isinstance(stress, MonteCarloCostStress)
        assert stress.cutoff_weekday_multipliers == (1, 1, 1, 3, 1, 0, 0)

    @pytest.mark.parametrize("key", sorted(_STRESS))
    def test_every_value_is_required_with_no_default(self, key: str) -> None:
        raw = {name: value for name, value in _STRESS.items() if name != key}
        with pytest.raises(RobustnessError, match="explicitly"):
            _config(cost_stress=raw)

    @pytest.mark.parametrize(
        "changes",
        [
            {"version": 2},
            {"unknown": 1},
            {"spread_extra_points_min": float("nan")},
            {"spread_extra_points_max": float("inf")},
            {"swap_extra_per_lot_night_min": -0.1},
            {"spread_extra_points_min": 7.0},
            {"swap_extra_per_lot_night_min": 2.0},
            {"spread_extra_points_min": True},
            {"swap_extra_per_lot_night_max": None},
            {"account_currency": ""},
            {"account_currency": " USD"},
            {"clock_basis": "utc"},
            {"rollover_cutoff": "24:00"},
            {"rollover_cutoff": "0:00"},
            {"cutoff_weekday_multipliers": [1, 1, 1, 3, 1, 0]},
            {"cutoff_weekday_multipliers": [1, 1, 1, 3, 1, 0, -1]},
            {"cutoff_weekday_multipliers": [1, 1, 1, 3.0, 1, 0, 0]},
            {"cutoff_weekday_multipliers": [1, 1, 1, True, 1, 0, 0]},
            {"cutoff_weekday_multipliers": "1111100"},
            {"valid_from": "2020-13-01"},
            {"valid_from": "2021-01-01"},
            {"source": "   "},
            {"observed_at_utc": "2020-01-01 00:00:00"},
        ],
    )
    def test_malformed_values_are_refused(self, changes: dict[str, object]) -> None:
        with pytest.raises(RobustnessError):
            _config(cost_stress=_stress(**changes))

    def test_an_explicit_sourced_zero_range_is_accepted(self) -> None:
        config = _config(cost_stress=_stress(
            spread_extra_points_min=0.0, spread_extra_points_max=0.0,
            swap_extra_per_lot_night_min=0.0, swap_extra_per_lot_night_max=0.0,
        ))
        assert config.cost_stress.swap_extra_per_lot_night_max == 0.0

    def test_a_non_mapping_declaration_is_refused(self) -> None:
        with pytest.raises(RobustnessError, match="cost_stress"):
            _config(cost_stress=["not", "a", "mapping"])

    @pytest.mark.parametrize(
        "methods",
        [
            ("reorder", "cost", "bootstrap", "dropout"),
            ("bootstrap", "cost"),
            ("reorder", "bootstrap", "dropout"),
        ],
    )
    def test_the_cost_step_must_run_before_any_reordering(self, methods) -> None:
        with pytest.raises(RobustnessError, match="cost"):
            _config(methods=methods)

    def test_dropout_may_precede_the_cost_step(self) -> None:
        assert _config(methods=("dropout", "cost", "reorder")).methods[0] == "dropout"


class TestCanonicalIdentity:
    def test_absent_declaration_bytes_are_unchanged(self) -> None:
        legacy = MonteCarloConfig(seed=7)
        document = dataclasses.asdict(legacy)
        del document["risk_policy"], document["cost_stress"]
        assert monte_carlo_provenance_json(legacy) == json.dumps(
            document, sort_keys=True, separators=(",", ":")
        )
        assert "cost_stress" not in canonical_monte_carlo_json(legacy)

    def test_a_declared_stress_is_part_of_the_pinned_identity(self) -> None:
        pinned = json.loads(canonical_monte_carlo_json(_config()))
        assert pinned["cost_stress"] == _STRESS
        rebuilt = MonteCarloConfig(**{**pinned, "methods": tuple(pinned["methods"])})
        assert canonical_monte_carlo_json(rebuilt) == canonical_monte_carlo_json(_config())

    def test_the_form_schema_offers_every_declared_value_blank_and_required(self) -> None:
        """T4.3: the guided form describes the declaration field by field from
        the domain dataclass; only the protocol version and the one supported
        clock basis are fixed metadata, and nothing operational is offered."""
        from rtb.campaign_schema import campaign_creation_schema

        prefix = "robustness_config.monte_carlo.cost_stress"
        fields = {item["path"]: item for item in campaign_creation_schema()["fields"]}
        assert prefix not in fields
        cost = {path[len(prefix) + 1:]: item for path, item in fields.items()
                if path.startswith(prefix + ".")}
        assert set(cost) == {item.name for item in dataclasses.fields(MonteCarloCostStress)}
        assert all(item["required"] is True and item["nullable"] is False
                   for item in cost.values())
        assert all("default" not in item and "default_literal" not in item
                   for item in cost.values())
        assert {name: item["fixed"] for name, item in cost.items() if "fixed" in item} == {
            "version": 1, "clock_basis": "broker_server"}
        calendar = cost["cutoff_weekday_multipliers"]
        assert (calendar["kind"], calendar["collection"], calendar["item_kind"]) == (
            "collection", True, "integer")
        assert calendar["positions"] == ["monday", "tuesday", "wednesday", "thursday",
                                         "friday", "saturday", "sunday"]
        assert {cost[name]["kind"] for name in (
            "spread_extra_points_min", "spread_extra_points_max",
            "swap_extra_per_lot_night_min", "swap_extra_per_lot_night_max")} == {"number"}
        assert {cost[name]["kind"] for name in (
            "account_currency", "rollover_cutoff", "valid_from", "valid_to", "source",
            "observed_at_utc")} == {"string"}


# --------------------------------------------------------------------------
# captured instrument facts
# --------------------------------------------------------------------------


class TestInstrumentFacts:
    @pytest.mark.parametrize("mode", [0, 2, 3, 4, 5])
    def test_linear_calc_modes_are_supported(self, mode: int) -> None:
        assert _facts(trade_calc_mode=mode).trade_calc_mode == mode

    @pytest.mark.parametrize("mode", [1, 32, 33, 34, 36, 37, 38, 39, 64])
    def test_other_calc_modes_are_refused(self, mode: int) -> None:
        with pytest.raises(CostCoverageError, match="calc"):
            _facts(trade_calc_mode=mode)

    @pytest.mark.parametrize("field", ["trade_calc_mode", "currency_profit"])
    def test_missing_captured_facts_are_refused(self, field: str) -> None:
        with pytest.raises(CostCoverageError, match=field):
            _facts(**{field: None})

    def test_a_profit_currency_different_from_the_account_is_refused(self) -> None:
        with pytest.raises(CostCoverageError, match="currency"):
            _facts(currency_profit="JPY")

    def test_the_declared_account_currency_must_match_the_profile(self) -> None:
        stress = _config(cost_stress=_stress(account_currency="EUR")).cost_stress
        with pytest.raises(CostCoverageError, match="currency"):
            bind_cost_exposure(_trades([("2020-03-02T10:00:00", "2020-03-02T11:00:00",
                                         1.0, 1.0, 0.0)]), stress, _facts())


# --------------------------------------------------------------------------
# per-trade exposure
# --------------------------------------------------------------------------


def _exposure(rows, *, stress=None, **profile_changes):
    stress = stress or _config().cost_stress
    return bind_cost_exposure(_trades(rows), stress, _facts(**profile_changes))


class TestExposure:
    def test_spread_cash_per_point_uses_point_contract_size_and_volume(self) -> None:
        exposure = _exposure([("2020-03-02T10:00:00", "2020-03-02T11:00:00", 0.3, 1.0, 0.0)])
        assert exposure.spread_cash_per_point == pytest.approx((0.00001 * 100_000.0 * 0.3,))

    def test_a_trade_within_one_night_is_not_charged(self) -> None:
        exposure = _exposure([("2020-03-02T10:00:00", "2020-03-02T23:59:00", 1.0, 1.0, 0.0)])
        assert exposure.charge_nights == (0,)

    def test_a_same_date_trade_crossing_the_cutoff_is_charged(self) -> None:
        stress = _config(cost_stress=_stress(rollover_cutoff="22:00")).cost_stress
        exposure = _exposure(
            [("2020-03-02T21:00:00", "2020-03-02T23:00:00", 1.0, 1.0, 0.0)], stress=stress
        )
        assert exposure.charge_nights == (1,)

    def test_a_date_change_without_a_cutoff_crossing_is_not_charged(self) -> None:
        stress = _config(cost_stress=_stress(rollover_cutoff="23:00")).cost_stress
        exposure = _exposure(
            [("2020-03-02T23:30:00", "2020-03-03T22:00:00", 1.0, 1.0, 0.0)], stress=stress
        )
        assert exposure.charge_nights == (0,)

    def test_weekend_and_triple_nights_follow_the_declared_calendar(self) -> None:
        # Wed 2020-03-04 10:00 -> Mon 2020-03-09 10:00 crosses the cutoff on
        # Thu (3), Fri (1), Sat (0), Sun (0) and Mon (1).
        exposure = _exposure([("2020-03-04T10:00:00", "2020-03-09T10:00:00", 2.0, 1.0, 0.0)])
        assert exposure.charge_nights == (5,)
        assert exposure.swap_lot_charge_nights == (10.0,)

    def test_a_charge_on_every_day_is_declared_not_assumed(self) -> None:
        stress = _config(cost_stress=_stress(cutoff_weekday_multipliers=[1] * 7)).cost_stress
        exposure = _exposure(
            [("2020-03-04T10:00:00", "2020-03-09T10:00:00", 1.0, 1.0, 0.0)], stress=stress
        )
        assert exposure.charge_nights == (5,)

    def test_closing_exactly_at_the_cutoff_is_charged_opening_there_is_not(self) -> None:
        exposure = _exposure([
            ("2020-03-02T10:00:00", "2020-03-03T00:00:00", 1.0, 1.0, 0.0),
            ("2020-03-03T00:00:00", "2020-03-03T10:00:00", 1.0, 1.0, 0.0),
        ])
        assert exposure.charge_nights == (1, 0)

    def test_the_bound_broker_clock_refuses_a_nonexistent_local_time(self) -> None:
        with pytest.raises(CostCoverageError, match="nonexistent"):
            _exposure([("2020-03-29T02:30:00", "2020-03-29T05:00:00", 1.0, 1.0, 0.0)],
                      timezone="Europe/Berlin")

    def test_a_cutoff_inside_a_dst_gap_is_refused_not_guessed(self) -> None:
        stress = _config(cost_stress=_stress(rollover_cutoff="02:30")).cost_stress
        with pytest.raises(CostCoverageError, match="nonexistent"):
            _exposure([("2020-03-28T10:00:00", "2020-03-29T10:00:00", 1.0, 1.0, 0.0)],
                      stress=stress, timezone="Europe/Berlin")

    def test_an_ambiguous_local_time_is_refused(self) -> None:
        with pytest.raises(CostCoverageError, match="ambiguous"):
            _exposure([("2020-10-25T02:30:00", "2020-10-25T05:00:00", 1.0, 1.0, 0.0)],
                      timezone="Europe/Berlin")

    def test_a_trade_outside_the_declared_validity_is_refused(self) -> None:
        with pytest.raises(CostCoverageError, match="valid"):
            _exposure([("2020-12-31T10:00:00", "2021-01-01T10:00:00", 1.0, 1.0, 0.0)])

    def test_a_foreign_symbol_is_refused(self) -> None:
        trades = [dataclasses.replace(trade, symbol="GBPUSD") for trade in _trades(
            [("2020-03-02T10:00:00", "2020-03-02T11:00:00", 1.0, 1.0, 0.0)])]
        with pytest.raises(CostCoverageError, match="symbol"):
            bind_cost_exposure(trades, _config().cost_stress, _facts())

    def test_an_aware_or_unparseable_time_is_refused(self) -> None:
        with pytest.raises(CostCoverageError, match="time"):
            _exposure([("2020-03-02T10:00:00+00:00", "2020-03-02T11:00:00+00:00", 1.0, 1.0, 0.0)])


class TestBoundSeries:
    _ROWS = [
        ("2020-03-02T10:00:00", "2020-03-03T10:00:00", 1.0, 50.0, 4.0),
        ("2020-03-03T10:00:00", "2020-03-04T10:00:00", 1.0, -20.0, -4.0),
        ("2020-03-04T10:00:00", "2020-03-05T10:00:00", 1.0, 30.0, 0.0),
    ]

    def test_historical_swap_stays_inside_net_pnl_unchanged(self) -> None:
        series = extract_pnl_series(_trade_deals(self._ROWS), _config(), cost_facts=_facts())
        assert series.net_pnl == (54.0, -24.0, 30.0)
        legacy = extract_pnl_series(_trade_deals(self._ROWS), MonteCarloConfig(min_trades=3))
        assert legacy.net_pnl == series.net_pnl
        assert legacy.cost_exposure is None

    def test_the_extra_swap_charge_does_not_depend_on_the_recorded_swap(self) -> None:
        series = extract_pnl_series(_trade_deals(self._ROWS), _config(), cost_facts=_facts())
        # Positive, negative and zero recorded swap carry the same extra charge
        # exposure: one lot over one ordinary night, then one triple night.
        assert series.cost_exposure.swap_lot_charge_nights == (1.0, 1.0, 3.0)

    def test_a_declared_stress_without_captured_facts_is_refused(self) -> None:
        with pytest.raises(CostCoverageError, match="profile"):
            extract_pnl_series(_trade_deals(self._ROWS), _config())

    def test_the_coverage_refusal_is_a_degraded_input_not_a_strategy_verdict(self) -> None:
        assert issubclass(CostCoverageError, DegradedInputError)

    def test_exposure_enters_the_input_identity(self) -> None:
        stressed = extract_pnl_series(_trade_deals(self._ROWS), _config(), cost_facts=_facts())
        legacy = extract_pnl_series(_trade_deals(self._ROWS), MonteCarloConfig(min_trades=3))
        other = extract_pnl_series(
            _trade_deals(self._ROWS), _config(), cost_facts=_facts(contract_size=10_000.0)
        )
        assert len({pnl_series_sha256(s) for s in (stressed, legacy, other)}) == 3
        assert pnl_series_sha256(legacy) == pnl_series_sha256(
            dataclasses.replace(stressed, cost_exposure=None)
        )


# --------------------------------------------------------------------------
# engine
# --------------------------------------------------------------------------


def _per_step(visualization) -> dict[int, np.ndarray]:
    return {
        path.simulation_index: np.diff(np.asarray(path.values))
        for path in visualization.representative_paths
    }


class TestEngine:
    # Distinct base values identify each trade after reorder/bootstrap; only
    # trade index 2 crosses a cutoff (0.5 lot), so with a fixed spread of 0
    # and a fixed extra swap of 2.0 it alone carries an extra cost of 1.0.
    _ROWS = [
        ("2020-03-02T10:00:00", "2020-03-02T11:00:00", 1.0, 11.0, 0.0),
        ("2020-03-02T12:00:00", "2020-03-02T13:00:00", 1.0, -23.0, 0.0),
        ("2020-03-02T14:00:00", "2020-03-03T01:00:00", 0.5, 37.0, 0.0),
        ("2020-03-03T02:00:00", "2020-03-03T03:00:00", 1.0, -41.0, 0.0),
        ("2020-03-03T04:00:00", "2020-03-03T05:00:00", 1.0, 59.0, 0.0),
    ]
    _FIXED = {
        "spread_extra_points_min": 0.0, "spread_extra_points_max": 0.0,
        "swap_extra_per_lot_night_min": 2.0, "swap_extra_per_lot_night_max": 2.0,
    }

    def _pair(self, methods):
        stressed_config = _config(methods=methods, cost_stress=_stress(**self._FIXED))
        series = extract_pnl_series(_trade_deals(self._ROWS), stressed_config,
                                    cost_facts=_facts())
        base_config = dataclasses.replace(stressed_config, cost_stress=None)
        base_series = dataclasses.replace(series, cost_exposure=None)
        _, base = run_monte_carlo_with_visualization(base_series, base_config)
        _, stressed = run_monte_carlo_with_visualization(series, stressed_config)
        return _per_step(base), _per_step(stressed)

    @pytest.mark.parametrize(
        "methods",
        [
            ("cost", "reorder", "bootstrap", "dropout"),
            ("cost", "bootstrap", "reorder"),
            ("dropout", "cost", "reorder", "bootstrap"),
        ],
    )
    def test_each_cost_stays_with_its_own_trade(self, methods) -> None:
        base, stressed = self._pair(methods)
        assert set(base) == set(stressed) and len(base) == 25
        charged = 0
        for index, base_steps in base.items():
            for before, after in zip(base_steps, stressed[index], strict=True):
                if before == 0.0:  # dropped: no value, no cost
                    assert after == 0.0
                elif math.isclose(before, 37.0, abs_tol=1e-9):
                    assert after == pytest.approx(36.0, abs=1e-9)
                    charged += 1
                else:
                    assert after == pytest.approx(before, abs=1e-9)
        assert charged > 0

    def test_absent_stress_keeps_the_legacy_result_bytes(self) -> None:
        series = extract_pnl_series(_trade_deals(self._ROWS), MonteCarloConfig(min_trades=3))
        config = MonteCarloConfig(n_simulations=25, seed=5, min_trades=3)
        result = run_monte_carlo(series, config)
        assert "cost_stress" not in json.loads(result.to_json())

    def test_a_declared_stress_needs_bound_exposure_and_vice_versa(self) -> None:
        series = extract_pnl_series(_trade_deals(self._ROWS), _config(), cost_facts=_facts())
        with pytest.raises(RobustnessError, match="exposure"):
            run_monte_carlo(dataclasses.replace(series, cost_exposure=None), _config())
        with pytest.raises(RobustnessError, match="exposure"):
            run_monte_carlo(series, dataclasses.replace(_config(), cost_stress=None))

    def test_the_result_retains_the_declaration_coverage_and_limitations(self) -> None:
        series = extract_pnl_series(_trade_deals(self._ROWS), _config(), cost_facts=_facts())
        summary = run_monte_carlo(series, _config()).cost_stress
        assert summary["declaration"] == _STRESS
        assert summary["coverage"] == {
            "trades": 5, "covered_trades": 5, "charged_trades": 1,
            "total_charge_nights": 1, "total_lot_charge_nights": 0.5,
        }
        assert summary["instrument"]["trade_calc_mode"] == 0
        assert "not_a_historical_reconstruction" in summary["limitations"]
        reloaded = MonteCarloResult(**{**json.loads(run_monte_carlo(series, _config()).to_json()),
                                       "methods": tuple(_config().methods)})
        assert reloaded == run_monte_carlo(series, _config())


def test_more_adverse_declared_cost_never_turns_fail_into_pass() -> None:
    rows = [(f"2020-03-{day:02d}T10:00:00", f"2020-03-{day + 1:02d}T10:00:00", 1.0,
             (37.0 if day % 3 else -45.0), 0.0) for day in range(2, 26)]
    base_config = MonteCarloConfig(n_simulations=400, seed=11, min_trades=3)
    base = run_monte_carlo(extract_pnl_series(_trade_deals(rows), base_config), base_config)
    policy = MonteCarloConfig(risk_policy={
        "version": 1, "max_drawdown_pct": 3.0, "drawdown_percentile": 90,
        "min_profit_p10_pct": 0.5, "ruin_enabled": False,
        "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
    }).risk_policy
    for upper in (0.0, 1.0, 5.0, 20.0):
        config = dataclasses.replace(base_config, cost_stress=MonteCarloCostStress(**_stress(
            swap_extra_per_lot_night_min=0.0, swap_extra_per_lot_night_max=upper,
            spread_extra_points_min=0.0, spread_extra_points_max=upper,
        )))
        stressed = run_monte_carlo(
            extract_pnl_series(_trade_deals(rows), config, cost_facts=_facts()), config
        )
        for field in ("dd_p50", "dd_p80", "dd_p90", "dd_p95", "risk_of_ruin",
                      "prob_end_negative"):
            assert getattr(stressed, field) >= getattr(base, field) - 1e-9
        for field in ("profit_p10", "profit_p50", "profit_p90", "expectancy_ci_mid"):
            assert getattr(stressed, field) <= getattr(base, field) + 1e-9
        if evaluate_monte_carlo_policy(stressed, policy).passed:
            assert evaluate_monte_carlo_policy(base, policy).passed


# --------------------------------------------------------------------------
# gate, reload and recall over a profile-bound campaign
# --------------------------------------------------------------------------


def _gate_deals() -> list[dict[str, object]]:
    deals = [{**gate_fixtures._mc_deal(seq=0, type="balance", direction=None, profit=10000.0),
              "balance": 10000.0}]
    seq = 1
    for index, profit in enumerate([-100.0] * 15 + [90.0] * 15):
        day = 2 + index % 25
        for type_, direction, value, hour in (("buy", "in", 0.0, 10), ("sell", "out", profit, 9)):
            stamp = f"2020-{4 + index // 25:02d}-{day + (direction == 'out'):02d}T{hour:02d}:00:00"
            deals.append({**gate_fixtures._mc_deal(seq=seq, type=type_, direction=direction,
                                                   profit=value), "time_utc": stamp})
            seq += 1
    return deals


def _bound_campaign(conn, config, *, bind_profile=True):
    campaign = gate_fixtures._pin_policy_campaign(conn, "camp_cost", config)
    if bind_profile:
        profile = _profile()
        ExecutionProfileRepository(conn).bind_once(
            campaign.id,
            profile=CampaignExecutionProfileInput(
                schema_version=profile.schema_version, model=profile.model,
                profile_json=profile.canonical_json(),
                profile_sha256=profile.canonical_sha256(),
            ),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
    return campaign


class TestGateReloadRecall:
    def _drive(self, conn, *, bind_profile=True):
        config = gate_fixtures._config(cost_stress=_stress())
        campaign = _bound_campaign(conn, config, bind_profile=bind_profile)
        candidate, backtest_id = gate_fixtures._make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_cost", real_max_drawdown=1000.0,
            deals=_gate_deals(),
        )
        return config, campaign, candidate, backtest_id

    def test_fresh_result_gate_reload_and_recall_share_one_input_identity(self, conn) -> None:
        from rtb.orchestrator.driver import _load_persisted_monte_carlo_result
        from rtb.reporting.recall import recall_monte_carlo

        config, campaign, candidate, backtest_id = self._drive(conn)
        facts = cost_facts_for_campaign(conn, campaign.id, config)
        series = extract_pnl_series(DealRepository(conn).list_for_backtest(backtest_id), config,
                                    cost_facts=facts)
        result, visualization = run_monte_carlo_with_visualization(series, config)
        updated = evaluate_monte_carlo_gate(
            conn, campaign=campaign, candidate=candidate, result=result,
            visualization=visualization, real_max_drawdown=1000.0, series=series,
            config=config, usage=gate_fixtures._SAFE_USAGE, now_utc="2020-06-01T00:00:00Z",
            backtest_id=backtest_id,
        )
        stored = MonteCarloResultRepository(conn).get(updated.id)
        assert json.loads(stored.result_json)["cost_stress"] == result.cost_stress
        reloaded = _load_persisted_monte_carlo_result(
            conn, campaign=campaign, candidate=updated,
            configs=SimpleNamespace(monte_carlo=config),
        )
        assert reloaded[0] == result and reloaded[3] == series
        assert visualization.provenance.input_sha256 == pnl_series_sha256(series)
        view = recall_monte_carlo(conn, "cand_cost")
        assert view.cost_stress == result.cost_stress

    def test_a_series_without_bound_exposure_is_refused_without_mutation(self, conn) -> None:
        config, campaign, candidate, backtest_id = self._drive(conn)
        facts = cost_facts_for_campaign(conn, campaign.id, config)
        series = extract_pnl_series(DealRepository(conn).list_for_backtest(backtest_id), config,
                                    cost_facts=facts)
        legacy_config = dataclasses.replace(config, cost_stress=None)
        unbound = dataclasses.replace(series, cost_exposure=None)
        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn, campaign=campaign, candidate=candidate,
                result=run_monte_carlo(unbound, legacy_config), real_max_drawdown=1000.0,
                series=unbound, config=legacy_config, usage=gate_fixtures._SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id,
            )
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert CandidateRepository(conn).get("cand_cost").state == candidate.state

    def test_an_unbound_profile_is_a_coverage_refusal_without_mutation(self, conn) -> None:
        config, campaign, candidate, backtest_id = self._drive(conn, bind_profile=False)
        with pytest.raises(CostCoverageError, match="profile"):
            cost_facts_for_campaign(conn, campaign.id, config)
        series = extract_pnl_series(
            DealRepository(conn).list_for_backtest(backtest_id), config, cost_facts=_facts()
        )
        with pytest.raises(MonteCarloEvidenceError, match="profile"):
            evaluate_monte_carlo_gate(
                conn, campaign=campaign, candidate=candidate,
                result=run_monte_carlo(series, config), real_max_drawdown=1000.0,
                series=series, config=config, usage=gate_fixtures._SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id,
            )
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_no_declaration_reads_no_profile(self, conn) -> None:
        assert cost_facts_for_campaign(conn, 1, MonteCarloConfig()) is None


@pytest.fixture
def conn():
    from rtb.storage import db

    return db.connect(":memory:")


# --------------------------------------------------------------------------
# public request, mission and report surfaces
# --------------------------------------------------------------------------


class TestRequestAndMission:
    def test_the_request_model_carries_the_declaration(self) -> None:
        from rtb.api.models import MonteCarloConfigRequest

        config = MonteCarloConfigRequest(cost_stress=_STRESS).to_config()
        assert config.cost_stress == _config().cost_stress
        assert MonteCarloConfigRequest().to_config().cost_stress is None
        assert "cost_stress" not in MonteCarloConfigRequest().model_dump(exclude_unset=True)

    @pytest.mark.parametrize("changes", [{"extra": 1}, {"spread_extra_points_min": "2"}])
    def test_the_request_model_refuses_unknown_or_mistyped_values(self, changes) -> None:
        from pydantic import ValidationError

        from rtb.api.models import MonteCarloConfigRequest

        with pytest.raises(ValidationError):
            MonteCarloConfigRequest(cost_stress={**_STRESS, **changes})

    def test_the_mission_payload_omits_an_absent_declaration(self, tmp_path) -> None:
        from dataclasses import replace

        from rtb.api.models import MonteCarloConfigRequest
        from rtb.mission import _campaign_payload
        from tests.test_unattended_mission import _bundle

        _, bundle = _bundle(tmp_path)
        robustness = bundle.campaign.robustness_config
        # The shared bundle now declares a test cost stress (T3c); build the absent
        # shape explicitly from the same request fields.
        absent = MonteCarloConfigRequest.model_validate({
            key: value
            for key, value in robustness.monte_carlo.model_dump(exclude_unset=True).items()
            if key != "cost_stress"
        })
        legacy = _campaign_payload(replace(bundle.campaign, robustness_config=(
            robustness.model_copy(update={"monte_carlo": absent}))))[
            "robustness_config"]["monte_carlo"]
        assert "cost_stress" not in legacy
        declared = replace(bundle.campaign, robustness_config=robustness.model_copy(
            update={"monte_carlo": MonteCarloConfigRequest(cost_stress=_STRESS)}))
        payload = _campaign_payload(declared)["robustness_config"]["monte_carlo"]
        assert payload["cost_stress"] == _STRESS


class TestBackendReport:
    def _view(self, *, declared: bool):
        from rtb.reporting import RunIdentity
        from rtb.reporting.robustness import monte_carlo_view

        rows = TestEngine._ROWS
        config = _config() if declared else MonteCarloConfig(n_simulations=25, seed=3,
                                                              min_trades=3)
        series = extract_pnl_series(_trade_deals(rows), config,
                                    cost_facts=_facts() if declared else None)
        result = run_monte_carlo(series, config)
        return monte_carlo_view(result, config, RunIdentity(symbol="EURUSD",
                                                            candidate_id="cand"))

    def test_a_declared_stress_is_carried_into_the_page(self) -> None:
        from datetime import datetime

        from rtb.reporting.html_robustness import (
            build_monte_carlo_payload,
            render_monte_carlo_page,
        )

        view = self._view(declared=True)
        payload = build_monte_carlo_payload(view, datetime(2020, 1, 1))
        assert payload["cost_stress"]["declaration"]["source"] == _STRESS["source"]
        page = render_monte_carlo_page(view, generated_at=datetime(2020, 1, 1))
        assert "Estrés de costos declarado" in page
        assert _STRESS["source"] in page
        assert "no reconstruye" in page

    def test_a_legacy_page_carries_no_cost_section(self) -> None:
        from datetime import datetime

        from rtb.reporting.html_robustness import (
            build_monte_carlo_payload,
            render_monte_carlo_page,
        )

        view = self._view(declared=False)
        assert view.cost_stress is None
        assert "cost_stress" not in build_monte_carlo_payload(view, datetime(2020, 1, 1))
        assert "Estrés de costos" not in render_monte_carlo_page(
            view, generated_at=datetime(2020, 1, 1))


class TestPreparationCoverage:
    """T3c: the UTC Monte Carlo window is mapped to broker-server dates, not relabelled."""

    def _window(self):
        from rtb.robustness.costs import monte_carlo_window_utc

        return monte_carlo_window_utc(
            "2020-01-01T00:00:00Z", "2020-06-01T00:00:00Z", "2020-03-01T00:00:00Z")

    def test_the_window_matches_the_gate_baseline_dates(self) -> None:
        start, end = self._window()
        assert (start.isoformat(), end.isoformat()) == (
            "2020-01-01T00:00:00+00:00", "2020-03-01T00:00:00+00:00")

    def test_a_positive_offset_clock_needs_the_following_server_date(self) -> None:
        from rtb.robustness.costs import require_cost_preparation

        stress = _config(cost_stress=_stress(valid_to="2020-02-29")).cost_stress
        require_cost_preparation(stress, _facts(), self._window())  # UTC clock: covered
        with pytest.raises(CostCoverageError, match="2020-03-01"):
            require_cost_preparation(stress, _facts(timezone="Asia/Tokyo"), self._window())

    def test_a_negative_offset_clock_needs_the_preceding_server_date(self) -> None:
        from rtb.robustness.costs import require_cost_preparation

        stress = _config(cost_stress=_stress(valid_from="2020-01-01")).cost_stress
        with pytest.raises(CostCoverageError, match="2019-12-31"):
            require_cost_preparation(
                stress, _facts(timezone="America/New_York"), self._window())

    def test_the_declared_account_currency_is_checked_before_coverage(self) -> None:
        from rtb.robustness.costs import require_cost_preparation

        stress = _config(cost_stress=_stress(account_currency="EUR")).cost_stress
        with pytest.raises(CostCoverageError, match="currency"):
            require_cost_preparation(stress, _facts(), self._window())
