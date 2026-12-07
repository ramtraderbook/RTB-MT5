import json
import sqlite3

import pytest
from backend.tests.test_montecarlo_gate import (
    _SAFE_USAGE,
    _config,
    _make_campaign,
    _make_candidate_at_sensitivity_passed,
    _make_result,
    _series,
)

from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
from rtb.robustness.reference import load_monte_carlo_reference
from rtb.storage import db
from rtb.storage.campaigns import MonteCarloResultRepository
from rtb.storage.repositories import BacktestOpeningRepository, DealRepository


@pytest.fixture
def evidence(tmp_path):
    conn = db.connect(str(tmp_path / "campaign.db"))
    campaign = _make_campaign(conn)
    result = _make_result()
    dd = result.dd_p90 - 1
    candidate, backtest_id = _make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id="cand_reference", real_max_drawdown=dd
    )
    evaluate_monte_carlo_gate(
        conn, campaign=campaign, candidate=candidate, result=result, real_max_drawdown=dd,
        series=_series(), config=_config(), usage=_SAFE_USAGE,
        now_utc="2020-06-01T00:00:00Z", backtest_id=backtest_id,
    )
    BacktestOpeningRepository(conn).record(
        backtest_id=backtest_id, opening_balance=10000,
        opening_balance_at_utc="2020-01-01T00:00:00Z",
    )
    yield conn, campaign, candidate, result
    conn.close()


def test_load_matches_persisted_without_writes(evidence):
    conn, campaign, candidate, result = evidence
    changes = conn.total_changes
    loaded = load_monte_carlo_reference(
        conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
    )
    assert loaded.available, loaded.reason
    assert loaded.initial_capital == 10000
    assert loaded.rows[1].net_profit == pytest.approx(result.profit_p50)
    stored = MonteCarloResultRepository(conn).get(candidate.id)
    distribution = json.loads(stored.result_json)["distribution"]
    dd = next(metric for metric in distribution["metrics"] if metric["name"] == "max_drawdown_pct")
    assert loaded.rows[0].max_drawdown_percent == pytest.approx(dd["original"])
    for level, value in zip(distribution["levels"], dd["quantiles"], strict=True):
        row = next(row for row in loaded.rows if row.confidence == level)
        assert row.max_drawdown_percent == pytest.approx(value)
    assert conn.total_changes == changes


def test_missing_recorded_capital_does_not_use_config(evidence, monkeypatch):
    from rtb.robustness import reference

    conn, campaign, candidate, _ = evidence
    monkeypatch.setattr(reference, "opening_balance_for", lambda *_: None)
    loaded = load_monte_carlo_reference(
        conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
    )
    assert loaded.available, loaded.reason
    assert all(row.max_drawdown_percent is None for row in loaded.rows)
    assert loaded.initial_capital is None
    assert loaded.max_drawdown_percent_reason


@pytest.fixture
def evidence_copy(evidence, tmp_path):
    source, campaign, candidate, result = evidence
    copy = sqlite3.connect(str(tmp_path / "tampered.db"))
    source.backup(copy)
    # Disable triggers on this test-only connection, without dropping schema.
    copy.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    yield copy, campaign, candidate, result
    copy.close()


@pytest.mark.parametrize("field", [
    "dd_p50", "dd_p80", "dd_p90", "dd_p95", "profit_p10", "profit_p50", "profit_p90",
    "losing_streak_p50", "losing_streak_p90", "losing_streak_max",
])
def test_tampered_aggregate_unavailable(evidence_copy, field):
    conn, campaign, candidate, _ = evidence_copy
    stored = MonteCarloResultRepository(conn).get(candidate.id)
    payload = json.loads(stored.result_json)
    payload[field] += 1
    conn.execute("UPDATE monte_carlo_results SET result_json = ? WHERE candidate_id = ?",
                 (json.dumps(payload), candidate.id))
    conn.commit()
    changes = conn.total_changes
    loaded = load_monte_carlo_reference(
        conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
    )
    assert not loaded.available and field in loaded.reason
    assert conn.total_changes == changes


def test_missing_baseline_unavailable(evidence_copy):
    conn, campaign, candidate, _ = evidence_copy
    conn.execute("UPDATE candidate_backtests SET stage = ? WHERE candidate_id = ? AND stage = ?",
                 ("tampered:0", candidate.id, "sensitivity:0"))
    conn.commit()
    changes = conn.total_changes
    loaded = load_monte_carlo_reference(
        conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
    )
    assert not loaded.available and "sensitivity" in loaded.reason
    assert conn.total_changes == changes


def test_authenticated_fx_loader_replays_without_writes(tmp_path):
    from tests.test_monte_carlo_cost_pipeline import _campaign, _candidate, _measure, _record

    conn = db.connect(str(tmp_path / "fx-campaign.db"))
    try:
        config, campaign = _campaign(conn, "camp_fx_reference", profit="JPY")
        candidate, baseline = _candidate(conn, campaign, "cand_fx_reference")
        binding = _record(conn, campaign, candidate, baseline)
        _measure(conn, campaign, candidate, config)
        result = json.loads(MonteCarloResultRepository(conn).get(candidate.id).result_json)
        assert result["cost_stress"]["conversion"]["evidence_sha256"] == binding.evidence_sha256
        changes = conn.total_changes
        loaded = load_monte_carlo_reference(
            conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
        )
        assert loaded.available, loaded.reason
        assert loaded.rows[1].net_profit == pytest.approx(result["profit_p50"])
        assert conn.total_changes == changes
    finally:
        conn.close()


def test_missing_result_deals_and_authority_are_unavailable(evidence, monkeypatch):
    conn, campaign, candidate, _ = evidence
    from rtb.robustness import reference
    from rtb.robustness.costs import CostCoverageError

    def load():
        return load_monte_carlo_reference(
            conn, campaign_row_id=campaign.id, candidate_row_id=candidate.id
        )

    changes = conn.total_changes
    with monkeypatch.context() as patch:
        patch.setattr(MonteCarloResultRepository, "get", lambda self, row_id: None)
        assert "result" in load().reason
    with monkeypatch.context() as patch:
        patch.setattr(DealRepository, "list_for_backtest", lambda self, row_id: [])
        assert not load().available
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise CostCoverageError("authority verification failed")
        patch.setattr(reference, "cost_inputs_for_evaluation", fail)
        assert "authority verification failed" in load().reason
    assert conn.total_changes == changes
