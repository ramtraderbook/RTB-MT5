"""Durable program-owned version authority (T4a).

A published library version must outlive the mission database that minted it.
`DurableVersionAuthority` keeps one immutable, signed version identity (the
verbatim strategy and version rows, the provenance document re-derived from the
live origin and the original design) and an append-only chain of complete,
signed evidence snapshots (technical evidence, native smoke rows, semantic
attestation). A later native observation appends a new snapshot without
touching earlier bytes; a load rebuilds the qualification with the origin's own
readers and never needs the origin again.

Every origin, workspace, version and signing key here is SYNTHETIC and lives
under pytest's temporary directory. No production key, library root or origin is
touched, and nothing is deleted: an "unavailable" origin is a closed handle or
an unknown locator.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from pathlib import Path

import pytest

import rtb.strategy_library.authority as authority_module
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.storage import db
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import DurableAuthorityError, DurableVersionAuthority
from rtb.strategy_library.origins import register_origin
from rtb.strategy_library.service import SmokeEvidenceClaim
from tests import test_strategy_library_publication as pub

_KEY = b"t4a-synthetic-evidence-authority-key-0001"


def _signer() -> HmacEvidenceAuthority:
    return HmacEvidenceAuthority(_KEY)


def _library_root(tmp_path: Path) -> Path:
    return tmp_path / "library-artifacts"


def _authority(tmp_path: Path, signer=None) -> DurableVersionAuthority:
    return DurableVersionAuthority(_library_root(tmp_path), authority=signer or _signer())


def _retain(tmp_path: Path, conn: sqlite3.Connection, version_id: str, signer=None):
    return _authority(tmp_path, signer).retain(
        conn, version_id=version_id, workspace_root=pub._workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT,
    )


def _stored(tmp_path: Path) -> dict[str, str]:
    """Every authority file by relative path, with its digest."""
    root = _library_root(tmp_path)
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for directory in ("authority-objects", "authority-commits")
        if (root / directory).exists()
        for path in (root / directory).iterdir()
        if path.is_file()
    }


def _immutable(stored: dict[str, str], names=None) -> dict[str, str]:
    """Every authority file present in `names` (head records are added per commit)."""
    keys = stored if names is None else names
    return {name: stored[name] for name in keys if ".head." not in name}


def _origin(tmp_path: Path, *, with_smoke: bool):
    conn = db.connect(tmp_path / "origin.db")
    if with_smoke:
        service, result, _smoke = pub._published_with_native_smoke(conn, tmp_path)
    else:
        service, result = pub._published(conn, tmp_path)
    assert result.version_id is not None
    return conn, service, result.version_id


def _smoke(conn, tmp_path, service, *, passed: bool = True, clock=None):
    def smoke_fn(_ex5, _inputs):
        return SmokeReport(passed=passed, trades=5 if passed else 0)

    pub._native_smoke_run(
        conn, tmp_path, service=service, design_id="design-lib-pub-01", smoke_fn=smoke_fn,
        now_fn=clock or pub._advancing_clock(start_second=100),
    )


def _state(view_or_qualification, kind: str = "smoke") -> str:
    qualification = getattr(view_or_qualification, "qualification", view_or_qualification)
    return qualification.state_of(kind)


# --------------------------------------------------------------------------
# append-only evidence over an immutable identity
# --------------------------------------------------------------------------


class TestAppendOnlyEvidence:
    def test_a_later_native_smoke_appends_without_changing_committed_bytes(
        self, tmp_path: Path
    ) -> None:
        conn, service, version_id = _origin(tmp_path, with_smoke=False)
        first = _retain(tmp_path, conn, version_id)
        before = _stored(tmp_path)
        view = _authority(tmp_path).load(version_id)
        assert first.created and first.sequence == 1
        assert view.qualification == service.qualification_for_version(version_id)
        assert _state(view) != "passed"

        _smoke(conn, tmp_path, service)
        assert _state(service.qualification_for_version(version_id)) == "passed"
        second = _retain(tmp_path, conn, version_id)
        after = _stored(tmp_path)

        assert second.created and second.sequence == 2
        assert _immutable(after, before) == _immutable(before)  # nothing rewritten
        assert set(after) > set(before)
        view = _authority(tmp_path).load(version_id)
        assert view.sequence == 2
        assert view.qualification == service.qualification_for_version(version_id)
        assert _state(view) == "passed"

    def test_an_equal_replay_creates_nothing(self, tmp_path: Path) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        _retain(tmp_path, conn, version_id)
        before = _stored(tmp_path)

        replay = _retain(tmp_path, conn, version_id)

        assert replay.created is False and replay.sequence == 1
        assert _stored(tmp_path) == before

    def test_the_identity_keeps_the_original_rows_and_provenance(self, tmp_path: Path) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        _retain(tmp_path, conn, version_id)

        view = _authority(tmp_path).load(version_id)

        row = conn.execute(
            "SELECT library_strategy_id, registration_request_id, manifest_json, "
            "manifest_sha256, provenance_sha256 FROM strategy_library_versions "
            "WHERE version_id = ?", (version_id,)).fetchone()
        assert (view.version.library_strategy_id, view.version.registration_request_id,
                view.version.manifest_json, view.version.manifest_sha256,
                view.version.provenance_sha256) == tuple(row)
        assert hashlib.sha256(
            authority_module._canonical(view.provenance_document).encode()
        ).hexdigest() == row[4]
        design = conn.execute(
            "SELECT design_json FROM strategy_designs WHERE design_id = ?",
            ("design-lib-pub-01",)).fetchone()[0]
        assert view.design_json == design


# --------------------------------------------------------------------------
# the origin is no longer needed once committed
# --------------------------------------------------------------------------


class TestWithoutTheOrigin:
    def test_a_qualified_state_still_verifies_with_the_origin_closed(
        self, tmp_path: Path
    ) -> None:
        conn, service, version_id = _origin(tmp_path, with_smoke=True)
        _retain(tmp_path, conn, version_id)
        expected = service.qualification_for_version(version_id)
        conn.close()

        view = _authority(tmp_path).load(version_id)

        assert view.qualification == expected
        assert _state(view) == "passed"

    def test_without_a_captured_passing_smoke_it_stays_unqualified(
        self, tmp_path: Path
    ) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=False)
        _retain(tmp_path, conn, version_id)
        conn.close()

        view = _authority(tmp_path).load(version_id)

        assert _state(view) != "passed"
        assert view.qualification.qualified is False

    def test_an_unknown_origin_locator_is_refused_and_writes_nothing(
        self, tmp_path: Path
    ) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        before = _stored(tmp_path)

        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path).adopt(
                origin_key="0" * 64, version_id=version_id,
                workspace_root=pub._workspace_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT)

        assert _stored(tmp_path) == before

    def test_adoption_reads_the_origin_without_changing_it(self, tmp_path: Path) -> None:
        conn, service, version_id = _origin(tmp_path, with_smoke=True)
        registration = register_origin(conn=conn, artifact_root=_library_root(tmp_path))
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
        path = tmp_path / "origin.db"
        before = hashlib.sha256(path.read_bytes()).hexdigest()

        commit = _authority(tmp_path).adopt(
            origin_key=registration.origin_key, version_id=version_id,
            workspace_root=pub._workspace_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT)

        assert commit.created
        assert hashlib.sha256(path.read_bytes()).hexdigest() == before
        assert _state(_authority(tmp_path).load(version_id)) == "passed"


# --------------------------------------------------------------------------
# the origin's own reading: a later CLAIM or FAIL supersedes an older PASS
# --------------------------------------------------------------------------


class TestTheOriginsReadingIsReused:
    def test_a_later_failed_observation_supersedes_the_old_pass(self, tmp_path: Path) -> None:
        conn, service, version_id = _origin(tmp_path, with_smoke=True)
        _retain(tmp_path, conn, version_id)
        _smoke(conn, tmp_path, service, passed=False)
        _retain(tmp_path, conn, version_id)

        view = _authority(tmp_path).load(version_id)

        assert _state(view) == "failed"
        assert view.qualification == service.qualification_for_version(version_id)

    def test_a_claim_whose_result_never_arrived_supersedes_the_old_pass(
        self, tmp_path: Path
    ) -> None:
        conn, service, version_id = _origin(tmp_path, with_smoke=True)
        _retain(tmp_path, conn, version_id)
        sink = pub._service_sink(service, now_fn=pub._advancing_clock(start_second=200))

        def claim_only(request):
            if not isinstance(request.evidence, SmokeEvidenceClaim):
                raise RuntimeError("synthetic: the observation was never persisted")
            return sink(request)

        pub._native_smoke_run(conn, tmp_path, service=service,
                              design_id="design-lib-pub-01", sink=claim_only)
        phases = [row[0] for row in conn.execute(
            "SELECT phase FROM strategy_library_native_smoke_receipts ORDER BY id")]
        assert phases[-1] == "claimed"  # the observation was lost; only the claim persisted
        origin = service.qualification_for_version(version_id)
        assert _state(origin) != "passed"
        _retain(tmp_path, conn, version_id)

        assert _authority(tmp_path).load(version_id).qualification == origin

    def test_order_comes_from_origin_rows_not_directory_enumeration(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = _origin(tmp_path, with_smoke=True)
        _retain(tmp_path, conn, version_id)
        _smoke(conn, tmp_path, service, passed=False)
        _retain(tmp_path, conn, version_id)
        expected = _authority(tmp_path).load(version_id)
        original_listdir = os.listdir

        def shuffled(path):
            return list(reversed(sorted(original_listdir(path))))

        monkeypatch.setattr(os, "listdir", shuffled)

        assert _authority(tmp_path).load(version_id) == expected


# --------------------------------------------------------------------------
# refusals leave every stored byte unchanged
# --------------------------------------------------------------------------


def _committed(tmp_path: Path):
    conn, service, version_id = _origin(tmp_path, with_smoke=True)
    _retain(tmp_path, conn, version_id)
    return conn, service, version_id


def _one(tmp_path: Path, directory: str) -> Path:
    files = sorted(p for p in (_library_root(tmp_path) / directory).iterdir() if p.is_file())
    assert files
    return files[0]


class TestRefusals:
    @pytest.mark.parametrize("directory", ["authority-objects", "authority-commits"])
    def test_a_tampered_stored_byte_is_refused_on_load(
        self, tmp_path: Path, directory: str
    ) -> None:
        _conn, _service, version_id = _committed(tmp_path)
        for target in sorted((_library_root(tmp_path) / directory).iterdir()):
            data = target.read_bytes()
            target.write_bytes(data.replace(b'"', b"'", 1))
            with pytest.raises(DurableAuthorityError):
                _authority(tmp_path).load(version_id)
            target.write_bytes(data)
        _authority(tmp_path).load(version_id)

    def test_a_missing_referenced_object_is_refused(self, tmp_path: Path) -> None:
        _conn, _service, version_id = _committed(tmp_path)
        target = _one(tmp_path, "authority-objects")
        aside = target.with_name(target.name + ".aside")
        target.rename(aside)

        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path).load(version_id)

    def test_another_signer_cannot_verify_the_authority(self, tmp_path: Path) -> None:
        _conn, _service, version_id = _committed(tmp_path)

        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path, HmacEvidenceAuthority(b"x" * 40)).load(version_id)

    def test_a_commit_renamed_to_another_sequence_is_refused(self, tmp_path: Path) -> None:
        conn, service, version_id = _committed(tmp_path)
        _smoke(conn, tmp_path, service, passed=False)
        _retain(tmp_path, conn, version_id)
        commits = _library_root(tmp_path) / "authority-commits"
        first, second = sorted(p for p in commits.glob("*.0*.json") if ".head." not in p.name)
        second.rename(second.with_name(second.name + ".aside"))
        first_bytes = first.read_bytes()
        first.rename(second)  # sequence 1 content under the sequence 2 name
        first.write_bytes(first_bytes)

        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path).load(version_id)

    def test_a_second_origin_claiming_the_same_version_is_refused(
        self, tmp_path: Path
    ) -> None:
        _conn, _service, version_id = _committed(tmp_path)
        before = _stored(tmp_path)
        other = tmp_path / "other"
        other.mkdir()
        conn2 = db.connect(other / "origin.db")
        _service2, result2, _smoke2 = pub._published_with_native_smoke(conn2, other)
        assert result2.version_id == version_id

        with pytest.raises(DurableAuthorityError):
            DurableVersionAuthority(_library_root(tmp_path), authority=_signer()).retain(
                conn2, version_id=version_id, workspace_root=pub._workspace_root(other),
                kernel_root=DEFAULT_KERNEL_ROOT)

        assert _stored(tmp_path) == before

    def test_a_changed_committed_origin_row_is_refused(self, tmp_path: Path) -> None:
        conn, _service, version_id = _committed(tmp_path)
        before = _stored(tmp_path)
        conn.execute("DROP TRIGGER strategy_library_technical_evidence_no_update")
        conn.execute(  # test-only tampering of a write-once origin row
            "UPDATE strategy_library_technical_evidence SET recorded_at_utc = "
            "'2099-01-01T00:00:00Z' WHERE id = 1")

        with pytest.raises(DurableAuthorityError):
            _retain(tmp_path, conn, version_id)

        assert _stored(tmp_path) == before

    def test_a_missing_signer_refuses_before_any_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                            lambda **_kwargs: None)

        with pytest.raises(DurableAuthorityError):
            DurableVersionAuthority(_library_root(tmp_path)).retain(
                conn, version_id=version_id, workspace_root=pub._workspace_root(tmp_path),
                kernel_root=DEFAULT_KERNEL_ROOT)
        assert _stored(tmp_path) == {}
        _retain(tmp_path, conn, version_id)
        with pytest.raises(DurableAuthorityError):
            DurableVersionAuthority(_library_root(tmp_path)).load(version_id)

    def test_a_missing_blob_refuses_before_any_write(self, tmp_path: Path) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        source = conn.execute("SELECT source_sha256 FROM strategy_library_versions").fetchone()[0]
        blob = _library_root(tmp_path) / "sources" / source
        blob.rename(blob.with_name(blob.name + ".aside"))

        with pytest.raises(DurableAuthorityError):
            _retain(tmp_path, conn, version_id)
        assert _stored(tmp_path) == {}

    def test_a_provenance_mismatch_refuses_before_any_write(self, tmp_path: Path) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        ex5 = pub._ex5_path(tmp_path, "design-lib-pub-01", "lib-pub-01")
        ex5.write_bytes(ex5.read_bytes() + b"\x00")

        with pytest.raises(DurableAuthorityError):
            _retain(tmp_path, conn, version_id)
        assert _stored(tmp_path) == {}


# --------------------------------------------------------------------------
# commit boundary and concurrency
# --------------------------------------------------------------------------


class TestCommitBoundary:
    def test_an_interrupted_export_exposes_no_partial_state(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = _committed(tmp_path)
        _smoke(conn, tmp_path, service, passed=False)
        real = authority_module._publish_commit

        def interrupted(*_args, **_kwargs):
            raise OSError("synthetic interruption before the commit")

        monkeypatch.setattr(authority_module, "_publish_commit", interrupted)
        with pytest.raises(OSError):
            _retain(tmp_path, conn, version_id)
        view = _authority(tmp_path).load(version_id)
        assert view.sequence == 1 and _state(view) == "passed"  # previous complete state

        monkeypatch.setattr(authority_module, "_publish_commit", real)
        assert _retain(tmp_path, conn, version_id).sequence == 2
        assert _state(_authority(tmp_path).load(version_id)) == "failed"

    def test_simultaneous_identical_exports_converge(self, tmp_path: Path) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        results: list[object] = []
        errors: list[BaseException] = []

        def export() -> None:
            local = sqlite3.connect(tmp_path / "origin.db")
            try:
                results.append(_retain(tmp_path, local, version_id))
            except BaseException as exc:  # pragma: no cover - reported below
                errors.append(exc)
            finally:
                local.close()

        threads = [threading.Thread(target=export) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert not errors
        assert sorted(item.created for item in results) == [False, False, False, True]
        assert {item.sequence for item in results} == {1}

    def test_a_stale_exporter_cannot_roll_back_a_newer_commit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = _committed(tmp_path)
        stale = authority_module._origin_rows(conn, version_id)  # captured before the FAIL
        _smoke(conn, tmp_path, service, passed=False)
        _retain(tmp_path, conn, version_id)
        before = _stored(tmp_path)
        monkeypatch.setattr(authority_module, "_origin_rows", lambda *_a, **_k: stale)

        replay = _retain(tmp_path, conn, version_id)

        assert replay.created is False and replay.sequence == 2
        assert _stored(tmp_path) == before
        assert _state(_authority(tmp_path).load(version_id)) == "failed"


# --------------------------------------------------------------------------
# independent-verifier regressions (T4a B1, B2)
# --------------------------------------------------------------------------


def _tree_hashes(root: Path) -> dict[str, str]:
    # SQLite SHM lock bytes change on any read; data and WAL stay covered.
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file() and not path.name.endswith("-shm")
    }


@pytest.mark.parametrize(
    "table,column,value,digest_column",
    [
        ("technical_evidence", "detail_json", "[]", "detail_sha256"),
        ("technical_evidence", "context_json", "{}", "context_sha256"),
        ("native_semantic_attestations", "observed_at_utc", "2099-01-01T00:00:00Z", None),
        ("native_smoke_receipts", "receipt_json", "{}", "receipt_sha256"),
    ],
)
def test_a_digest_consistent_but_invalid_origin_batch_refuses_before_any_write(
    tmp_path: Path, table: str, column: str, value: str, digest_column: str | None
) -> None:
    conn, _service, version_id = _origin(tmp_path, with_smoke=True)
    full = "strategy_library_" + table
    conn.execute("DROP TRIGGER " + full + "_no_update")  # test-only origin tampering
    conn.execute("PRAGMA ignore_check_constraints=ON")
    if digest_column:
        conn.execute(f"UPDATE {full} SET {column}=?, {digest_column}=? WHERE id=1",
                     (value, hashlib.sha256(value.encode()).hexdigest()))
    else:
        conn.execute(f"UPDATE {full} SET {column}=? WHERE id=1", (value,))
    before = _tree_hashes(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _retain(tmp_path, conn, version_id)

    assert _tree_hashes(tmp_path) == before


def test_a_signer_rotation_under_the_existing_policy_keeps_the_identity(
    tmp_path: Path,
) -> None:
    from rtb.storage.evidence import _CompositeEvidenceAuthority

    conn, service, version_id = _committed(tmp_path)
    before = _stored(tmp_path)
    new = HmacEvidenceAuthority(b"n" * 32)
    rotating = _CompositeEvidenceAuthority(new, (new, _signer()))
    assert _authority(tmp_path, rotating).load(version_id).sequence == 1
    _smoke(conn, tmp_path, service, passed=False)

    commit = _retain(tmp_path, conn, version_id, rotating)

    assert commit.created and commit.sequence == 2
    view = _authority(tmp_path, rotating).load(version_id)
    assert view.qualification == service.qualification_for_version(version_id)
    assert _state(view) == "failed"
    assert _immutable(_stored(tmp_path), before) == _immutable(before)
    assert _retain(tmp_path, conn, version_id, rotating).created is False


# --------------------------------------------------------------------------
# signed head marker: a lower bound against single-file newest-commit loss (B3)
# --------------------------------------------------------------------------


def _commits_dir(tmp_path: Path) -> Path:
    return _library_root(tmp_path) / "authority-commits"


def _head_file(tmp_path: Path) -> Path:
    heads = sorted(_commits_dir(tmp_path).glob("*.head.*.json"))
    assert heads
    return heads[-1]


def _head_sequence(tmp_path: Path) -> int:
    import json

    return json.loads(_head_file(tmp_path).read_bytes())["payload"]["sequence"]


def _pass_then_fail(tmp_path: Path):
    conn, service, version_id = _committed(tmp_path)
    _smoke(conn, tmp_path, service, passed=False)
    _retain(tmp_path, conn, version_id)
    assert _state(_authority(tmp_path).load(version_id)) == "failed"
    return conn, service, version_id


class TestHeadMarker:
    def test_a_missing_newest_commit_refuses_instead_of_exposing_the_old_pass(
        self, tmp_path: Path
    ) -> None:
        _conn, _service, version_id = _pass_then_fail(tmp_path)
        newest = sorted(p for p in _commits_dir(tmp_path).glob("*.00000002.json")
                        if ".head." not in p.name)[-1]
        newest.rename(newest.with_name(newest.name + ".aside"))

        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path).load(version_id)

    def test_the_head_follows_every_commit_and_a_replay_leaves_it_unchanged(
        self, tmp_path: Path
    ) -> None:
        conn, _service, version_id = _pass_then_fail(tmp_path)
        assert _head_sequence(tmp_path) == 2
        before = _stored(tmp_path)

        assert _retain(tmp_path, conn, version_id).created is False

        assert _stored(tmp_path) == before

    def test_a_tampered_or_foreign_signed_head_refuses(self, tmp_path: Path) -> None:
        _conn, _service, version_id = _pass_then_fail(tmp_path)
        head = _head_file(tmp_path)
        data = head.read_bytes()
        head.write_bytes(data.replace(b'"sequence":2', b'"sequence":1', 1))
        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path).load(version_id)
        head.write_bytes(authority_module._envelope(  # validly signed, wrong commit
            {"kind": "rtb.library_authority_head/v1", "version_id": version_id,
             "sequence": 2, "commit_sha256": "0" * 64}, _signer()))
        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path).load(version_id)
        head.write_bytes(data)
        with pytest.raises(DurableAuthorityError):
            _authority(tmp_path, HmacEvidenceAuthority(b"y" * 40)).load(version_id)
        assert _authority(tmp_path).load(version_id).sequence == 2

    def test_a_stale_head_writer_cannot_move_the_head_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = _committed(tmp_path)
        stale = authority_module._origin_rows(conn, version_id)
        _smoke(conn, tmp_path, service, passed=False)
        _retain(tmp_path, conn, version_id)
        before = _stored(tmp_path)
        monkeypatch.setattr(authority_module, "_origin_rows", lambda *_a, **_k: stale)

        assert _retain(tmp_path, conn, version_id).sequence == 2

        assert _head_sequence(tmp_path) == 2
        assert _stored(tmp_path) == before

    def test_a_head_that_could_not_advance_never_exposes_a_hybrid_and_is_repaired(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn, service, version_id = _committed(tmp_path)
        _smoke(conn, tmp_path, service, passed=False)
        real = authority_module._publish_head

        def refused(*_args, **_kwargs):
            raise PermissionError("synthetic sharing violation on the head")

        monkeypatch.setattr(authority_module, "_publish_head", refused)
        monkeypatch.setattr(authority_module, "_HEAD_BACKOFF_SECONDS", 0)
        with pytest.raises(DurableAuthorityError):
            _retain(tmp_path, conn, version_id)
        assert _head_sequence(tmp_path) == 1
        view = _authority(tmp_path).load(version_id)  # complete newer commit, not a hybrid
        assert view.sequence == 2 and _state(view) == "failed"

        monkeypatch.setattr(authority_module, "_publish_head", real)
        assert _retain(tmp_path, conn, version_id).created is False
        assert _head_sequence(tmp_path) == 2

    def test_simultaneous_identical_exports_leave_one_head_at_the_commit(
        self, tmp_path: Path
    ) -> None:
        conn, _service, version_id = _origin(tmp_path, with_smoke=True)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        errors: list[BaseException] = []

        def export() -> None:
            local = sqlite3.connect(tmp_path / "origin.db")
            try:
                _retain(tmp_path, local, version_id)
            except BaseException as exc:  # pragma: no cover - reported below
                errors.append(exc)
            finally:
                local.close()

        threads = [threading.Thread(target=export) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert not errors
        assert _head_sequence(tmp_path) == 1
        assert _authority(tmp_path).load(version_id).sequence == 1


def test_a_paused_older_head_write_cannot_regress_the_head_under_a_newer_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Independent-verifier regression: check-then-replace raced a newer commit."""
    import json

    conn, service, version_id = _committed(tmp_path)
    _smoke(conn, tmp_path, service, passed=True)
    store_class = type(_authority(tmp_path)._commits)
    paused, resume = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def pausing(real):
        def wrapper(self, name, data):
            payload = json.loads(data)["payload"]
            if (threading.current_thread().name == "older-export"
                    and payload.get("kind") == "rtb.library_authority_head/v1"):
                paused.set()
                assert resume.wait(30)
            return real(self, name, data)
        return wrapper

    for method in ("replace_named", "publish_exclusive"):
        if hasattr(store_class, method):
            monkeypatch.setattr(store_class, method, pausing(getattr(store_class, method)))

    def older() -> None:
        local = sqlite3.connect(tmp_path / "origin.db")
        try:
            _retain(tmp_path, local, version_id)  # commits 2 (PASS), pauses on its head
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)
        finally:
            local.close()

    thread = threading.Thread(target=older, name="older-export")
    thread.start()
    assert paused.wait(30)
    _smoke(conn, tmp_path, service, passed=False)
    assert _retain(tmp_path, conn, version_id).sequence == 3  # newer FAIL and its head
    resume.set()
    thread.join(30)
    assert not errors
    newest = sorted(p for p in _commits_dir(tmp_path).glob("*.00000003.json")
                    if ".head." not in p.name)
    assert len(newest) == 1
    newest[0].rename(newest[0].with_name(newest[0].name + ".aside"))

    with pytest.raises(DurableAuthorityError):
        _authority(tmp_path).load(version_id)


# --------------------------------------------------------------------------
# T4b1a hardening: open caller transactions and failing signers
# --------------------------------------------------------------------------


def test_an_open_caller_transaction_refuses_before_any_durable_side_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn, _service, version_id = _origin(tmp_path, with_smoke=True)
    calls: list[bool] = []
    monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                        lambda **kwargs: calls.append(kwargs["required"]))
    conn.execute("CREATE TEMP TABLE caller_work (value INTEGER)")
    conn.execute("BEGIN")
    conn.execute("INSERT INTO caller_work VALUES (1)")  # the caller's own uncommitted work

    with pytest.raises(DurableAuthorityError):
        DurableVersionAuthority(_library_root(tmp_path)).retain(
            conn, version_id=version_id, workspace_root=pub._workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT)

    assert calls == []  # not even the signer was consulted
    assert _stored(tmp_path) == {}
    assert conn.in_transaction  # the caller's transaction is neither committed nor rolled back
    assert conn.execute("SELECT value FROM caller_work").fetchall() == [(1,)]
    conn.execute("ROLLBACK")
    assert _retain(tmp_path, conn, version_id).created


def test_a_signer_failure_while_signing_is_a_durable_authority_error(tmp_path: Path) -> None:
    conn, _service, version_id = _origin(tmp_path, with_smoke=True)

    class Broken:
        def sign(self, _data):
            raise OSError("synthetic signer outage")

        def verify(self, data, signature):
            return _signer().verify(data, signature)

    with pytest.raises(DurableAuthorityError) as caught:
        _retain(tmp_path, conn, version_id, Broken())

    assert isinstance(caught.value.__cause__, OSError)
    assert _stored(tmp_path) == {}
