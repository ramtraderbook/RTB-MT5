"""Public read-only catalogue coverage for explicitly bound authored sources."""

import hashlib
import os

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.storage.strategy_library import (
    StrategyLibraryArtifactStore,
    StrategyLibraryPublicationRepository,
    StrategyLibraryRepository,
)
from rtb.strategy_library.origins import register_origin_workspace
from tests.test_api_strategy_library import _settings
from tests.test_strategy_library_preview import (
    _CAMPAIGN_ID,
    _CANDIDATE_ID,
    _DESIGN_ID,
    _NOW,
    _PROVENANCE,
    _SOURCE_SHA256,
    _build_env,
)


@pytest.fixture
def authored(tmp_path):
    generation = tmp_path / "var" / "generation"
    artifacts = generation.parent / "strategy-library"
    env = _build_env(tmp_path, artifact_root=artifacts, extra_design_ids=("reuse-target",))
    directory = generation / _DESIGN_ID
    (directory / "Experts").mkdir(parents=True)
    source = directory / "Experts" / "preview-fixture-strategy.mq5"
    source.write_text("// DO_NOT_EXPOSE_SOURCE", encoding="utf-8")
    register_origin_workspace(conn=env.conn, artifact_root=artifacts, workspace_root=generation)
    with TestClient(create_app(_settings(env, generation)), base_url="http://127.0.0.1") as client:
        yield env, client, directory, source
    env.conn.close()


def _files(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        # SQLite readers may update shared-memory lock bookkeeping, not evidence.
        for path in root.rglob("*")
        if path.is_file() and not path.is_symlink() and not path.name.endswith("-shm")
    }


def test_bound_source_does_not_change_versions_or_write_on_get(authored):
    env, client, directory, _source = authored
    before = _files(env.tmp_path)
    changes = env.conn.total_changes
    response = client.get("/strategy-library?include_sources=true")
    assert response.status_code == 200, response.text
    (group,) = response.json()["strategies"]
    assert group["workspace_directory"] == str(directory.resolve())
    assert group["authorship"] == "registered"
    assert len(group["versions"]) == 1
    assert group["versions"][0]["qualified"] is False
    assert group["versions"][0]["version_id"] == env.version_id
    assert "DO_NOT_EXPOSE_SOURCE" not in response.text
    assert _files(env.tmp_path) == before
    assert env.conn.total_changes == changes


def test_version_dossier_uses_its_bound_source_directory(authored):
    env, client, directory, _source = authored
    response = client.get(f"/strategy-library/strategy-{_DESIGN_ID}/versions/{env.version_id}")
    assert response.status_code == 200, response.text
    assert response.json()["strategy"]["workspace_directory"] == str(directory.resolve())


@pytest.mark.parametrize("kind", ("absent", "symlink", "hardlink"))
@pytest.mark.parametrize("alternate", (False, True))
def test_missing_or_aliased_source_does_not_grant_a_folder_reference(authored, kind, alternate):
    env, client, _directory, source = authored
    source.unlink()
    if alternate:
        source = source.with_name("alternate.mq5")
    if kind != "absent":
        target = env.tmp_path / "unrelated.mq5"
        target.write_text("// FOREIGN_SOURCE", encoding="utf-8")
        try:
            if kind == "symlink":
                source.symlink_to(target)
            else:
                os.link(target, source)
        except (OSError, NotImplementedError):
            pytest.skip("filesystem aliases unavailable")
    before = _files(env.tmp_path)
    response = client.get("/strategy-library")
    assert response.status_code == 200, response.text
    (group,) = response.json()
    assert group["workspace_directory"] is None
    assert group["authorship"] is None
    assert len(group["versions"]) == 1
    assert "FOREIGN_SOURCE" not in response.text
    assert _files(env.tmp_path) == before


def test_alternate_source_name_keeps_the_same_entry_and_qualification(authored):
    env, client, directory, source = authored
    source.rename(source.with_name("alternate.mq5"))
    before = _files(env.tmp_path)
    changes = env.conn.total_changes
    response = client.get("/strategy-library")
    assert response.status_code == 200, response.text
    (group,) = response.json()
    assert group["workspace_directory"] == str(directory.resolve())
    assert group["library_strategy_id"] == f"strategy-{_DESIGN_ID}"
    assert len(group["versions"]) == 1
    assert group["versions"][0]["version_id"] == env.version_id
    assert group["versions"][0]["qualified"] is False
    assert "DO_NOT_EXPOSE_SOURCE" not in response.text
    assert _files(env.tmp_path) == before
    assert env.conn.total_changes == changes


def test_pending_publication_merges_into_one_source_entry(authored):
    env, client, directory, _source = authored
    StrategyLibraryPublicationRepository(env.conn).register_pending_registration(
        pending_id="pending-source-test", library_strategy_id=f"strategy-{_DESIGN_ID}",
        design_id=_DESIGN_ID, campaign_id=_CAMPAIGN_ID, candidate_id=_CANDIDATE_ID,
        provenance_sha256=_PROVENANCE, authored_source_sha256=_SOURCE_SHA256,
        missing_metadata=("name",), reason="metadata not confirmed", created_at_utc=_NOW,
    )
    env.conn.commit()
    response = client.get("/strategy-library")
    assert response.status_code == 200, response.text
    (group,) = response.json()
    assert group["workspace_directory"] == str(directory.resolve())
    assert len(group["versions"]) == len(group["pending_registrations"]) == 1


def test_a_design_without_source_is_not_a_generated_ea(tmp_path):
    generation = tmp_path / "var" / "generation"
    generation.mkdir(parents=True)
    artifacts = generation.parent / "strategy-library"
    env = _build_env(tmp_path, publish=False, artifact_root=artifacts)
    try:
        register_origin_workspace(conn=env.conn, artifact_root=artifacts, workspace_root=generation)
        before = _files(tmp_path)
        app = create_app(_settings(env, generation))
        with TestClient(app, base_url="http://127.0.0.1") as client:
            response = client.get("/strategy-library")
        assert response.status_code == 200, response.text
        assert response.json() == []
        assert _files(tmp_path) == before
    finally:
        env.conn.close()


def test_identical_design_ids_in_two_origins_keep_their_own_folders(authored):
    env, client, directory, _source = authored
    other = env.tmp_path / "other"
    other.mkdir()
    foreign = _build_env(other, publish=False, artifact_root=env.artifact_root)
    generation = other / "generation"
    source_dir = generation / _DESIGN_ID / "Experts"
    source_dir.mkdir(parents=True, exist_ok=True)
    (source_dir / "preview-fixture-strategy.mq5").write_text("// other origin", encoding="utf-8")
    try:
        register_origin_workspace(
            conn=foreign.conn, artifact_root=env.artifact_root, workspace_root=generation
        )
        response = client.get("/strategy-library?include_sources=true")
        assert response.status_code == 200, response.text
        groups = response.json()["strategies"]
        assert len(groups) == 2
        primary = next(group for group in groups if group["origin_key"] is None)
        external = next(group for group in groups if group["origin_key"] is not None)
        assert primary["library_strategy_id"] == external["library_strategy_id"]
        assert primary["workspace_directory"] == str(directory.resolve())
        assert external["workspace_directory"] == str(source_dir.parent.resolve())
        assert len(primary["versions"]) == 1
        assert external["versions"] == []
        assert external["authorship"] == "authored_draft"
    finally:
        foreign.conn.close()


def test_write_ahead_reuse_marker_suppresses_pre_mint_authored_duplicate(authored):
    env, client, directory, _source = authored
    target = directory.parent / "reuse-target" / "Experts"
    target.mkdir(parents=True)
    (target / "preview-extra-reuse-target.mq5").write_text("// reused", encoding="utf-8")
    version = env.service().get_version(env.version_id).version
    StrategyLibraryRepository(
        env.conn, artifacts=StrategyLibraryArtifactStore(env.artifact_root)
    ).register_pending_reuse_marker(
        design_id="reuse-target", version_id=env.version_id,
        manifest_sha256=version.manifest_sha256, source_sha256=version.source_sha256,
        created_at_utc=_NOW,
    )
    env.conn.commit()
    response = client.get("/strategy-library")
    assert response.status_code == 200, response.text
    (group,) = response.json()
    assert group["library_strategy_id"] == f"strategy-{_DESIGN_ID}"
    assert group["versions"][0]["version_id"] == env.version_id
