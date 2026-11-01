from __future__ import annotations

from pathlib import Path

from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionPolicy,
    OOSPromotionResult,
    oos_decision_metrics_json,
)
from rtb.campaign.service import record_oos_result
from rtb.oos_metrics import OOSPromotionFailureCode
from rtb.storage import db
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.repositories import StrategyRepository
from tests.test_api_final_results import _campaign, _client, _final_backtest, _seed_catalog
from tests.test_api_operator_workflow import _setup
from tests.test_campaign_machine import _make_candidate, make_v4_campaign
from tests.test_campaign_service import _SAFE_USAGE
from tests.test_oos_positive_inconclusive import SIGNIFICANCE
from tests.test_oos_sample_evidence import _candidate_with_in_sample


def test_positive_inconclusive_candidate_has_explanation_on_public_surfaces(tmp_path: Path) -> None:
    path = tmp_path / "outcome.db"
    conn = db.connect(path)
    campaign = make_v4_campaign(conn, "catalog-inconclusive")
    _make_candidate(
        conn, campaign.id, state="CANDIDATE_POSITIVE_INCONCLUSIVE",
        candidate_id="candidate-inconclusive",
    )
    conn.close()
    client = _client(path, tmp_path)

    for url in ("/candidates/candidate-inconclusive", "/candidates/candidate-inconclusive/dossier"):
        response = client.get(url)
        assert response.status_code == 200
        body = response.json()
        assert body["oos_outcome"]["verdict"] == "POSITIVE_INCONCLUSIVE"
        assert body["oos_outcome"]["positive_inconclusive"] is True
        assert "Positivo no concluyente" in body["oos_outcome"]["reason_es"]
        assert body["oos_sample_advisory"] is None
    listing = client.get("/campaigns/catalog-inconclusive/candidates").json()
    assert listing[0]["oos_outcome"]["positive_inconclusive"] is True
    # The campaign itself carries its one final-OOS decision on list and detail.
    campaigns = {item["campaign_id"]: item for item in client.get("/campaigns").json()}
    assert campaigns["catalog-inconclusive"]["oos_outcome"]["positive_inconclusive"] is True
    assert campaigns["catalog-inconclusive"]["oos_sample_advisory"] is None
    detail = client.get("/campaigns/catalog-inconclusive").json()
    assert detail["oos_outcome"]["verdict"] == "POSITIVE_INCONCLUSIVE"
    assert detail["state"] == "ACTIVE"


def test_a_campaign_without_an_oos_result_has_no_outcome(tmp_path: Path) -> None:
    path = tmp_path / "no-oos.db"
    conn = db.connect(path)
    _campaign(conn, "no-oos")
    conn.commit()
    conn.close()
    client = _client(path, tmp_path)
    detail = client.get("/campaigns/catalog-no-oos").json()
    assert detail["oos_outcome"] is None and detail["oos_sample_advisory"] is None


def test_positive_terminal_readiness_and_professional_evidence(tmp_path: Path, monkeypatch) -> None:
    client, path, _ = _setup(tmp_path)
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    conn = db.connect(path)
    campaign_id = make_v4_campaign(conn, "20261101-flow-positive").id
    _make_candidate(
        conn, campaign_id, state="CANDIDATE_POSITIVE_INCONCLUSIVE", candidate_id="cand-positive"
    )
    conn.close()
    response = client.get("/candidates/cand-positive/readiness", params={
        "terminal_id": "research_01", "profile": "config/pipeline.json",
    })
    assert response.status_code == 200
    result = response.json()
    assert result["next_stage"] is None
    assert result["ready"] is False
    assert result["arguments"] is None
    assert result["outcome_label"] == "Positivo no concluyente"
    detail = client.get("/candidates/cand-positive").json()
    assert result["outcome_reason"] == detail["oos_outcome"]["reason_es"]
    professional = client.get("/candidates/cand-positive/dossier").json()["professional_evidence"]
    assert professional["oos_status"] == "POSITIVE_INCONCLUSIVE"
    assert "resume" not in professional["next_action"].lower()


def test_existing_terminal_outcomes_keep_their_prior_guidance(tmp_path: Path) -> None:
    # Differential: approved and rejected dossiers keep the exact pre-feature
    # next_action and oos_status; only the new outcome gets new guidance.
    path = tmp_path / "terminal.db"
    _seed_catalog(path)
    client = _client(path, tmp_path)
    for candidate, status in (("cand_approved", "PASS"), ("candidate-rejected", "FAIL")):
        response = client.get(f"/candidates/{candidate}/dossier")
        assert response.status_code == 200
        professional = response.json()["professional_evidence"]
        assert professional["next_action"] == (
            "Resolve professional evidence blockers, then resume the standard driver."
        )
        assert professional["oos_status"] in {status, "NOT_SPENT"}


def test_candidate_advisory_uses_persisted_in_sample_trades(tmp_path: Path) -> None:
    path = tmp_path / "sample.db"
    conn = db.connect(path)
    candidate = _candidate_with_in_sample(conn, wins=24, trades=40)
    conn.commit()
    conn.close()
    body = _client(path, tmp_path).get(f"/candidates/{candidate.candidate_id}").json()
    assert body["oos_outcome"] is None
    assert body["oos_sample_advisory"]["in_sample_trades"] == 40
    assert body["oos_sample_advisory"]["in_sample_net_hit_rate_percent"] == 60.0


def test_final_results_treats_positive_inconclusive_as_distinct(tmp_path: Path) -> None:
    path = tmp_path / "final.db"
    conn = db.connect(path)
    campaign = make_v4_campaign(conn, "catalog-final")
    strategy = StrategyRepository(conn).register(
        strategy_id="strategy-final", version=1, magic_number=99901, symbol="EURUSD",
        timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = _make_candidate(
        conn, campaign.id, state="OPTIMIZED", candidate_id="candidate-final"
    )
    backtest = _final_backtest(
        conn, strategy_id=strategy.strategy_id, strategy_version=1, symbol="EURUSD",
        timeframe="H1", total_net_profit=100, max_drawdown=10,
        max_drawdown_percent=1, profit_factor=1.5, total_trades=100,
    )
    envelope = oos_decision_metrics_json(
        '{"total_net_profit":100.0}',
        result=OOSPromotionResult(EvidenceVerdict.POSITIVE_INCONCLUSIVE,
                                  (OOSPromotionFailureCode.SIGNIFICANCE_CROSSES,), SIGNIFICANCE),
        policy=OOSPromotionPolicy.current_professional(), search_cost=1,
    )
    record_oos_result(
        conn, campaign=campaign, candidate=CandidateRepository(conn).get(candidate.candidate_id),
        usage=_SAFE_USAGE, passed=False, backtest_id=backtest,
        metrics_json=envelope, now_utc="2020-01-02T00:00:00Z", positive_inconclusive=True,
    )
    conn.commit()
    conn.close()
    client = _client(path, tmp_path)
    result = client.get("/final-results/candidate-final")
    assert result.status_code == 200
    assert result.json()["verdict"] == "positive_inconclusive"
    assert result.json()["oos_outcome"]["reason_es"]
    assert result.json()["artifacts"]["approved_package"]["available"] is False
    filtered = client.get("/final-results", params={"verdict": "positive_inconclusive"})
    assert filtered.json()["total"] == 1
    report = client.get("/final-results-report/candidate-final")
    assert report.status_code == 200
    assert report.json()["oos_outcome"] == result.json()["oos_outcome"]
    listing = client.get("/final-results-report", params={"verdict": "positive_inconclusive"})
    assert listing.json()["items"][0]["oos_outcome"] == result.json()["oos_outcome"]
