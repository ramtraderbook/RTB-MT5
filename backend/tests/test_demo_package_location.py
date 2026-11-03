"""Where an approved demo package lives, shown on the final-results detail.

odd/tasks/retention-demo-package.md S5-S6: one stdlib-only leaf names the
bundle location for both the exporter and the API, so the web page and the
export command can never disagree about the folder.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb import approved_location
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from tests.test_api_final_results import _seed_catalog


def test_the_leaf_agrees_with_the_exporter() -> None:
    from rtb.approved import export

    repo_root = Path(export.__file__).resolve().parents[4]
    assert approved_location.APPROVED_DIRECTORY_NAME == export.APPROVED_DIRECTORY_NAME
    assert approved_location.approved_root(repo_root) == export.default_approved_root()
    assert approved_location.PRESETS_DIRECTORY_NAME == str(export._PRESETS_RELDIR)


def test_the_leaf_imports_nothing_from_rtb() -> None:
    source = Path(approved_location.__file__).read_text("utf-8")
    assert not [line for line in source.splitlines() if line.startswith(("import rtb", "from rtb"))]


def test_a_package_not_yet_exported_names_its_folder_and_command(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    mission_db = root / "backend/var/missions/20261102-x-004/research.db"
    (mission_db.parent / "generation").mkdir(parents=True)

    package = approved_location.demo_package(root, "cand-1", source_db=mission_db)

    assert package == {
        "exported": False,
        "directory": "backend/var/approved/cand-1",
        "absolute_directory": str(root.resolve() / "backend/var/approved/cand-1"),
        "preset_file": None,
        "export_command": (
            "python -m rtb.approved --candidate-id cand-1 "
            "--db backend/var/missions/20261102-x-004/research.db "
            "--generation-root backend/var/missions/20261102-x-004/generation"
        ),
    }


def test_the_operational_command_omits_the_generation_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    package = approved_location.demo_package(root, "cand-1", source_db=root / "research.db")
    assert package["export_command"] == (
        "python -m rtb.approved --candidate-id cand-1 --db research.db"
    )


def test_an_exported_package_reports_its_preset(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    bundle = root / "backend/var/approved/cand-1"
    (bundle / "Presets").mkdir(parents=True)
    (bundle / "MANIFEST.json").write_text("{}", "utf-8")
    (bundle / "Presets/strategy-x.set").write_bytes(b"preset")

    package = approved_location.demo_package(root, "cand-1", source_db=root / "research.db")

    assert package["exported"] is True
    assert package["preset_file"] == "Presets/strategy-x.set"


def test_a_folder_without_its_manifest_is_not_reported_as_exported(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "backend/var/approved/cand-1/Experts").mkdir(parents=True)
    package = approved_location.demo_package(root, "cand-1", source_db=root / "research.db")
    assert package["exported"] is False


@pytest.mark.parametrize("hostile", ["", "..", "a/b", "a\\b", ".staging", "C:x"])
def test_an_unsafe_candidate_id_has_no_package(tmp_path: Path, hostile: str) -> None:
    assert approved_location.demo_package(tmp_path, hostile, source_db=tmp_path / "x.db") is None


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from rtb.api import routes

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    monkeypatch.setattr(routes.final_results, "_REPO_ROOT", tmp_path)
    app = create_app(ApiSettings(db_path=database, registry_path=tmp_path / "terminals.yaml"))
    return TestClient(app, base_url="http://127.0.0.1")


def test_an_approved_detail_shows_where_its_demo_package_lives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _app(tmp_path, monkeypatch) as client:
        detail = client.get("/final-results/cand_approved").json()
    assert detail["verdict"] == "approved"
    assert detail["demo_package"]["directory"] == "backend/var/approved/cand_approved"
    assert detail["demo_package"]["exported"] is False
    assert detail["demo_package"]["export_command"].startswith(
        "python -m rtb.approved --candidate-id cand_approved --db "
    )


def test_a_rejected_detail_has_no_demo_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _app(tmp_path, monkeypatch) as client:
        listing = client.get("/final-results").json()
        rejected = [item for item in listing["items"] if item["verdict"] != "approved"]
        assert rejected
        detail = client.get(f"/final-results/{rejected[0]['candidate_id']}").json()
    assert detail["demo_package"] is None
