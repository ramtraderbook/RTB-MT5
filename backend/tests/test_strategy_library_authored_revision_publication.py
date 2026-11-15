from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from rtb.storage import db
from rtb.storage.authored_revisions import AuthoredRevisionRepository, authored_revision_sha256
from rtb.storage.strategy_library import (
    LibraryDependencyManifest,
    StrategyLibraryConflictError,
    StrategyLibraryContractError,
    StrategyLibraryIntegrityError,
    build_version_manifest,
    version_manifest_payload,
)
from rtb.strategy_library.authored_revisions import (
    AuthoredRevisionDeclaration,
    prepare_authored_revision,
)
from rtb.strategy_library.authority import DurableAuthorityError, RequiredOriginRow
from rtb.strategy_library.models import PublicationContractError, PublicationMetadata
from rtb.strategy_library.service import StrategyLibraryPublicationService
from tests import test_strategy_library_publication as fixtures
from tests import test_strategy_library_source_resolution as signed


@pytest.fixture
def revision(tmp_path):
    conn = db.connect(":memory:")
    service, parent = fixtures._published(conn, tmp_path)
    campaign = fixtures._campaign(conn, campaign_id="camp_revision")
    fixtures._native_mint(
        conn, tmp_path, design=fixtures._design(strategy_id="revision-strategy"),
        design_id="design-revision", candidate_id="candidate-revision", campaign=campaign,
    )
    binding = prepare_authored_revision(
        conn, design_id="design-revision", campaign_id=campaign.id,
        declaration=AuthoredRevisionDeclaration(parent.version_id, parent.manifest_sha256),
        artifact_root=service.artifact_root, kernel_root=service.kernel_root,
    )
    AuthoredRevisionRepository(conn).bind(binding)
    yield conn, service, parent, campaign, binding
    conn.close()


def publish(service, campaign, metadata):
    return service.register_native_authorship(
        design_id="design-revision", campaign_id=campaign.campaign_id,
        candidate_id="candidate-revision", now_utc=fixtures._LATER, metadata=metadata,
    )


def test_revision_publishes_new_native_version_in_parent_group(revision):
    conn, service, parent, campaign, binding = revision
    result = publish(service, campaign, replace(fixtures._METADATA, version_description="Revision"))
    assert result.library_strategy_id == binding.library_strategy_id
    assert result.version_id != parent.version_id
    assert result.provenance_sha256 != parent.provenance_sha256
    assert result.technical_qualification.qualified is False
    assert conn.execute("SELECT count(*) FROM strategy_library_strategies").fetchone()[0] == 1
    parent_version = service.library.repository.get_version(parent.version_id)
    assert parent_version.manifest_sha256 == parent.manifest_sha256
    replay = publish(service, campaign, None)
    assert replay.version_id == result.version_id
    assert replay.library_strategy_id == binding.library_strategy_id


def test_missing_metadata_stays_pending_under_parent(revision):
    conn, service, parent, campaign, binding = revision
    result = publish(service, campaign, PublicationMetadata())
    assert result.status == "registration_pending"
    assert result.library_strategy_id == binding.library_strategy_id
    pending = service.get_pending_registration(result.pending_id)
    assert pending.library_strategy_id == parent.library_strategy_id
    assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 1


@pytest.mark.parametrize("field", ["name", "strategy_description"])
def test_conflicting_group_metadata_refuses_without_writes(revision, field):
    conn, service, _, campaign, _ = revision
    before = conn.total_changes
    with pytest.raises(PublicationContractError):
        publish(service, campaign, replace(fixtures._METADATA, **{field: "different"}))
    assert conn.total_changes == before


def test_existing_version_metadata_conflict_precedes_semantic_write(revision):
    conn, service, _, campaign, _ = revision
    publish(service, campaign, fixtures._METADATA)
    before, rows = conn.total_changes, tuple(conn.iterdump())
    changed = replace(fixtures._METADATA, version_description="different")
    with pytest.raises(StrategyLibraryConflictError):
        service.mint_publication_sink(metadata=changed)(fixtures._native_semantic_request(
            design_id="design-revision", campaign_id=campaign.campaign_id,
            candidate_id="candidate-revision", now_utc=fixtures._LATER,
        ))
    assert conn.total_changes == before and tuple(conn.iterdump()) == rows


def test_conflicting_existing_version_refuses_before_semantic_write(tmp_path):
    conn = db.connect(":memory:")
    try:
        service, parent = fixtures._published(conn, tmp_path)
        campaign = fixtures._campaign(conn, campaign_id="camp_revision")
        fixtures._native_mint(
            conn, tmp_path, design=fixtures._design(strategy_id="revision-strategy"),
            design_id="design-revision", candidate_id="candidate-revision", campaign=campaign,
        )
        legacy = publish(service, campaign, fixtures._METADATA)
        assert legacy.library_strategy_id != parent.library_strategy_id
        binding = prepare_authored_revision(
            conn, design_id="design-revision", campaign_id=campaign.id,
            declaration=AuthoredRevisionDeclaration(parent.version_id, parent.manifest_sha256),
            artifact_root=service.artifact_root, kernel_root=service.kernel_root,
        )
        AuthoredRevisionRepository(conn).bind(binding)
        before = conn.total_changes
        rows = tuple(conn.iterdump())
        files = {p.relative_to(service.artifact_root): p.read_bytes()
                 for p in service.artifact_root.rglob("*") if p.is_file()}
        with pytest.raises(PublicationContractError):
            service.mint_publication_sink()(fixtures._native_semantic_request(
                design_id="design-revision", campaign_id=campaign.campaign_id,
                candidate_id="candidate-revision", now_utc=fixtures._LATER,
            ))
        assert conn.total_changes == before
        assert tuple(conn.iterdump()) == rows
        assert files == {p.relative_to(service.artifact_root): p.read_bytes()
                         for p in service.artifact_root.rglob("*") if p.is_file()}
    finally:
        conn.close()


def test_native_sink_uses_stored_binding(revision):
    _, service, _, campaign, binding = revision
    payload = service.mint_publication_sink(metadata=None)(fixtures._native_semantic_request(
        design_id="design-revision", campaign_id=campaign.campaign_id,
        candidate_id="candidate-revision", now_utc=fixtures._LATER,
    ))
    assert payload["status"] == "registration_pending"
    assert payload["library_strategy_id"] == binding.library_strategy_id


def _isolated_revision(tmp_path, monkeypatch):
    import rtb.storage.evidence as evidence_module

    monkeypatch.setattr(evidence_module, "_local_authority_path", lambda: tmp_path / "no-key")
    origin, parent = signed._retained_origin(tmp_path)
    authority = signed._durable(tmp_path)
    parent_view = authority.load(parent.version_id)
    origin.close()
    conn = db.connect(tmp_path / "target.db")
    campaign = fixtures._campaign(conn, campaign_id="camp_revision")
    fixtures._native_mint(
        conn, tmp_path, design=fixtures._design(strategy_id="revision-strategy"),
        design_id="design-revision", candidate_id="candidate-revision", campaign=campaign,
    )
    service = StrategyLibraryPublicationService(
        conn=conn, artifacts=fixtures._artifacts(tmp_path),
        workspace_root=fixtures._workspace_root(tmp_path), kernel_root=fixtures.DEFAULT_KERNEL_ROOT,
        durable_authority=authority,
    )
    binding = prepare_authored_revision(
        conn, design_id="design-revision", campaign_id=campaign.id,
        declaration=AuthoredRevisionDeclaration(parent.version_id, parent.manifest_sha256),
        artifact_root=service.artifact_root, kernel_root=service.kernel_root,
        durable_authority=authority,
    )
    AuthoredRevisionRepository(conn).bind(binding)
    return conn, service, campaign, binding, authority, parent_view


def test_isolated_group_and_durable_child_keep_native_identity(tmp_path, monkeypatch):
    conn, service, campaign, binding, authority, parent = _isolated_revision(tmp_path, monkeypatch)
    try:
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 0
        metadata = replace(fixtures._METADATA, version_description="Revision")
        result = publish(service, campaign, metadata)
        group = service.library.repository.get_strategy(binding.library_strategy_id)
        assert (group.name, group.description, group.created_at_utc) == (
            binding.group_name, binding.group_description, binding.group_created_at_utc)
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 1
        assert service.library.repository.get_version(parent.version_id) is None
        child = authority.load(result.version_id)
        assert child.strategy.library_strategy_id == parent.strategy.library_strategy_id
        assert child.version.provenance_sha256 == result.provenance_sha256
        assert child.version.version_id != parent.version_id
        assert child.provenance_document["design_id"] == "design-revision"
        assert child.authored_revision == binding
        assert child.version.manifest.authored_revision_sha256 == authored_revision_sha256(binding)
        assert all(row.design_id == "design-revision" for row in child.evidence)
        assert child.qualification.qualified is False
        assert authority.load(parent.version_id) == parent
        before = {p.relative_to(service.artifact_root): p.read_bytes()
                  for p in service.artifact_root.rglob("*") if p.is_file()}
        changes = conn.total_changes
        replay = authority.retain(
            conn, version_id=result.version_id, workspace_root=service.workspace_root,
            kernel_root=service.kernel_root,
        )
        assert not replay.created and conn.total_changes == changes
        assert before == {p.relative_to(service.artifact_root): p.read_bytes()
                          for p in service.artifact_root.rglob("*") if p.is_file()}
        authority.begin_intent(
            version_id=parent.version_id, intent_key="later-parent-claim",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),),
        )
        conn.close()
        assert authority.load(result.version_id).authored_revision == binding
        assert authority.load(result.version_id).qualification == child.qualification
    finally:
        conn.close()


def _rewrite_signed_child_chain(root, version_id, signer, fault):
    commits = root / "authority-commits"
    commit_path = commits / f"{version_id}.00000001.json"
    head_path = commits / f"{version_id}.head.00000001.json"
    objects = root / "authority-objects"

    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

    def envelope(payload):
        return canonical({"payload": payload, "signature": signer.sign(canonical(payload))})

    def digest(data):
        return hashlib.sha256(data).hexdigest()

    commit = json.loads(commit_path.read_bytes())["payload"]
    identity = json.loads((objects / commit["identity_object_sha256"]).read_bytes())["payload"]
    if fault == "missing":
        del identity["authored_revision"]
    elif fault == "misbound":
        identity["authored_revision"]["group_name"] = "Other group"
    elif fault == "wrongdigest":
        identity["authored_revision"]["parent_provenance_sha256"] = "0" * 64
    identity_bytes = envelope(identity)
    identity_hash = digest(identity_bytes)
    (objects / identity_hash).write_bytes(identity_bytes)
    identity_sha = digest(canonical(identity))
    snapshot = json.loads((objects / commit["snapshot_sha256"]).read_bytes())["payload"]
    snapshot["identity_sha256"] = identity_sha
    snapshot_bytes = envelope(snapshot)
    snapshot_hash = digest(snapshot_bytes)
    (objects / snapshot_hash).write_bytes(snapshot_bytes)
    commit.update(identity_sha256=identity_sha, identity_object_sha256=identity_hash,
                  snapshot_sha256=snapshot_hash)
    commit_bytes = envelope(commit)
    commit_path.write_bytes(commit_bytes)
    head = json.loads(head_path.read_bytes())["payload"]
    head["commit_sha256"] = digest(commit_bytes)
    head_path.write_bytes(envelope(head))


@pytest.mark.parametrize("fault", ["missing", "misbound", "wrongdigest", "foreign"])
def test_signed_child_identity_requires_matching_binding(tmp_path, monkeypatch, fault):
    from rtb.storage.evidence import HmacEvidenceAuthority

    conn, service, campaign, _, authority, _ = _isolated_revision(tmp_path, monkeypatch)
    try:
        result = publish(service, campaign, fixtures._METADATA)
        signer = HmacEvidenceAuthority(signed._KEY if fault != "foreign" else b"f" * 40)
        _rewrite_signed_child_chain(service.artifact_root, result.version_id, signer, fault)
        before, rows = conn.total_changes, tuple(conn.iterdump())
        files = {p.relative_to(service.artifact_root): p.read_bytes()
                 for p in service.artifact_root.rglob("*") if p.is_file()}
        with pytest.raises(DurableAuthorityError):
            authority.load(result.version_id)
        assert conn.total_changes == before and tuple(conn.iterdump()) == rows
        assert files == {p.relative_to(service.artifact_root): p.read_bytes()
                         for p in service.artifact_root.rglob("*") if p.is_file()}
    finally:
        conn.close()


def test_isolated_group_joins_caller_transaction(tmp_path, monkeypatch):
    conn, service, campaign, binding, _, _ = _isolated_revision(tmp_path, monkeypatch)
    try:
        conn.execute("BEGIN")
        publish(service, campaign, fixtures._METADATA)
        assert conn.in_transaction
        assert service.library.repository.get_strategy(binding.library_strategy_id) is not None
        conn.execute("ROLLBACK")
        assert service.library.repository.get_strategy(binding.library_strategy_id) is None
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.mark.parametrize("fault", ["pending", "foreign"])
def test_signed_parent_refusal_has_no_effects(tmp_path, monkeypatch, fault):
    conn, service, campaign, _, authority, parent = _isolated_revision(tmp_path, monkeypatch)
    try:
        if fault == "pending":
            authority.begin_intent(
                version_id=parent.version_id, intent_key="unsettled", purpose="native_smoke_claim",
                required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),),
            )
        else:
            service = StrategyLibraryPublicationService(
                conn=conn, artifacts=fixtures._artifacts(tmp_path),
                workspace_root=fixtures._workspace_root(tmp_path),
                kernel_root=fixtures.DEFAULT_KERNEL_ROOT,
                durable_authority=signed._durable(tmp_path, key=b"f" * 40),
            )
        before, rows = conn.total_changes, tuple(conn.iterdump())
        files = {p.relative_to(service.artifact_root): p.read_bytes()
                 for p in service.artifact_root.rglob("*") if p.is_file()}
        with pytest.raises(ValueError):
            publish(service, campaign, fixtures._METADATA)
        assert conn.total_changes == before and tuple(conn.iterdump()) == rows
        assert files == {p.relative_to(service.artifact_root): p.read_bytes()
                         for p in service.artifact_root.rglob("*") if p.is_file()}
    finally:
        conn.close()


def test_legacy_custom_group_manifest_bytes_are_unchanged():
    manifest = build_version_manifest(
        library_strategy_id="custom-group", version_id="v-test", description="old",
        source_sha256="a" * 64,
        dependencies=LibraryDependencyManifest(kernel_version="1", dependencies=()),
        supported_inputs=(),
    )
    payload = version_manifest_payload(manifest)
    expected = {
        "dependencies": {"dependencies": [], "kernel_version": "1"},
        "dependencies_sha256": hashlib.sha256(
            b'{"dependencies":[],"kernel_version":"1"}'
        ).hexdigest(),
        "description": "old", "library_strategy_id": "custom-group", "manifest_version": 1,
        "provenance_sha256": None, "source_sha256": "a" * 64, "supported_inputs": [],
        "supported_inputs_sha256": hashlib.sha256(b"[]").hexdigest(), "version_id": "v-test",
    }
    assert payload.manifest_json == json.dumps(expected, sort_keys=True, separators=(",", ":"))
    assert "authored_revision_sha256" not in json.loads(payload.manifest_json)


@pytest.mark.parametrize("marker", ["", "A" * 64, "0" * 63, 12])
def test_manifest_builder_refuses_malformed_marker(marker):
    with pytest.raises(StrategyLibraryContractError):
        build_version_manifest(
            library_strategy_id="custom-group", version_id="v-test", description="old",
            source_sha256="a" * 64,
            dependencies=LibraryDependencyManifest(kernel_version="1", dependencies=()),
            supported_inputs=(), authored_revision_sha256=marker,
        )


def test_explicit_null_marker_is_refused_on_public_read(tmp_path):
    conn = db.connect(":memory:")
    try:
        service, result = fixtures._published(conn, tmp_path)
        version = service.library.repository.get_version(result.version_id)
        manifest = json.loads(version.manifest_json)
        manifest["authored_revision_sha256"] = None
        raw = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        conn.execute("DROP TRIGGER strategy_library_versions_no_update")
        conn.execute(
            "UPDATE strategy_library_versions SET manifest_json=?, manifest_sha256=? "
            "WHERE version_id=?",
            (raw, hashlib.sha256(raw.encode()).hexdigest(), result.version_id),
        )
        with pytest.raises(StrategyLibraryIntegrityError):
            service.library.repository.get_version(result.version_id)
    finally:
        conn.close()


def test_legacy_publication_keeps_derived_group(tmp_path):
    conn = db.connect(":memory:")
    try:
        _, result = fixtures._published(conn, tmp_path)
        assert result.library_strategy_id == "strategy-design-lib-pub-01"
    finally:
        conn.close()
