"""Tests for the read-only `rtb.api` FastAPI app (change
`phase-8a-web-api`, PR1, spec `web-api`).

Uses `TestClient` over a TMP-FILE SQLite database (never `:memory:` --
`rtb.api.deps.get_conn`'s per-request connection lifecycle opens/closes
a fresh connection to `settings.db_path` on every request, so an
in-memory database would be wiped between the seed connection and every
request connection)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}


def _make_settings(tmp_path: Path) -> ApiSettings:
    return ApiSettings(
        db_path=tmp_path / "rtb.db",
        registry_path=tmp_path / "terminals.yaml",
    )


def _seed_campaign(conn: sqlite3.Connection, suffix: str):
    return CampaignRepository(conn).create(
        campaign_id=f"camp_{suffix}",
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


def _seed_candidate(conn: sqlite3.Connection, campaign_id: int, suffix: str):
    return CandidateRepository(conn).create(
        campaign_id=campaign_id,
        candidate_id=f"cand_{suffix}",
        params_json=json.dumps({"period": 14}),
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    try:
        campaign = _seed_campaign(conn, "one")
        _seed_candidate(conn, campaign.id, "one")
        conn.commit()
    finally:
        conn.close()
    return path


@pytest.fixture
def client(db_path: Path, tmp_path: Path) -> TestClient:
    settings = ApiSettings(db_path=db_path, registry_path=tmp_path / "terminals.yaml")
    return TestClient(create_app(settings))


class TestListCampaigns:
    """Spec scenario: List and detail endpoints return stored data
    unmodified."""

    def test_returns_stored_campaigns_unmodified(
        self, client: TestClient, db_path: Path
    ) -> None:
        response = client.get("/campaigns")

        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["campaign_id"] == "camp_one"
        assert body[0]["spec"] == {"strategy": "one"}
        assert body[0]["limits"] == _LIMITS

        # No row inserted/updated/deleted as a side effect.
        conn = db.connect(db_path)
        try:
            rows = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()
            assert rows[0] == 1
        finally:
            conn.close()


class TestGetCampaign:
    def test_returns_campaign_detail(self, client: TestClient) -> None:
        response = client.get("/campaigns/camp_one")

        assert response.status_code == 200
        assert response.json()["campaign_id"] == "camp_one"

    def test_unknown_campaign_returns_404(self, client: TestClient) -> None:
        response = client.get("/campaigns/does_not_exist")

        assert response.status_code == 404


class TestListCampaignCandidates:
    def test_returns_the_campaigns_candidates(self, client: TestClient) -> None:
        response = client.get("/campaigns/camp_one/candidates")

        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["candidate_id"] == "cand_one"
        assert body[0]["params"] == {"period": 14}


class TestGetCandidate:
    def test_returns_candidate_detail_with_no_evidence_yet(self, client: TestClient) -> None:
        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        body = response.json()
        assert body["candidate_id"] == "cand_one"
        assert body["oos_result"] is None
        assert body["walk_forward_result"] is None
        assert body["sensitivity_result"] is None
        assert body["monte_carlo_result"] is None

    def test_unknown_candidate_returns_404(self, client: TestClient) -> None:
        response = client.get("/candidates/does_not_exist")

        assert response.status_code == 404

    def test_returns_robustness_evidence_when_present(
        self, client: TestClient, db_path: Path
    ) -> None:
        conn = db.connect(db_path)
        try:
            candidate = CandidateRepository(conn).get("cand_one")
            conn.execute(
                "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
            )
            conn.execute(
                "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
                "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{\"net_profit\": 10}', "
                "'2020-01-01T00:00:00Z')",
                (candidate.campaign_id, candidate.id),
            )
            conn.execute(
                "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?",
                (candidate.id,),
            )
            WalkForwardResultRepository(conn).insert(
                candidate_id=candidate.id,
                fold_windows_json="[]",
                fold_metrics_json="[]",
                profitable_fold_fraction=1.0,
                max_fold_profit_share=0.2,
                passed=True,
                recorded_at_utc="2020-01-02T00:00:00Z",
            )
            conn.execute(
                "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?",
                (candidate.id,),
            )
            SensitivityResultRepository(conn).insert(
                candidate_id=candidate.id,
                base_params_json="{}",
                grid_points_json="[]",
                grid_metrics_json="[]",
                robust_point_fraction=1.0,
                baseline_net_profit=10.0,
                evaluation_from_utc="2020-01-01",
                evaluation_to_utc="2020-05-31",
                passed=True,
                recorded_at_utc="2020-01-03T00:00:00Z",
            )
            conn.execute(
                "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?",
                (candidate.id,),
            )
            MonteCarloResultRepository(conn).insert(
                candidate_id=candidate.id,
                passed=True,
                real_max_drawdown=10.0,
                result_json="{}",
                recorded_at_utc="2020-01-04T00:00:00Z",
            )
            conn.commit()
        finally:
            conn.close()

        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        body = response.json()
        assert body["oos_result"]["metrics"] == {"net_profit": 10}
        assert body["walk_forward_result"]["passed"] is True
        assert body["sensitivity_result"]["passed"] is True
        assert body["monte_carlo_result"]["passed"] is True


class TestNoMutationRouteExists:
    """Spec scenario: No mutation route exists for baseline approval."""

    def test_no_route_maps_to_a_mutation_verb(self, client: TestClient) -> None:
        app = client.app
        for route in app.routes:
            methods = getattr(route, "methods", None)
            if methods is None:
                continue
            assert methods.issubset({"GET", "HEAD", "OPTIONS"}), (
                f"route {getattr(route, 'path', route)!r} exposes mutation "
                f"method(s) {methods - {'GET', 'HEAD', 'OPTIONS'}}"
            )
