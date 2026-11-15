from __future__ import annotations

import sqlite3
from dataclasses import replace

import pytest

from rtb.storage import db, schema
from rtb.storage.authored_revisions import (
    AuthoredRevisionBinding,
    AuthoredRevisionError,
    AuthoredRevisionRepository,
)
from rtb.storage.strategy_designs import StrategyDesignRepository
from tests.test_api_final_results import _campaign


@pytest.fixture
def subject(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    campaign = _campaign(conn, "revision-campaign")
    StrategyDesignRepository(conn).draft(
        campaign_id=campaign.id, design_id="design-revision", design_json="{}",
        created_at_utc="2026-01-01T00:00:00Z",
    )
    binding = AuthoredRevisionBinding(
        design_id="design-revision", campaign_id=campaign.id,
        parent_version_id="v-parent", expected_manifest_sha256="a" * 64,
        parent_provenance_sha256="b" * 64, library_strategy_id="strategy-parent",
        group_name="Parent", group_description="Original group",
        group_created_at_utc="2026-01-01T00:00:00Z",
    )
    yield conn, AuthoredRevisionRepository(conn), binding
    conn.close()


def test_binding_and_exact_replay_do_not_write(subject):
    conn, repo, binding = subject
    assert repo.get(binding.design_id) is None
    assert repo.bind(binding) == binding
    before = conn.total_changes
    assert repo.bind(binding) == binding
    assert repo.get(binding.design_id) == binding
    assert conn.total_changes == before


@pytest.mark.parametrize("field,value", [
    ("parent_version_id", "v-other"),
    ("expected_manifest_sha256", "c" * 64),
    ("parent_provenance_sha256", "c" * 64),
    ("library_strategy_id", "strategy-other"),
    ("group_name", "Other"),
    ("group_description", "Other"),
    ("group_created_at_utc", "2026-01-02T00:00:00Z"),
    ("campaign_id", 99999),
])
def test_conflicting_replay_refuses_without_writes(subject, field, value):
    conn, repo, binding = subject
    repo.bind(binding)
    before = conn.total_changes
    with pytest.raises(AuthoredRevisionError):
        repo.bind(replace(binding, **{field: value}))
    assert repo.get(binding.design_id) == binding
    assert conn.total_changes == before


@pytest.mark.parametrize("field,value", [
    ("design_id", ""), ("campaign_id", 0), ("parent_version_id", " "),
    ("expected_manifest_sha256", "A" * 64), ("parent_provenance_sha256", "bad"),
    ("library_strategy_id", ""), ("group_name", " "),
    ("group_description", ""), ("group_created_at_utc", "not-a-time"),
])
def test_malformed_input_refuses_without_writes(subject, field, value):
    conn, repo, binding = subject
    before = conn.total_changes
    with pytest.raises(AuthoredRevisionError):
        repo.bind(replace(binding, **{field: value}))
    assert repo.get(binding.design_id) is None
    assert conn.total_changes == before


def test_wrong_campaign_and_missing_design_refuse(subject):
    conn, repo, binding = subject
    before = conn.total_changes
    for other in (replace(binding, campaign_id=99999), replace(binding, design_id="missing")):
        with pytest.raises(AuthoredRevisionError):
            repo.bind(other)
    assert repo.get(binding.design_id) is None
    assert conn.total_changes == before


def test_caller_transaction_rolls_back_binding(subject):
    conn, repo, binding = subject
    conn.execute("BEGIN")
    assert repo.bind(binding) == binding
    assert conn.in_transaction
    conn.execute("ROLLBACK")
    assert repo.get(binding.design_id) is None


def test_old_schema_absence_and_malformed_present_record(tmp_path, subject):
    old = sqlite3.connect(tmp_path / "old.db")
    schema.apply_migrations(old, target_version=schema.latest_version() - 1)
    assert AuthoredRevisionRepository(old).get("legacy") is None
    old.close()
    conn, repo, binding = subject
    repo.bind(binding)
    conn.execute("PRAGMA ignore_check_constraints=ON")
    conn.execute("DROP TRIGGER authored_revision_bindings_no_update")
    conn.execute("UPDATE authored_revision_bindings SET parent_provenance_sha256='bad'")
    with pytest.raises(AuthoredRevisionError):
        repo.get(binding.design_id)


def _revision_file_hashes(root):
    import hashlib

    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file() and not p.name.endswith("-shm")
    }


@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("fault", [None, "pending", "tampered", "foreign"])
def test_revision_real_signed_authority(tmp_path, local, fault):
    from rtb.strategy_library.authored_revisions import (
        AuthoredRevisionDeclaration,
        AuthoredRevisionResolutionError,
        prepare_authored_revision,
    )
    from rtb.strategy_library.authority import DurableAuthorityError, RequiredOriginRow
    from tests import test_strategy_library_source_resolution as sr

    origin, result = sr._retained_origin(tmp_path)
    authority = sr._durable(tmp_path)
    view = authority.load(result.version_id)
    conn = origin if local else db.connect(tmp_path / "target.db")
    if fault == "pending":
        authority.begin_intent(
            version_id=result.version_id, intent_key="unfinished-revision",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),),
        )
    elif fault == "tampered":
        commit = next((sr._root(tmp_path) / "authority-commits").glob("*.00000001.json"))
        commit.write_bytes(commit.read_bytes().replace(b'"sequence":1', b'"sequence":2', 1))
    elif fault == "foreign":
        authority = sr._durable(tmp_path, key=b"f" * 40)
    before, changes = _revision_file_hashes(tmp_path), conn.total_changes

    def resolve():
        return prepare_authored_revision(
            conn, design_id="revision-target", campaign_id=1,
            declaration=AuthoredRevisionDeclaration(
                view.version.version_id, view.version.manifest_sha256,
            ), artifact_root=sr._root(tmp_path), kernel_root=sr.DEFAULT_KERNEL_ROOT,
            durable_authority=authority,
        )

    try:
        if fault:
            with pytest.raises(DurableAuthorityError) as native:
                authority.load(result.version_id)
            with pytest.raises(AuthoredRevisionResolutionError) as public:
                resolve()
            assert type(public.value.__cause__) is type(native.value)
            assert str(public.value) == "authored revision parent cannot be verified"
        else:
            binding = resolve()
            assert binding.library_strategy_id == view.strategy.library_strategy_id
            assert binding.group_name == view.strategy.name
            assert binding.group_description == view.strategy.description
            assert binding.group_created_at_utc == view.strategy.created_at_utc
            assert binding.parent_provenance_sha256 == view.version.provenance_sha256
        assert _revision_file_hashes(tmp_path) == before
        assert conn.total_changes == changes
    finally:
        if conn is not origin:
            conn.close()
        origin.close()


def test_sql_write_once_guards(subject):
    conn, repo, binding = subject
    repo.bind(binding)
    row = conn.execute("SELECT * FROM authored_revision_bindings").fetchone()
    for sql, args in [
        ("UPDATE authored_revision_bindings SET group_name='changed'", ()),
        ("DELETE FROM authored_revision_bindings", ()),
        ("INSERT OR REPLACE INTO authored_revision_bindings VALUES (?,?,?,?,?,?,?,?,?,?)", row),
        ("INSERT OR REPLACE INTO authored_revision_bindings VALUES (?,?,?,?,?,?,?,?,?,?)",
         (row[0], "other", *row[2:])),
    ]:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql, args)
    assert repo.get(binding.design_id) == binding


def _revision_environment(tmp_path):
    from tests import test_strategy_library_preview as preview_tests

    env = preview_tests._build_env(tmp_path, checks={"compile": "passed"})
    source = env.service().resolve_source(env.version_id)
    return env, source


def _declaration(source):
    from rtb.strategy_library.authored_revisions import AuthoredRevisionDeclaration

    return AuthoredRevisionDeclaration.parse({
        "version_id": source.version.version_id,
        "expected_manifest_sha256": source.version.manifest_sha256,
    })


def _prepare(env, declaration, durable_authority=None):
    from rtb.strategy_library.authored_revisions import prepare_authored_revision

    return prepare_authored_revision(
        env.conn, design_id="target-design", campaign_id=env.campaign.id,
        declaration=declaration, artifact_root=env.artifact_root,
        kernel_root=env.kernel_root, durable_authority=durable_authority,
    )


@pytest.mark.parametrize("document", [
    None, [], {}, {"version_id": None, "expected_manifest_sha256": "a" * 64},
    {"version_id": "../bad", "expected_manifest_sha256": "a" * 64},
    {"version_id": "v-test", "expected_manifest_sha256": None},
    {"version_id": "v-test", "expected_manifest_sha256": "A" * 64},
    {"version_id": "v-test", "expected_manifest_sha256": "a" * 64, "extra": 1},
])
def test_revision_declaration_rejects_invalid_objects(document):
    from rtb.strategy_library.authored_revisions import (
        AuthoredRevisionDeclaration,
        AuthoredRevisionResolutionError,
    )

    with pytest.raises(AuthoredRevisionResolutionError):
        AuthoredRevisionDeclaration.parse(document)


def test_revision_prepare_and_revalidate_are_read_only(tmp_path):
    from rtb.strategy_library.authored_revisions import verify_stored_authored_revision

    env, source = _revision_environment(tmp_path)
    declaration = _declaration(source)
    before = env.conn.total_changes
    files = {p.relative_to(env.artifact_root): p.read_bytes()
             for p in env.artifact_root.rglob("*") if p.is_file()}
    result = _prepare(env, declaration)
    assert result == AuthoredRevisionBinding(
        design_id="target-design", campaign_id=env.campaign.id,
        parent_version_id=source.version.version_id,
        expected_manifest_sha256=source.version.manifest_sha256,
        parent_provenance_sha256=source.version.provenance_sha256,
        library_strategy_id=source.strategy.library_strategy_id,
        group_name=source.strategy.name, group_description=source.strategy.description,
        group_created_at_utc=source.strategy.created_at_utc,
    )
    assert verify_stored_authored_revision(
        env.conn, binding=result, artifact_root=env.artifact_root, kernel_root=env.kernel_root,
    ) == result
    assert env.conn.total_changes == before
    assert files == {p.relative_to(env.artifact_root): p.read_bytes()
                     for p in env.artifact_root.rglob("*") if p.is_file()}
    env.conn.close()


def test_revision_refuses_wrong_manifest_and_changed_stored_group(tmp_path):
    from rtb.strategy_library.authored_revisions import (
        AuthoredRevisionResolutionError,
        verify_stored_authored_revision,
    )

    env, source = _revision_environment(tmp_path)
    declaration = _declaration(source)
    before = env.conn.total_changes
    files = {p.relative_to(env.artifact_root): p.read_bytes()
             for p in env.artifact_root.rglob("*") if p.is_file()}
    with pytest.raises(AuthoredRevisionResolutionError):
        _prepare(env, replace(declaration, expected_manifest_sha256="0" * 64))
    with pytest.raises(AuthoredRevisionResolutionError):
        _prepare(env, replace(declaration, version_id="v-nonexistent"))
    binding = _prepare(env, declaration)
    with pytest.raises(AuthoredRevisionResolutionError):
        verify_stored_authored_revision(
            env.conn, binding=replace(binding, group_name="different"),
            artifact_root=env.artifact_root, kernel_root=env.kernel_root,
        )
    assert env.conn.total_changes == before
    assert files == {p.relative_to(env.artifact_root): p.read_bytes()
                     for p in env.artifact_root.rglob("*") if p.is_file()}
    env.conn.close()


def test_revision_durable_failure_and_identity_conflict_never_fall_back(tmp_path):
    from types import SimpleNamespace

    from rtb.strategy_library.authored_revisions import AuthoredRevisionResolutionError
    from rtb.strategy_library.authority import DurableAuthorityError

    env, source = _revision_environment(tmp_path)
    declaration = _declaration(source)
    before = env.conn.total_changes

    class Authority:
        def __init__(self, view):
            self.view = view

        def load(self, version_id):
            assert version_id == source.version.version_id
            if isinstance(self.view, Exception):
                raise self.view
            return self.view

        def version_ids(self):
            return (source.version.version_id,)

    files = {p.relative_to(env.artifact_root): p.read_bytes()
             for p in env.artifact_root.rglob("*") if p.is_file()}
    good = SimpleNamespace(version=source.version, strategy=source.strategy)
    assert _prepare(env, declaration, Authority(good)) == _prepare(env, declaration)
    bad = SimpleNamespace(version=source.version,
                          strategy=replace(source.strategy, description="different"))
    for authority in (Authority(DurableAuthorityError("pending")), Authority(bad)):
        with pytest.raises(AuthoredRevisionResolutionError):
            _prepare(env, declaration, authority)
    assert env.conn.total_changes == before
    assert files == {p.relative_to(env.artifact_root): p.read_bytes()
                     for p in env.artifact_root.rglob("*") if p.is_file()}
    env.conn.close()
