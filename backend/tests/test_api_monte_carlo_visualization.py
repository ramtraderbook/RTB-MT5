from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from backend.tests import test_montecarlo_gate as gate_fixtures
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings, get_conn
from rtb.robustness.engine import run_monte_carlo_with_visualization
from rtb.storage import db
from rtb.storage.campaigns import (
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
)


def _seed(path: Path, suffix: str, artifact_kind: str):
    conn = db.connect(path)
    try:
        campaign = gate_fixtures._make_campaign(conn, campaign_id=f"camp_api_{suffix}")
        result, artifact = run_monte_carlo_with_visualization(
            gate_fixtures._series(), gate_fixtures._config()
        )
        candidate, backtest_id = gate_fixtures._make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id=f"cand_api_{suffix}", real_max_drawdown=1.0
        )
        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            backtest_id=backtest_id,
            passed=True,
            real_max_drawdown=1.0,
            result_json=result.to_json(),
            recorded_at_utc="2026-08-13T00:00:00Z",
        )
        if artifact_kind == "available":
            MonteCarloVisualizationArtifactRepository(conn).insert(
                candidate_id=candidate.id,
                schema_version=1,
                artifact_json=artifact.to_json(),
                artifact_sha256=artifact.sha256,
                created_at_utc="2026-08-13T00:00:00Z",
            )
        elif artifact_kind != "absent":
            artifact_json = "{" if artifact_kind == "malformed" else artifact.to_json()
            schema_version = 2 if artifact_kind == "unsupported" else 1
            digest = (
                "0" * 64
                if artifact_kind == "hash_mismatch"
                else hashlib.sha256(artifact_json.encode()).hexdigest()
            )
            conn.execute(
                "INSERT INTO monte_carlo_visualization_artifacts "
                "(candidate_id,schema_version,artifact_json,artifact_sha256,created_at_utc) "
                "VALUES (?,?,?,?,?)",
                (candidate.id, schema_version, artifact_json, digest, "2026-08-13T00:00:00Z"),
            )
        return candidate.candidate_id, artifact
    finally:
        conn.close()


def _client(path: Path) -> TestClient:
    return TestClient(
        create_app(ApiSettings(db_path=path, registry_path=path.with_suffix(".yaml"))),
        base_url="http://127.0.0.1",
    )


def test_supported_valid_payload_is_available_and_verbatim(tmp_path: Path) -> None:
    path = tmp_path / "available.db"
    candidate_id, artifact = _seed(path, "available", "available")
    response = _client(path).get(f"/candidates/{candidate_id}/monte-carlo-visualization")
    assert response.status_code == 200
    assert response.json() == {
        "status": "available",
        "artifact": json.loads(artifact.to_json()),
        "reason": None,
    }


@pytest.mark.parametrize(
    ("kind", "status", "reason_fragment"),
    [
        ("absent", "legacy_absent", "not recorded"),
        ("malformed", "malformed", "JSON"),
        ("unsupported", "unsupported", "version 2"),
        ("hash_mismatch", "malformed", "hash"),
    ],
)
def test_typed_unavailable_states(
    tmp_path: Path, kind: str, status: str, reason_fragment: str
) -> None:
    path = tmp_path / f"{kind}.db"
    candidate_id, _ = _seed(path, kind, kind)
    response = _client(path).get(f"/candidates/{candidate_id}/monte-carlo-visualization")
    assert response.status_code == 200
    assert response.json()["status"] == status
    assert response.json()["artifact"] is None
    assert reason_fragment.lower() in response.json()["reason"].lower()


def test_unknown_public_candidate_is_404(tmp_path: Path) -> None:
    path = tmp_path / "unknown.db"
    conn = db.connect(path)
    conn.close()
    assert _client(path).get("/candidates/missing/monte-carlo-visualization").status_code == 404


def test_route_executes_selects_only_and_never_calls_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "readonly.db"
    candidate_id, _ = _seed(path, "readonly", "available")
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    app = create_app(ApiSettings(db_path=path, registry_path=path.with_suffix(".yaml")))
    app.dependency_overrides[get_conn] = lambda: conn

    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("GET must never invoke the Monte Carlo engine")

    monkeypatch.setattr("rtb.robustness.engine.run_monte_carlo_with_visualization", forbidden)
    response = TestClient(app, base_url="http://127.0.0.1").get(
        f"/candidates/{candidate_id}/monte-carlo-visualization"
    )
    assert response.status_code == 200
    assert statements
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in statements)
    conn.close()
