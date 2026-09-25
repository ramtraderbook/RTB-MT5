from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from urllib.parse import urljoin

from fastapi.testclient import TestClient

from rtb.mission import MissionState
from rtb.storage.missions import MissionRepository
from rtb.storage.schema import apply_migrations, latest_version

CAMPAIGN = "20260916-eurusd-h1-viewer-001"


def _fixture_db(path: Path) -> bytes:
    conn = sqlite3.connect(path)
    conn.executescript(
        f"""
        PRAGMA user_version = {latest_version()};
        CREATE TABLE campaigns (
          id INTEGER PRIMARY KEY, campaign_id TEXT NOT NULL UNIQUE, spec_json TEXT NOT NULL,
          limits_json TEXT NOT NULL, train_start_utc TEXT NOT NULL, train_end_utc TEXT NOT NULL,
          validation_start_utc TEXT NOT NULL, validation_end_utc TEXT NOT NULL,
          oos_start_utc TEXT NOT NULL, oos_end_utc TEXT NOT NULL, state TEXT NOT NULL,
          created_at_utc TEXT NOT NULL, screening_opt_in INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE campaign_robustness_configs (
          id INTEGER PRIMARY KEY, campaign_id INTEGER, walk_forward_json TEXT,
          sensitivity_json TEXT, monte_carlo_json TEXT, optimization_json TEXT,
          recorded_at_utc TEXT, real_tick_admission_policy TEXT
        );
        INSERT INTO campaigns VALUES (1, '{CAMPAIGN}', '{{}}', '{{}}',
          '2024-01-01T00:00:00Z', '2024-12-31T00:00:00Z', '2025-01-01T00:00:00Z',
          '2025-03-31T00:00:00Z', '2025-04-01T00:00:00Z', '2025-06-30T00:00:00Z',
          'CLOSED', '2026-09-16T00:00:00Z', 0);
        """
    )
    conn.commit()
    conn.close()
    return hashlib.sha256(path.read_bytes()).digest()


def _app(tmp_path: Path):
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer

    db = tmp_path / "fixture.db"
    before = _fixture_db(db)
    reports = tmp_path / "reports"
    reports.mkdir()
    settings = ResultsViewerSettings(db, reports, "fixture", CAMPAIGN)
    return create_results_viewer(settings), db, reports, before


def test_results_viewer_is_read_only_and_exposes_only_get_routes(tmp_path: Path) -> None:
    app, db, reports, before = _app(tmp_path)
    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        source = client.get("/api/results-source")
        assert source.status_code == 200
        assert source.json() == {
            "mode": "read_only",
            "source_id": "fixture",
            "campaign_id": CAMPAIGN,
            "database_path": str(db.resolve()),
            "reports_root": str(reports.resolve()),
            "schema_version": latest_version(),
        }
        assert client.get("/results-source").status_code == 404
        for path in ("/api/campaigns", f"/api/campaigns/{CAMPAIGN}", "/api/reports"):
            assert client.get(path).status_code != 405
            assert client.post(path).status_code == 405
        for path in (
            "/api/jobs", "/api/readiness", "/api/research/binding",
            "/api/campaigns/creation-schema",
        ):
            assert client.get(path).status_code == 404
    assert hashlib.sha256(db.read_bytes()).digest() == before
    assert not list(tmp_path.glob("fixture.db-*"))


def test_results_viewer_report_links_to_read_only_pipeline_atlas(tmp_path: Path) -> None:
    app, db, _, before = _app(tmp_path)
    report_url = "/api/reports/final-results.html?verdict=approved"
    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        report = client.get(report_url)
        assert report.status_code == 200
        assert 'href="../pipeline-map/pipeline-atlas.html"' in report.text
        atlas_path = urljoin(report_url, "../pipeline-map/pipeline-atlas.html")
        assert atlas_path == "/api/pipeline-map/pipeline-atlas.html"
        atlas = client.get(atlas_path)
        assert atlas.status_code == 200
        assert atlas.headers["content-type"].startswith("text/html")
        assert client.post(atlas_path).status_code == 405
        for path in (
            "/api/pipeline-map/campaign-complete.json",
            "/api/pipeline-map/%2e%2e%2fsecret.html",
        ):
            assert client.get(path).status_code == 404
    assert hashlib.sha256(db.read_bytes()).digest() == before


def test_results_viewer_exposes_final_results_without_mutating_database(tmp_path: Path) -> None:
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer
    from tests.test_api_final_results import _seed_catalog

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    before = hashlib.sha256(database.read_bytes()).digest()
    reports = tmp_path / "reports"
    reports.mkdir()
    app = create_results_viewer(ResultsViewerSettings(database, reports, "fixture", None))

    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        response = client.get("/api/final-results")
        assert response.status_code == 200
        assert response.json()["total"] == 2
        assert client.post("/api/final-results").status_code == 405

    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_results_viewer_projects_database_wide_mission_state_from_receipts(
    tmp_path: Path,
) -> None:
    """Mission records are database-wide; historical unbound rows remain nullable."""
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer

    database = tmp_path / "missions.db"
    conn = sqlite3.connect(database)
    apply_migrations(conn)
    try:
        repository = MissionRepository(conn)
        mission = repository.authorize("a" * 64, '{"retry_budget":1}', "2099-01-01T00:00:00+00:00")
        repository.transition(
            mission.mission_id,
            MissionState.ACTIVE,
            "ready_to_dispatch",
            None,
            None,
            expected_state="AUTHORIZED",
            expected_readiness="ready_to_author",
            expected_pending_action=None,
        )
    finally:
        conn.close()
    before = hashlib.sha256(database.read_bytes()).digest()
    reports = tmp_path / "reports"
    reports.mkdir()

    app = create_results_viewer(ResultsViewerSettings(database, reports, "disposable", None))
    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        response = client.get("/api/mission-results")

    assert response.status_code == 200
    assert response.json() == {
        "scope": "database_wide",
        "campaign_association": (
            "bound campaign public IDs are projected; historical unbound missions are null"
        ),
        "missions": [{
            "mission_id": mission.mission_id,
            "campaign_id": None,
            "state": "ACTIVE",
            "readiness": "ready_to_dispatch",
            "measured_outcome": None,
        }],
    }
    assert hashlib.sha256(database.read_bytes()).digest() == before
    assert not list(tmp_path.glob("missions.db-*"))


def test_results_viewer_refuses_incompatible_old_or_future_schema(
    tmp_path: Path, monkeypatch
) -> None:
    from rtb.api import results_viewer

    _, db, reports, _ = _app(tmp_path)
    monkeypatch.setattr(results_viewer, "latest_version", lambda: latest_version() + 1)
    try:
        results_viewer.create_results_viewer(
            results_viewer.ResultsViewerSettings(db, reports, "fixture", CAMPAIGN)
        )
    except ValueError as exc:
        assert "incompatible" in str(exc)
    else:
        raise AssertionError("old schema was accepted")
    monkeypatch.setattr(results_viewer, "latest_version", lambda: latest_version() - 1)
    try:
        results_viewer.create_results_viewer(
            results_viewer.ResultsViewerSettings(db, reports, "fixture", CAMPAIGN)
        )
    except ValueError as exc:
        assert "incompatible" in str(exc)
    else:
        raise AssertionError("future schema was accepted")


def test_results_viewer_confines_reports_and_requires_selected_campaign(tmp_path: Path) -> None:
    app, _, reports, _ = _app(tmp_path)
    outside = tmp_path / "outside.html"
    outside.write_text("private")
    link = reports / "safe"
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        link = reports / "safe"
    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        assert client.get("/api/reports/%2e%2e/%2e%2e/outside.html").status_code == 404
        assert client.get("/api/reports/safe/outside.html").status_code == 404
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer

    try:
        settings = ResultsViewerSettings(tmp_path / "missing", reports, "fixture", CAMPAIGN)
        create_results_viewer(settings)
    except ValueError as exc:
        assert "--db" in str(exc)
    else:
        raise AssertionError("missing database was accepted")


def test_results_viewer_serves_only_the_declared_source_scoped_typed_detail(
    tmp_path: Path,
) -> None:
    """Route parity: the viewer mirrors the application's source-aware URL."""
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer
    from tests.test_api_final_results import _seed_catalog

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    before = hashlib.sha256(database.read_bytes()).digest()
    reports = tmp_path / "reports"
    reports.mkdir()
    app = create_results_viewer(ResultsViewerSettings(database, reports, "fixture", None))

    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        scoped = client.get("/api/final-results/sources/operational/cand_approved")
        assert scoped.status_code == 200
        assert scoped.json() == client.get("/api/final-results/cand_approved").json()
        assert client.post(
            "/api/final-results/sources/operational/cand_approved"
        ).status_code == 405
        assert client.get(
            "/api/final-results/sources/unknown/cand_approved"
        ).status_code == 404

    assert hashlib.sha256(database.read_bytes()).digest() == before
