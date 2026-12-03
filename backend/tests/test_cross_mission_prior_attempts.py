"""Public cross-mission prior lookup against isolated on-disk databases."""

import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from backend.tests.test_flow_authoring import _design, _make_campaign

from rtb.flow.authoring import AuthoringWorkspace, check_prior_attempts
from rtb.flow.fingerprint import strategy_fingerprint
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.storage import db
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository


def test_other_mission_measurement_is_reported_without_mutating_sources(tmp_path: Path):
    current_path = tmp_path / "current.db"
    other_path = tmp_path / "other.db"
    current = db.connect(current_path)
    other = db.connect(other_path)
    design = _design()
    campaign = _make_campaign(other)
    repository = StrategyDesignRepository(other)
    repository.draft(
        campaign_id=campaign.id, design_id="other-design", design_json=design.model_dump_json(),
        created_at_utc="2020-02-01T00:00:00Z", fingerprint=strategy_fingerprint(design),
    )
    candidate = CandidateRepository(other).create(
        campaign_id=campaign.id, candidate_id="other-candidate", params_json="{}",
        generation=1, parameter_count=1, complexity_score=1.0,
        created_at_utc="2020-02-02T00:00:00Z",
    )
    other.execute("UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,))
    other.commit()
    repository.finalize_generated(
        design_id="other-design", candidate_id=candidate.id, code_sha256="a" * 64,
        finalized_at_utc="2020-02-02T00:00:00Z",
    )
    other.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    other.commit()
    other.close()
    duplicate = tmp_path / "duplicate.db"
    shutil.copyfile(other_path, duplicate)
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "other", "label": "Other", "database": "other.db"},
        {"id": "duplicate", "label": "Duplicate", "database": "duplicate.db"},
    ], "discovery_roots": []}), encoding="utf-8")
    before = (other_path.read_bytes(), other_path.stat().st_mtime_ns)
    workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
    result = check_prior_attempts(
        workspace, design=design, sources_path=registry, repo_root=tmp_path
    )
    assert result["family_memory"]["measured_count"] == 0
    assert result["cross_source"]["total_measured_count"] == 2
    assert result["cross_source"]["matches"][0]["path"] == str(other_path.resolve())
    assert result["cross_source"]["sources_checked"] == 2
    assert len(result["cross_source"]["matches"]) == 2
    copy_current = db.connect(duplicate)
    try:
        copy_workspace = AuthoringWorkspace(copy_current, tmp_path, DEFAULT_KERNEL_ROOT)
        copy_result = check_prior_attempts(
            copy_workspace, design=design, sources_path=registry, repo_root=tmp_path
        )
        assert copy_result["family_memory"]["measured_count"] == 1
        assert copy_result["cross_source"]["total_measured_count"] == 1
        assert copy_result["cross_source"]["matches"][0]["path"] == str(other_path.resolve())
    finally:
        copy_current.close()
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [{"id": "api", "label": "Operational", "database": "api"}],
        "discovery_roots": [],
    }), encoding="utf-8")
    api_cross = check_prior_attempts(
        workspace, design=design, sources_path=registry, repo_root=tmp_path,
        operational_db_path=other_path,
    )["cross_source"]
    assert api_cross["total_measured_count"] == 1
    assert api_cross["sources_checked"] == 1
    assert not api_cross["unverified_sources"]
    assert (other_path.read_bytes(), other_path.stat().st_mtime_ns) == before
    assert not Path(str(other_path) + "-wal").exists()
    assert not Path(str(other_path) + "-shm").exists()
    current.close()


def test_live_wal_snapshot_does_not_change_original_files(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    source_path = tmp_path / "other.db"
    source = db.connect(source_path)
    campaign = _make_campaign(source)
    source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    design = _design()
    repository = StrategyDesignRepository(source)
    repository.draft(
        campaign_id=campaign.id, design_id="wal-design", design_json=design.model_dump_json(),
        created_at_utc="2020-02-01T00:00:00Z", fingerprint=strategy_fingerprint(design),
    )
    candidate = CandidateRepository(source).create(
        campaign_id=campaign.id, candidate_id="wal-candidate", params_json="{}",
        generation=1, parameter_count=1, complexity_score=1.0,
        created_at_utc="2020-02-02T00:00:00Z",
    )
    source.execute("UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,))
    source.commit()
    repository.finalize_generated(
        design_id="wal-design", candidate_id=candidate.id, code_sha256="a" * 64,
        finalized_at_utc="2020-02-02T00:00:00Z",
    )
    source.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    source.commit()
    wal = Path(str(source_path) + "-wal")
    assert wal.exists()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [{"id": "other", "label": "Other", "database": "other.db"}],
        "discovery_roots": [],
    }), encoding="utf-8")
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns)
              for path in tmp_path.iterdir() if path.is_file()}
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["sources_checked"] == 1
        assert cross["total_measured_count"] == 1
        assert cross["unverified_sources"] == []
        assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                for path in tmp_path.iterdir() if path.is_file()} == before
    finally:
        source.close()
        current.close()


def test_duplicate_registry_members_are_unverified(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    registry = tmp_path / "sources.json"
    registry.write_text(
        '{"schema_version":2,"sources":[{"id":"lost","label":"Lost",'
        '"database":"lost.db"}],"sources":[],"discovery_roots":[]}', encoding="utf-8"
    )
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["unverified_sources"]
    finally:
        current.close()


def test_registry_is_read_once(tmp_path: Path, monkeypatch):
    current = db.connect(tmp_path / "current.db")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2, "sources": [], "discovery_roots": [],
    }), encoding="utf-8")
    original_read = Path.read_bytes
    reads = []

    def counted_read(path, *args, **kwargs):
        if path == registry:
            reads.append(path)
            if len(reads) > 1:
                raise AssertionError("registry reloaded")
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", counted_read)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["unverified_sources"] == [{
            "path": str(registry), "reason": "no sources checked",
        }]
        assert len(reads) == 1
    finally:
        current.close()


def test_wal_stat_access_failure_is_unverified(tmp_path: Path, monkeypatch):
    current = db.connect(tmp_path / "current.db")
    other = db.connect(tmp_path / "other.db")
    other.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [{"id": "other", "label": "Other", "database": "other.db"}],
        "discovery_roots": [],
    }), encoding="utf-8")
    original_stat = Path.stat

    def denied_stat(path, *args, **kwargs):
        if path.name == "other.db-wal":
            raise PermissionError("WAL metadata denied")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", denied_stat)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["sources_checked"] == 0
        assert cross["unverified_sources"]
    finally:
        current.close()


def test_api_entry_uses_operational_database_not_current(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    operational = db.connect(tmp_path / "operational.db")
    operational.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [{"id": "api", "label": "Operational", "database": "api"}],
        "discovery_roots": [],
    }), encoding="utf-8")
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path,
            operational_db_path=tmp_path / "operational.db",
        )["cross_source"]
        assert cross["sources_checked"] == 1
        assert not cross["unverified_sources"]
        unknown = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path,
        )["cross_source"]
        assert unknown["unverified_sources"]
    finally:
        current.close()


def test_invalid_discovery_root_is_unverified(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2, "sources": [],
        "discovery_roots": [{"root": "bad\u0000root", "database": "research.db"}],
    }), encoding="utf-8")
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path,
        )["cross_source"]
        assert cross["unverified_sources"]
    finally:
        current.close()


def test_missing_discovery_root_is_unverified(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2, "sources": [],
        "discovery_roots": [{"root": "missing", "database": "research.db"}],
    }), encoding="utf-8")
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path,
        )["cross_source"]
        assert cross["unverified_sources"] == [{
            "path": str((tmp_path / "missing").resolve()), "reason": "discovery root missing",
        }]
    finally:
        current.close()


def test_dangling_wal_symlink_is_rejected(tmp_path: Path, monkeypatch):
    current = db.connect(tmp_path / "current.db")
    other = db.connect(tmp_path / "other.db")
    other.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "other", "label": "Other", "database": "other.db"}], "discovery_roots": []}))
    original = Path.is_symlink
    monkeypatch.setattr(
        Path, "is_symlink", lambda path: path.name == "other.db-wal" or original(path)
    )
    try:
        cross = check_prior_attempts(AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT),
            design=_design(), sources_path=registry, repo_root=tmp_path)["cross_source"]
        assert "WAL sidecar" in cross["unverified_sources"][0]["reason"]
    finally:
        current.close()


@pytest.mark.parametrize("statement", ["PRAGMA query_only=ON", "BEGIN"])
def test_snapshot_setup_exception_has_type(tmp_path: Path, monkeypatch, statement):
    import rtb.flow.prior_sources as sources

    current = db.connect(tmp_path / "current.db")
    other = db.connect(tmp_path / "other.db")
    other.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "other", "label": "Other", "database": "other.db"}], "discovery_roots": []}))
    original = sources.sqlite3.connect

    class BrokenConnection:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql):
            if sql == statement:
                raise sqlite3.OperationalError("setup failed")
            return self.conn.execute(sql)

        def close(self):
            self.conn.close()

    monkeypatch.setattr(
        sources.sqlite3, "connect", lambda *a, **kw: BrokenConnection(original(*a, **kw))
    )
    try:
        cross = check_prior_attempts(AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT),
            design=_design(), sources_path=registry, repo_root=tmp_path)["cross_source"]
        assert "OperationalError" in cross["unverified_sources"][0]["reason"]
    finally:
        current.close()


def test_escaping_wal_is_unverified(tmp_path: Path, monkeypatch):
    current = db.connect(tmp_path / "current.db")
    source = db.connect(tmp_path / "other.db")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "other", "label": "Other", "database": "other.db"}], "discovery_roots": []}))
    wal = tmp_path / "other.db-wal"
    original_resolve = Path.resolve

    def escaping(path, *args, **kwargs):
        if path == wal:
            return tmp_path.parent / "outside-wal"
        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", escaping)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(workspace, design=_design(), sources_path=registry,
                                     repo_root=tmp_path)["cross_source"]
        assert cross["unverified_sources"]
        assert cross["sources_checked"] == 0
    finally:
        source.close()
        current.close()


def test_rollback_journal_is_unverified(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    source = db.connect(tmp_path / "other.db")
    source.close()
    (tmp_path / "other.db-journal").write_bytes(b"journal")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "other", "label": "Other", "database": "other.db"}], "discovery_roots": []}))
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(workspace, design=_design(), sources_path=registry,
                                     repo_root=tmp_path)["cross_source"]
        assert cross["unverified_sources"][0]["reason"] == "rollback journal present"
        assert cross["sources_checked"] == 0
    finally:
        current.close()


def test_registry_requires_explicit_repo_root(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        with pytest.raises(ValueError, match="repo_root"):
            check_prior_attempts(
                workspace, design=_design(), sources_path=tmp_path / "sources.json"
            )
    finally:
        current.close()


def test_snapshot_query_exception_is_unverified(tmp_path: Path, monkeypatch):
    import rtb.flow.prior_sources as sources

    current = db.connect(tmp_path / "current.db")
    other = db.connect(tmp_path / "other.db")
    other.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "other", "label": "Other", "database": "other.db"}], "discovery_roots": []}))

    # The current lookup uses this same repository, so fail only for the snapshot.
    original = sources.StrategyDesignRepository.prior_attempts_for

    def fail_only_snapshot(repo, fingerprint):
        if repo._conn is current:
            return original(repo, fingerprint)
        raise KeyError("bad snapshot row")

    monkeypatch.setattr(sources.StrategyDesignRepository, "prior_attempts_for", fail_only_snapshot)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(workspace, design=_design(), sources_path=registry,
                                     repo_root=tmp_path)["cross_source"]
        assert "KeyError" in cross["unverified_sources"][0]["reason"]
    finally:
        current.close()


def test_discovery_stat_error_is_unverified(tmp_path: Path, monkeypatch):
    current = db.connect(tmp_path / "current.db")
    root = tmp_path / "missions"
    root.mkdir()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2, "sources": [],
        "discovery_roots": [{"root": "missions", "database": "research.db"}],
    }), encoding="utf-8")
    original_stat = Path.stat

    def denied_stat(path, *args, **kwargs):
        if path == root:
            raise PermissionError("discovery denied")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", denied_stat)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path,
        )["cross_source"]
        assert cross["unverified_sources"]
    finally:
        current.close()


def test_discovery_iteration_error_is_unverified(tmp_path: Path, monkeypatch):
    current = db.connect(tmp_path / "current.db")
    root = tmp_path / "missions"
    root.mkdir()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2, "sources": [],
        "discovery_roots": [{"root": "missions", "database": "research.db"}],
    }), encoding="utf-8")
    original_iterdir = Path.iterdir

    def denied_iterdir(path):
        if path == root:
            raise PermissionError("iteration denied")
        return original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", denied_iterdir)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path,
        )["cross_source"]
        assert cross["unverified_sources"]
    finally:
        current.close()


def test_absent_registry_reports_unconfigured(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        result = check_prior_attempts(
            workspace, design=_design(), sources_path=tmp_path / "absent.json", repo_root=tmp_path
        )
        assert result["cross_source"] == {"configured": False}
        assert result["family_memory"]["measured_count"] == 0
    finally:
        current.close()


def test_unstable_snapshot_is_unverified_after_three_attempts(tmp_path: Path, monkeypatch):
    import rtb.flow.prior_sources as sources

    current = db.connect(tmp_path / "current.db")
    other = db.connect(tmp_path / "other.db")
    other.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [{"id": "other", "label": "Other", "database": "other.db"}],
        "discovery_roots": [],
    }), encoding="utf-8")
    calls = []

    def changing_digest(path):
        calls.append(path)
        return str(len(calls)).encode()

    monkeypatch.setattr(sources, "_digest", changing_digest)
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["total_measured_count"] == 0
        assert cross["sources_checked"] == 0
        assert cross["unverified_sources"] == [{
            "path": str((tmp_path / "other.db").resolve()), "reason": "unstable snapshot",
        }]
        assert len(calls) == 9
    finally:
        current.close()


def test_old_schema_and_missing_file_are_unverified(tmp_path: Path):
    current = db.connect(tmp_path / "current.db")
    old = tmp_path / "old.db"
    with sqlite3.connect(old) as old_conn:
        old_conn.execute("CREATE TABLE legacy (id INTEGER)")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [
            {"id": "old", "label": "Old", "database": "old.db"},
            {"id": "missing", "label": "Missing", "database": "missing.db"},
        ], "discovery_roots": [],
    }), encoding="utf-8")
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["total_measured_count"] == 0
        assert cross["sources_checked"] == 0
        assert {entry["path"] for entry in cross["unverified_sources"]} == {
            str(old.resolve()), str((tmp_path / "missing.db").resolve()),
        }
        assert not (tmp_path / "missing.db").exists()
    finally:
        current.close()


def test_current_excluded_discovery_deduplicated_and_bad_source_unverified(tmp_path: Path):
    current_path = tmp_path / "current.db"
    current = db.connect(current_path)
    root = tmp_path / "missions"
    folder = root / "one"
    folder.mkdir(parents=True)
    old = folder / "research.db"
    old.write_bytes(b"not a database")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [
            {"id": "current", "label": "Current", "database": "current.db"},
            {"id": "old", "label": "Old", "database": "missions/one/research.db"},
        ],
        "discovery_roots": [{"root": "missions", "database": "research.db"}],
    }), encoding="utf-8")
    before = old.read_bytes(), old.stat().st_mtime_ns
    try:
        workspace = AuthoringWorkspace(current, tmp_path, DEFAULT_KERNEL_ROOT)
        cross = check_prior_attempts(
            workspace, design=_design(), sources_path=registry, repo_root=tmp_path
        )["cross_source"]
        assert cross["sources_checked"] == 0
        assert cross["total_measured_count"] == 0
        assert len(cross["unverified_sources"]) == 1
        assert cross["unverified_sources"][0]["path"] == str(old.resolve())
        assert (old.read_bytes(), old.stat().st_mtime_ns) == before
        assert not Path(str(old) + "-wal").exists()
        assert not Path(str(old) + "-shm").exists()
    finally:
        current.close()
