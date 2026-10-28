"""Monte Carlo cost inputs for an evaluated candidate input (T2 / FX3).

`cost_inputs_for_evaluation` is the one place the driver measurement, the
driver reload and the gate re-derive obtain the cost facts and, for an
unequal profit/account currency, the authenticated exact-close conversion
evidence bound to the candidate's `sensitivity_stage(0)` baseline. No stress
and same-currency inputs keep their exact prior path and never read conversion
evidence or the evidence authority; a missing proof is a coverage refusal, which
the driver classifies as a resumable INCONCLUSIVE stop, never a strategy FAIL.

Every quote, profile and deal below is SYNTHETIC test data. Campaigns are seeded
through the native repositories, as the other Monte Carlo cost tests do; the
unequal-currency admission itself stays closed in this unit.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

from rtb.analytics.pairing import pair_deals
from rtb.campaign.errors import MonteCarloEvidenceError
from rtb.orchestrator.driver import _load_persisted_monte_carlo_result, _measure_monte_carlo
from rtb.orchestrator.models import NONRETRYABLE_INCONCLUSIVE
from rtb.policy_admission import RiskPolicyAdmissionError, require_cost_compatible_campaign
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.costs import CostCoverageError
from rtb.robustness.engine import pnl_series_sha256
from rtb.robustness.input import (
    cost_facts_for_campaign,
    cost_inputs_for_evaluation,
    extract_pnl_series,
    opening_balance_for,
)
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CandidateBacktestRepository,
    CandidateRepository,
    ExecutionProfileRepository,
    MonteCarloResultRepository,
)
from rtb.storage.cost_conversion import record_evidence
from rtb.storage.evidence import load_professional_evidence_authority
from rtb.storage.repositories import DealRepository
from tests import test_montecarlo_gate as gate_fixtures
from tests.test_monte_carlo_costs import _gate_deals, _profile, _stress

_PROVENANCE = {"terminal_id": "research_01", "terminal_build": 5000,
               "data_server": "Synthetic-Server", "captured_at_utc": "2020-07-01T00:00:00Z",
               "capture_operation_id": "op-fx3"}


@pytest.fixture
def conn():
    return db.connect(":memory:")


def _campaign(conn, name, *, profit="USD", config=None):
    config = config or gate_fixtures._config(cost_stress=_stress())
    campaign = gate_fixtures._pin_policy_campaign(conn, name, config)
    profile = _profile(currency_profit=profit)
    ExecutionProfileRepository(conn).bind_once(
        campaign.id,
        profile=CampaignExecutionProfileInput(
            schema_version=profile.schema_version, model=profile.model,
            profile_json=profile.canonical_json(), profile_sha256=profile.canonical_sha256(),
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    return config, campaign


def _candidate(conn, campaign, name):
    candidate, backtest_id = gate_fixtures._make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id=name, real_max_drawdown=1000.0, deals=_gate_deals())
    return candidate, backtest_id


def _evidence_document(conn, campaign, backtest_id, *, bid=125.0):
    """One quote exactly at every close of the baseline (USDJPY pays JPY at 1/bid)."""
    profile_id = ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id
    projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
    trades = pair_deals(DealRepository(conn).list_for_backtest(backtest_id)).trades
    closes = sorted({trade.exit_time + "Z" for trade in trades})  # the profile clock is UTC
    return {
        "version": 1, "profile_sha256": projection.campaign_profile_sha256,
        "account_currency": "USD", "profit_currency": "JPY",
        "profile_symbol": projection.runtime_profile.symbol,
        "window_from_utc": closes[0], "window_to_utc": closes[-1],
        "instruments": [{"symbol": "USDJPY", "currency_base": "USD", "currency_profit": "JPY",
                         "trade_calc_mode": 0}],
        "quotes": {"USDJPY": [{"time_utc": close, "bid": bid, "ask": bid + 0.1}
                              for close in closes]},
    }


def _record(conn, campaign, candidate, backtest_id, **kw):
    return record_evidence(
        conn, candidate_id=candidate.id, backtest_id=backtest_id,
        document=_evidence_document(conn, campaign, backtest_id, **kw), provenance=_PROVENANCE,
        authority=load_professional_evidence_authority(required=True),
        recorded_at_utc="2020-07-01T00:00:00Z")


def _measure(conn, campaign, candidate, config):
    return _measure_monte_carlo(
        conn, campaign=campaign, candidate=candidate, artifacts=SimpleNamespace(),
        configs=SimpleNamespace(monte_carlo=config), usage=gate_fixtures._SAFE_USAGE,
        now_fn=lambda: "2020-08-01T00:00:00Z", deps=SimpleNamespace(report_sink=None))


@pytest.fixture
def no_conversion_reads(monkeypatch):
    """Fail the test if conversion evidence or the evidence authority is read."""
    import rtb.storage.cost_conversion as storage
    import rtb.storage.evidence as evidence

    def forbidden(*_args, **_kwargs):
        raise AssertionError("conversion evidence or authority was read")

    monkeypatch.setattr(storage, "load_bound_evidence", forbidden)
    monkeypatch.setattr(evidence, "load_professional_evidence_authority", forbidden)


# --------------------------------------------------------------------------
# the helper
# --------------------------------------------------------------------------


class TestCostInputsForEvaluation:
    def test_no_stress_needs_no_facts_and_reads_nothing(self, conn, no_conversion_reads) -> None:
        config, campaign = _campaign(conn, "camp_plain")
        candidate, backtest_id = _candidate(conn, campaign, "cand_plain")
        assert cost_inputs_for_evaluation(
            conn, campaign.id, MonteCarloConfig(), candidate_row_id=candidate.id,
            backtest_id=backtest_id) == (None, None)

    def test_same_currency_returns_the_prior_facts_and_reads_no_evidence(
        self, conn, no_conversion_reads
    ) -> None:
        config, campaign = _campaign(conn, "camp_usd")
        candidate, backtest_id = _candidate(conn, campaign, "cand_usd")
        assert cost_inputs_for_evaluation(
            conn, campaign.id, config, candidate_row_id=candidate.id, backtest_id=backtest_id
        ) == (cost_facts_for_campaign(conn, campaign.id, config), None)

    def test_unequal_currency_returns_the_bound_evidence(self, conn) -> None:
        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, backtest_id = _candidate(conn, campaign, "cand_jpy")
        stored = _record(conn, campaign, candidate, backtest_id)
        facts, evidence = cost_inputs_for_evaluation(
            conn, campaign.id, config, candidate_row_id=candidate.id, backtest_id=backtest_id)
        assert (facts.currency_profit, facts.account_currency) == ("JPY", "USD")
        assert evidence.sha256 == stored.evidence_sha256

    def test_unequal_currency_without_a_bound_proof_names_the_input(self, conn) -> None:
        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, backtest_id = _candidate(conn, campaign, "cand_jpy")
        with pytest.raises(CostCoverageError, match="cand_jpy.*capture"):
            cost_inputs_for_evaluation(conn, campaign.id, config,
                                       candidate_row_id=candidate.id, backtest_id=backtest_id)

    def test_unequal_currency_without_an_authority_is_refused(self, conn, monkeypatch) -> None:
        import rtb.storage.evidence as evidence

        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, backtest_id = _candidate(conn, campaign, "cand_jpy")
        _record(conn, campaign, candidate, backtest_id)
        monkeypatch.setattr(evidence, "load_professional_evidence_authority", lambda: None)
        with pytest.raises(CostCoverageError, match="authority") as caught:
            cost_inputs_for_evaluation(conn, campaign.id, config,
                                       candidate_row_id=candidate.id, backtest_id=backtest_id)
        message = str(caught.value)
        assert "cand_jpy" in message and f"backtest {backtest_id}" in message
        assert "capture" in message

    def test_a_candidate_of_another_campaign_is_refused(self, conn) -> None:
        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        _, other = _campaign(conn, "camp_jpy_other", profit="JPY")
        candidate, backtest_id = _candidate(conn, other, "cand_other")
        with pytest.raises(ValueError, match="campaign"):
            cost_inputs_for_evaluation(conn, campaign.id, config,
                                       candidate_row_id=candidate.id, backtest_id=backtest_id)

    def test_a_backtest_other_than_the_sensitivity_baseline_is_refused(self, conn) -> None:
        from tests.test_storage_cost_conversion import _TRADES, _backtest

        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, _baseline = _candidate(conn, campaign, "cand_jpy")
        other_backtest = _backtest(conn, "hash_other_stage", _TRADES)
        CandidateBacktestRepository(conn).record(
            candidate_id=candidate.id, stage="sensitivity:1", backtest_id=other_backtest,
            recorded_at_utc="2020-01-01T00:00:00Z", inputs_json="{}",
            evaluation_from_utc="2020-01-01", evaluation_to_utc="2021-01-01")
        with pytest.raises(ValueError, match="sensitivity"):
            cost_inputs_for_evaluation(conn, campaign.id, config,
                                       candidate_row_id=candidate.id, backtest_id=other_backtest)

    @pytest.mark.parametrize("bad", [True, "1", 1.0, None])
    def test_identity_arguments_must_be_integer_row_ids(self, conn, bad) -> None:
        config, campaign = _campaign(conn, "camp_usd")
        candidate, backtest_id = _candidate(conn, campaign, "cand_usd")
        with pytest.raises((TypeError, ValueError)):
            cost_inputs_for_evaluation(conn, campaign.id, config,
                                       candidate_row_id=bad, backtest_id=backtest_id)
        with pytest.raises((TypeError, ValueError)):
            cost_inputs_for_evaluation(conn, campaign.id, config,
                                       candidate_row_id=candidate.id, backtest_id=bad)


# --------------------------------------------------------------------------
# public driver measurement, gate and reload
# --------------------------------------------------------------------------


class TestConvertedPipeline:
    def test_a_converted_measurement_passes_the_gate_and_reloads_identically(self, conn) -> None:
        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, backtest_id = _candidate(conn, campaign, "cand_jpy")
        stored = _record(conn, campaign, candidate, backtest_id)
        updated = _measure(conn, campaign, candidate, config)
        row = MonteCarloResultRepository(conn).get(candidate.id)
        assert row is not None and row.backtest_id == backtest_id
        retained = json.loads(row.result_json)["cost_stress"]
        assert retained["model"] == "additional_adverse_cost_v2"
        assert retained["conversion"]["evidence_sha256"] == stored.evidence_sha256
        result, visualization, _drawdown, series, _config, _passed = (
            _load_persisted_monte_carlo_result(
                conn, campaign=campaign, candidate=updated,
                configs=SimpleNamespace(monte_carlo=config)))
        assert result.to_json() == row.result_json
        assert visualization.provenance.input_sha256 == pnl_series_sha256(series)
        facts, evidence = cost_inputs_for_evaluation(
            conn, campaign.id, config, candidate_row_id=candidate.id, backtest_id=backtest_id)
        fresh = extract_pnl_series(DealRepository(conn).list_for_backtest(backtest_id), config,
                                   opening_balance=opening_balance_for(conn, backtest_id),
                                   cost_facts=facts, cost_conversion=evidence)
        assert pnl_series_sha256(fresh) == pnl_series_sha256(series)

    def test_a_missing_proof_pauses_without_writing_a_result(self, conn) -> None:
        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, _backtest_id = _candidate(conn, campaign, "cand_jpy")
        oos_before = conn.execute("SELECT count(*) FROM oos_results").fetchone()
        with pytest.raises(CostCoverageError) as caught:
            _measure(conn, campaign, candidate, config)
        assert isinstance(caught.value, NONRETRYABLE_INCONCLUSIVE)  # INCONCLUSIVE, not FAIL
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert CandidateRepository(conn).get("cand_jpy").state == "SENSITIVITY_PASSED"
        assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == oos_before

    def test_evidence_bound_to_another_candidate_does_not_serve(self, conn) -> None:
        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, _ = _candidate(conn, campaign, "cand_jpy")
        _, other_campaign = _campaign(conn, "camp_jpy_other", profit="JPY")
        other, other_backtest = _candidate(conn, other_campaign, "cand_jpy_other")
        _record(conn, other_campaign, other, other_backtest)
        with pytest.raises(CostCoverageError, match="cand_jpy"):
            _measure(conn, campaign, candidate, config)
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_the_gate_re_derive_refuses_a_series_without_its_proof(self, conn) -> None:
        from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
        from rtb.robustness.engine import run_monte_carlo_with_visualization

        config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
        candidate, backtest_id = _candidate(conn, campaign, "cand_jpy")
        _record(conn, campaign, candidate, backtest_id)
        facts, evidence = cost_inputs_for_evaluation(
            conn, campaign.id, config, candidate_row_id=candidate.id, backtest_id=backtest_id)
        series = extract_pnl_series(DealRepository(conn).list_for_backtest(backtest_id), config,
                                    opening_balance=opening_balance_for(conn, backtest_id),
                                    cost_facts=facts, cost_conversion=evidence)
        # A series converted at other rates is not the one the bound proof yields.
        forged = dataclasses.replace(series, cost_exposure=dataclasses.replace(
            series.cost_exposure,
            spread_cash_per_point=tuple(2 * v for v in series.cost_exposure.spread_cash_per_point)))
        result, visualization = run_monte_carlo_with_visualization(forged, config)
        with pytest.raises(MonteCarloEvidenceError):
            evaluate_monte_carlo_gate(
                conn, campaign=campaign, candidate=candidate, result=result,
                visualization=visualization, real_max_drawdown=1000.0, series=forged,
                config=config, usage=gate_fixtures._SAFE_USAGE, now_utc="2020-08-01T00:00:00Z",
                backtest_id=backtest_id)
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_same_currency_measurement_is_unchanged(self, conn, no_conversion_reads) -> None:
        config, campaign = _campaign(conn, "camp_usd")
        candidate, backtest_id = _candidate(conn, campaign, "cand_usd")
        _measure(conn, campaign, candidate, config)
        retained = json.loads(MonteCarloResultRepository(conn).get(candidate.id).result_json)
        assert retained["cost_stress"]["model"] == "additional_adverse_cost_v1"
        assert "conversion" not in retained["cost_stress"]


def test_admission_still_refuses_an_unequal_currency_campaign(conn) -> None:
    config, campaign = _campaign(conn, "camp_jpy", profit="JPY")
    with pytest.raises(RiskPolicyAdmissionError, match="currency"):
        require_cost_compatible_campaign(conn, campaign_row_id=campaign.id, config=config,
                                         surface="test")
