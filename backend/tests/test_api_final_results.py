from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionPolicy,
    OOSPromotionResult,
    OOSSignificanceEvidence,
    oos_decision_metrics_json,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.repositories import StrategyRepository
from tests.test_storage_lists import _setup_approved_package

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}


def _campaign(conn: sqlite3.Connection, suffix: str):
    return CampaignRepository(conn).create(
        campaign_id=f"catalog-{suffix}",
        spec_json=json.dumps({"strategy": suffix}),
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _candidate(
    conn: sqlite3.Connection,
    campaign_id: int,
    suffix: str,
    *,
    lineage_strategy_id: str | None = None,
):
    return CandidateRepository(conn).create(
        campaign_id=campaign_id,
        candidate_id=f"candidate-{suffix}",
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=lineage_strategy_id,
    )


def _final_backtest(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    strategy_version: int,
    symbol: str,
    timeframe: str,
    total_net_profit: float,
    max_drawdown: float,
    max_drawdown_percent: float | None,
    profit_factor: float | None,
    total_trades: int,
) -> int:
    cursor = conn.execute(
        "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, symbol, "
        "timeframe, ingested_at_utc, total_net_profit, gross_profit, gross_loss, profit_factor, "
        "expected_payoff, total_trades, max_drawdown, max_drawdown_percent) "
        "VALUES (?, ?, ?, ?, ?, ?, '2024-02-02T00:00:00Z', ?, 40.0, -15.0, ?, 2.0, ?, ?, ?)",
        (
            f"final-{strategy_id}-{strategy_version}",
            strategy_id,
            strategy_version,
            700_000 + strategy_version,
            symbol,
            timeframe,
            total_net_profit,
            profit_factor,
            total_trades,
            max_drawdown,
            max_drawdown_percent,
        ),
    )
    return int(cursor.lastrowid)


def _production_envelope(total_net_profit: float) -> str:
    return oos_decision_metrics_json(
        json.dumps({"profit_factor": 1.5, "total_net_profit": total_net_profit}),
        result=OOSPromotionResult(
            EvidenceVerdict.PASS,
            (),
            OOSSignificanceEvidence(10, 8, 2.0, 80.0, 50.0, 60.0, 90.0, True, "above"),
        ),
        policy=OOSPromotionPolicy.calibrated_defaults(),
        search_cost=1,
    )


def _make_optimized(conn: sqlite3.Connection, candidate_id: int) -> None:
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate_id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', 'objective', 0, '{}', 1.0, "
        "'2020-01-01', '2020-06-30', 1, '2020-01-01T00:00:00Z')",
        (candidate_id,),
    )
    conn.execute("UPDATE candidates SET state='OPTIMIZED' WHERE id=?", (candidate_id,))


def _seed_catalog(path: Path) -> None:
    conn = db.connect(path)
    try:
        approved = _setup_approved_package(conn, suffix="approved")
        # The shared approved fixture predates the catalogue's required final
        # OOS metric evidence. It is a disposable test database only.
        conn.execute("DROP TRIGGER oos_results_no_update")
        approved_strategy_id = conn.execute(
            "SELECT lineage_strategy_id FROM candidates WHERE id=?", (approved.candidate_id,)
        ).fetchone()[0]
        approved_backtest_id = _final_backtest(
            conn,
            strategy_id=approved_strategy_id,
            strategy_version=1,
            symbol="EURUSD",
            timeframe="H1",
            total_net_profit=25.0,
            max_drawdown=5.0,
            max_drawdown_percent=2.5,
            profit_factor=1.5,
            total_trades=12,
        )
        conn.execute(
            "UPDATE oos_results SET metrics_json='{\"total_net_profit\":25.0}', backtest_id=? "
            "WHERE candidate_id=?",
            (approved_backtest_id, approved.candidate_id),
        )

        rejected_strategy = StrategyRepository(conn).register(
            strategy_id="strategy-rejected",
            version=1,
            magic_number=700_101,
            symbol="GBPUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        rejected_campaign = _campaign(conn, "rejected")
        rejected = _candidate(
            conn,
            rejected_campaign.id,
            "rejected",
            lineage_strategy_id=rejected_strategy.strategy_id,
        )
        _make_optimized(conn, rejected.id)
        rejected_backtest_id = _final_backtest(
            conn,
            strategy_id=rejected_strategy.strategy_id,
            strategy_version=1,
            symbol="GBPUSD",
            timeframe="M15",
            total_net_profit=-25.0,
            max_drawdown=0.0,
            max_drawdown_percent=None,
            profit_factor=None,
            total_trades=7,
        )
        conn.execute(
            "INSERT INTO oos_results "
            "(campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) "
            "VALUES (?, ?, ?, 0, ?, '2024-02-02T00:00:00Z')",
            (rejected_campaign.id, rejected.id, rejected_backtest_id, _production_envelope(-25.0)),
        )
        conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (rejected.id,))

        early_campaign = _campaign(conn, "early")
        early = _candidate(conn, early_campaign.id, "early")
        conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (early.id,))

        # Exercise projection integrity defensively against persisted data that
        # pre-dates current write-origin guards; never mutate operational DBs.
        conn.execute("DROP TRIGGER oos_results_insert_requires_owned_optimized_candidate")
        conn.execute("DROP TRIGGER oos_results_claim_dispatch_owner")
        mismatch_campaign = _campaign(conn, "mismatch")
        mismatch = _candidate(conn, mismatch_campaign.id, "mismatch")
        foreign_campaign = _campaign(conn, "foreign")
        foreign = _candidate(conn, foreign_campaign.id, "foreign")
        _make_optimized(conn, mismatch.id)
        _make_optimized(conn, foreign.id)
        conn.execute(
            "INSERT INTO oos_results "
            "(campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) "
            "VALUES (?, ?, NULL, 0, '{}', '2024-03-03T00:00:00Z')",
            (mismatch_campaign.id, foreign.id),
        )
        conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (mismatch.id,))

        invalid_metrics = (
            ("malformed", "{not-json"),
            ("non-object", "[]"),
            ("empty", "{}"),
            ("missing-metric", '{"profit_factor":1.0}'),
            ("missing-backtest", '{"total_net_profit":1.0}'),
            (
                "malformed-envelope",
                '{"envelope_version":1,"raw_backtest_metrics":{"total_net_profit":1.0}}',
            ),
        )
        for index, (suffix, metrics_json) in enumerate(invalid_metrics, start=1):
            campaign = _campaign(conn, suffix)
            strategy = StrategyRepository(conn).register(
                strategy_id=f"strategy-{suffix}",
                version=1,
                magic_number=710_000 + index,
                symbol="EURUSD",
                timeframe="H1",
                created_at_utc="2020-01-01T00:00:00Z",
            )
            candidate = _candidate(
                conn,
                campaign.id,
                suffix,
                lineage_strategy_id=strategy.strategy_id,
            )
            _make_optimized(conn, candidate.id)
            backtest_id = None
            if suffix != "missing-backtest":
                backtest_id = _final_backtest(
                    conn,
                    strategy_id=strategy.strategy_id,
                    strategy_version=1,
                    symbol="EURUSD",
                    timeframe="H1",
                    total_net_profit=1.0,
                    max_drawdown=1.0,
                    max_drawdown_percent=1.0,
                    profit_factor=1.0,
                    total_trades=1,
                )
            conn.execute(
                "INSERT INTO oos_results "
                "(campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) "
                "VALUES (?, ?, ?, 0, ?, '2024-04-04T00:00:00Z')",
                (campaign.id, candidate.id, backtest_id, metrics_json),
            )
            conn.execute(
                "UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (candidate.id,)
            )
        conn.commit()
        assert approved.candidate_id != rejected.id
    finally:
        conn.close()


def _client(path: Path, tmp_path: Path) -> TestClient:
    return TestClient(
        create_app(ApiSettings(db_path=path, registry_path=tmp_path / "terminals.yaml")),
        base_url="http://127.0.0.1",
    )


def test_catalogue_includes_only_complete_approved_or_economic_final_oos_rejections(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)

    response = _client(path, tmp_path).get("/final-results")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert {item["candidate_id"] for item in payload["items"]} == {
        "cand_approved",
        "candidate-rejected",
    }
    assert {item["verdict"] for item in payload["items"]} == {"approved", "rejected"}
    assert {item["completion"] for item in payload["items"]} == {"complete"}


def test_catalogue_includes_production_bare_and_enveloped_total_net_profit_metrics(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)
    client = _client(path, tmp_path)

    catalogue = client.get("/final-results")

    assert catalogue.status_code == 200
    assert {item["candidate_id"] for item in catalogue.json()["items"]} == {
        "cand_approved",
        "candidate-rejected",
    }
    assert client.get("/final-results/cand_approved").json()["final_oos_metrics"] == {
        "total_net_profit": 25.0
    }
    assert client.get("/final-results/candidate-rejected").json()["final_oos_metrics"] == {
        "profit_factor": 1.5,
        "total_net_profit": -25.0,
    }


def test_catalogue_projects_exact_final_backtest_identity_metrics_and_filters(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)
    client = _client(path, tmp_path)

    response = client.get("/final-results")

    assert response.status_code == 200
    rows = {item["candidate_id"]: item for item in response.json()["items"]}
    approved = rows["cand_approved"].copy()
    assert approved.pop("oos_outcome")["verdict"] is None
    assert approved.pop("oos_sample_advisory") is None
    assert approved == {
        "candidate_id": "cand_approved",
        "campaign_id": "camp_approved",
        "verdict": "approved",
        "completion": "complete",
        "evidence_integrity": "verified",
        "final_oos_recorded_at_utc": "2020-01-01T00:00:00Z",
        "strategy_id": "strat_approved",
        "strategy_version": 1,
        "symbol": "EURUSD",
        "timeframe": "H1",
        "total_net_profit": 25.0,
        "profit_factor": 1.5,
        "return_to_max_drawdown": 5.0,
        "max_drawdown": 5.0,
        "max_drawdown_percent": 2.5,
        "total_trades": 12,
    }
    assert rows["candidate-rejected"]["strategy_id"] == "strategy-rejected"
    assert rows["candidate-rejected"]["return_to_max_drawdown"] is None
    assert response.json()["asset_counts"] == [
        {"symbol": "EURUSD", "timeframe": "H1", "count": 1},
        {"symbol": "GBPUSD", "timeframe": "M15", "count": 1},
    ]
    paged = client.get("/final-results", params={"limit": 1})
    assert len(paged.json()["items"]) == 1
    assert paged.json()["asset_counts"] == response.json()["asset_counts"]

    filtered = client.get(
        "/final-results",
        params={
            "verdict": "rejected",
            "symbol": "GBPUSD",
            "timeframe": "M15",
            "campaign_id": "catalog-rejected",
            "search": "STRATEGY-REJECTED",
        },
    )
    assert filtered.status_code == 200
    assert [item["candidate_id"] for item in filtered.json()["items"]] == ["candidate-rejected"]
    assert filtered.json()["asset_counts"] == [{"symbol": "GBPUSD", "timeframe": "M15", "count": 1}]


def test_catalogue_excludes_invalid_or_incomplete_final_oos_metric_evidence(tmp_path: Path) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)
    client = _client(path, tmp_path)

    catalogue = client.get("/final-results")

    assert catalogue.status_code == 200
    candidate_ids = {item["candidate_id"] for item in catalogue.json()["items"]}
    for candidate_id in (
        "candidate-malformed",
        "candidate-non-object",
        "candidate-empty",
        "candidate-missing-metric",
        "candidate-missing-backtest",
        "candidate-malformed-envelope",
    ):
        assert candidate_id not in candidate_ids
        assert client.get(f"/final-results/{candidate_id}").status_code == 404


def test_catalogue_has_stable_bounded_pagination_and_filter_counters(tmp_path: Path) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)
    client = _client(path, tmp_path)

    first = client.get("/final-results", params={"limit": 1, "offset": 0})
    second = client.get("/final-results", params={"limit": 1, "offset": 1})
    rejected = client.get("/final-results", params={"verdict": "rejected", "limit": 1})

    assert first.status_code == second.status_code == rejected.status_code == 200
    assert first.json()["total"] == second.json()["total"] == 2
    assert first.json()["counters"] == second.json()["counters"] == {
        "approved": 1,
        "rejected": 1,
        "positive_inconclusive": 0,
        "total": 2,
    }
    assert first.json()["items"][0]["candidate_id"] != second.json()["items"][0]["candidate_id"]
    assert rejected.json()["total"] == 1
    assert rejected.json()["counters"] == {
        "approved": 1, "rejected": 1, "positive_inconclusive": 0, "total": 2,
    }
    assert client.get("/final-results", params={"limit": 0}).status_code == 422
    assert client.get("/final-results", params={"limit": 101}).status_code == 422


def test_detail_separates_verdict_completion_integrity_and_artifact_availability(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)

    response = _client(path, tmp_path).get("/final-results/cand_approved")

    assert response.status_code == 200
    payload = response.json()
    assert payload["verdict"] == "approved"
    assert payload["completion"] == "complete"
    assert payload["evidence_integrity"] == "verified"
    assert payload["artifacts"]["approved_package"]["available"] is True
    assert payload["artifacts"]["final_oos_metrics"]["available"] is True

    rejected = _client(path, tmp_path).get("/final-results/candidate-rejected")
    assert rejected.status_code == 200
    assert rejected.json()["verdict"] == "rejected"
    assert rejected.json()["artifacts"]["approved_package"]["available"] is False
    assert rejected.json()["artifacts"]["final_oos_metrics"]["available"] is True


def test_final_results_get_is_select_only_and_mutation_is_not_routed(tmp_path: Path) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)
    before = hashlib.sha256(path.read_bytes()).digest()
    client = _client(path, tmp_path)

    assert client.get("/final-results").status_code == 200
    assert client.post("/final-results").status_code == 405
    assert hashlib.sha256(path.read_bytes()).digest() == before
