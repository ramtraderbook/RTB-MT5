from __future__ import annotations

from rtb.storage.authored_revisions import AuthoredRevisionRepository
from rtb.strategy_library.authored_revisions import (
    AuthoredRevisionDeclaration,
    prepare_authored_revision,
)

pytest_plugins = ("tests.test_strategy_library_authorship",)


def test_bound_revision_without_source_does_not_create_a_draft(authored):
    env, client, _, _ = authored
    before = client.get("/strategy-library").json()
    parent = env.service().resolve_source(env.version_id)
    binding = prepare_authored_revision(
        env.conn, design_id="reuse-target", campaign_id=env.campaign.id,
        declaration=AuthoredRevisionDeclaration(env.version_id, parent.version.manifest_sha256),
        artifact_root=env.artifact_root, kernel_root=env.kernel_root,
    )
    AuthoredRevisionRepository(env.conn).bind(binding)
    after = client.get("/strategy-library").json()
    assert after == before
    assert "authored_revision_drafts" not in after[0]


def test_bound_revision_source_is_a_draft_within_existing_group(authored):
    env, client, directory, _ = authored
    before = client.get("/strategy-library").json()[0]
    parent = env.service().resolve_source(env.version_id)
    binding = prepare_authored_revision(
        env.conn, design_id="reuse-target", campaign_id=env.campaign.id,
        declaration=AuthoredRevisionDeclaration(env.version_id, parent.version.manifest_sha256),
        artifact_root=env.artifact_root, kernel_root=env.kernel_root,
    )
    AuthoredRevisionRepository(env.conn).bind(binding)
    target = directory.parent / "reuse-target" / "Experts"
    target.mkdir(parents=True)
    (target / "preview-extra-reuse-target.mq5").write_text("// revision", encoding="utf-8")
    response = client.get("/strategy-library?include_sources=true")
    assert response.status_code == 200, response.text
    (group,) = response.json()["strategies"]
    assert group["library_strategy_id"] == binding.library_strategy_id
    assert group["versions"] == before["versions"]
    assert group["workspace_directory"] == before["workspace_directory"]
    assert group["authorship"] == before["authorship"]
    (draft,) = group["authored_revision_drafts"]
    assert len(draft["origin_key"]) == 64
    assert draft == {
        "design_id": "reuse-target", "origin_key": draft["origin_key"],
        "workspace_directory": str(target.parent.resolve()), "authorship": "authored_draft",
    }
