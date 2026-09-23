"""Contract tests for the paired application's explicit mode probe.

The React shell used to learn which application it was talking to by
ABSENCE: it called `GET /results-source` and read a 404 as "normal
operator backend". Every normal page load therefore carried one expected
HTTP failure and one browser console error, which is the noise this route
removes.

The route is a CONSTANT -- `{"mode": "operator"}` -- and these tests pin
that it stays one. It carries no `get_conn` dependency, so it must never
cause a database to be opened, created or migrated, and it must never
disclose a filesystem path (the isolated viewer's richer body is that
application's contract, not this one's).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.storage.schema import apply_migrations


def _normal_client(tmp_path: Path) -> tuple[TestClient, Path]:
    """The normal API, configured with a database that does NOT exist.

    The absence is the instrument, not an accident: `rtb.storage.db.connect()`
    CREATES a missing database and migrates it, so a probe that ever gained
    a database dependency would leave the configured path behind on disk.
    Tests assert the temporary directory stays empty instead.
    """
    db_path = tmp_path / "absent.db"
    app = create_app(
        ApiSettings(db_path=db_path, registry_path=tmp_path / "absent.yaml")
    )
    return TestClient(app, headers={"host": "127.0.0.1"}), db_path


def test_operator_mode_probe_returns_exactly_the_mode_and_touches_no_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = _normal_client(tmp_path)

    def _forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("the mode probe invoked the database connection")

    monkeypatch.setattr("rtb.api.deps.connect", _forbidden)
    with client:
        response = client.get("/results-source")
        assert response.status_code == 200
        assert response.json() == {"mode": "operator"}
    # No `absent.db`, and no `-wal`/`-shm` sidecar either: the configured
    # path was never opened. This is observed, not assumed.
    assert list(tmp_path.iterdir()) == []


def test_operator_mode_probe_is_get_only(tmp_path: Path) -> None:
    client, _ = _normal_client(tmp_path)
    with client:
        assert client.get("/results-source").status_code == 200
        for method in ("post", "put", "patch", "delete"):
            assert getattr(client, method)("/results-source").status_code == 405


def test_isolated_viewer_keeps_its_own_source_specific_mode(tmp_path: Path) -> None:
    """The viewer's handler is source-specific and is NOT the operator probe.

    It answers `read_only` plus its source identity, so adding the operator
    route must not shadow, replace or narrow it.
    """
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer

    db_path = tmp_path / "viewer.db"
    conn = sqlite3.connect(db_path)
    try:
        apply_migrations(conn)
    finally:
        conn.close()
    reports = tmp_path / "reports"
    reports.mkdir()
    app = create_results_viewer(
        ResultsViewerSettings(db_path, reports, "fixture", None)
    )

    with TestClient(app, headers={"host": "127.0.0.1"}) as client:
        response = client.get("/api/results-source")
        assert response.status_code == 200
        body = response.json()
        assert body["mode"] == "read_only"
        assert body["source_id"] == "fixture"
        assert body["campaign_id"] is None
        assert set(body) == {
            "mode",
            "source_id",
            "campaign_id",
            "database_path",
            "reports_root",
            "schema_version",
        }
