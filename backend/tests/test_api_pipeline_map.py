"""The pipeline map is an isolated, read-only HTML asset route."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.routes import pipeline_map


def _client(tmp_path: Path) -> TestClient:
    settings = ApiSettings(
        db_path=tmp_path / "unused.db",
        registry_path=tmp_path / "terminals.yaml",
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def test_atlas_and_every_linked_diagram_are_servable(tmp_path: Path) -> None:
    client = _client(tmp_path)
    atlas = client.get("/pipeline-map/pipeline-atlas.html")
    assert atlas.status_code == 200
    assert atlas.headers["content-type"].startswith("text/html")
    assert atlas.headers["x-content-type-options"] == "nosniff"
    assert "script-src 'unsafe-inline'" in atlas.headers["content-security-policy"]

    linked_pages = set(re.findall(r'href="([a-z0-9-]+\.html)"', atlas.text))
    assert linked_pages == {
        "campaign-complete.html",
        "pipeline-explorer.html",
        "campaign-setup.html",
        "candidate-authoring.html",
        "model1-exploration.html",
        "pre-oos-robustness.html",
        "model4-oos.html",
        "outcomes-handoff.html",
        "strategy-journey.html",
        "strategy-journey-detailed.html",
    }
    for name in linked_pages:
        assert client.get(f"/pipeline-map/{name}").status_code == 200

    explorer = client.get("/pipeline-map/pipeline-explorer.html")
    assert explorer.status_code == 200
    assert explorer.headers["content-type"].startswith("text/html")
    assert explorer.headers["x-content-type-options"] == "nosniff"
    assert "script-src 'unsafe-inline'" in explorer.headers["content-security-policy"]


def test_route_rejects_non_html_unknown_and_traversal(tmp_path: Path) -> None:
    client = _client(tmp_path)
    for path in (
        "/pipeline-map/campaign-complete.json",
        "/pipeline-map/missing.html",
        "/pipeline-map/%2e%2e%2fsecret.html",
        "/pipeline-map/.hidden.html",
    ):
        assert client.get(path).status_code == 404


def test_route_rejects_symlink_outside_diagrams(tmp_path: Path, monkeypatch) -> None:
    diagrams = tmp_path / "diagrams"
    diagrams.mkdir()
    secret = tmp_path / "secret.html"
    secret.write_text("secret", encoding="utf-8")
    (diagrams / "escape.html").symlink_to(secret)
    monkeypatch.setattr(pipeline_map, "_DIAGRAM_ROOT", diagrams)

    assert _client(tmp_path).get("/pipeline-map/escape.html").status_code == 404
