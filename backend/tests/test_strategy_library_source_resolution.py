"""Verified source resolution and the read-only durable preview (T4b2a).

A new RUN must be able to preview reuse of an original library version without
regenerating it and without its old RUN database. The preview resolves ONE
verified source: the local records when this database holds the version's own
native history, otherwise the program-owned durable authority's default load.
Preview stays read-only and never admits a pending, forged or unpinned source.

Every origin, target, library root and signing key here is SYNTHETIC and lives
under pytest's temporary directory. The origin is never deleted: after its
version is retained it is closed and any attempt to reach it is refused.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

import rtb.storage.evidence as evidence_module
import rtb.strategy_library.catalogue_origins as catalogue_origins
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.storage import db
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.storage.strategy_library import StrategyLibrary, StrategyLibraryArtifactStore
from rtb.strategy_library.authority import DurableVersionAuthority, RequiredOriginRow
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewNotFoundError,
    StrategyLibraryPreviewRefusedError,
    StrategyLibraryPreviewService,
    StrategyReuseRequest,
)
from rtb.strategy_library.source_resolution import ResolvedVersionSource
from tests import test_strategy_library_preview as pv
from tests import test_strategy_library_publication as pub

_KEY = b"t4b2a-synthetic-evidence-authority-key-01"
_DESIGN = "design-lib-pub-01"


@pytest.fixture(autouse=True)
def _no_real_local_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy signer must never read or create a real per-user key here."""
    monkeypatch.setattr(evidence_module, "_local_authority_path",
                        lambda: tmp_path / "isolated-local-authority" / "authority.json")


def _root(tmp_path: Path) -> Path:
    return tmp_path / "library-artifacts"


def _durable(tmp_path: Path, key: bytes = _KEY) -> DurableVersionAuthority:
    return DurableVersionAuthority(_root(tmp_path), authority=HmacEvidenceAuthority(key))


def _preview_service(conn, tmp_path: Path, durable=None) -> StrategyLibraryPreviewService:
    return StrategyLibraryPreviewService(
        conn, artifact_root=_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=durable)


def _retained_origin(tmp_path: Path, *, smoke_passed: bool = True):
    """A real native chain published, smoke-checked and durably retained, then closed."""
    origin = db.connect(tmp_path / "origin.db")
    service, result, _smoke = pub._published_with_native_smoke(origin, tmp_path)
    if not smoke_passed:
        pub._native_smoke_run(
            origin, tmp_path, service=service, design_id=_DESIGN,
            smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
            now_fn=pub._advancing_clock(start_second=900))
    _durable(tmp_path).retain(origin, version_id=result.version_id,
                              workspace_root=pub._workspace_root(tmp_path),
                              kernel_root=DEFAULT_KERNEL_ROOT)
    return origin, result


def _target(tmp_path: Path) -> sqlite3.Connection:
    """A fresh isolated RUN database with its OWN execution profile."""
    target = db.connect(tmp_path / "target.db")
    pv._store_profile(target)
    return target


def _request(result, profile_id: int = 1, **overrides) -> StrategyReuseRequest:
    base = {
        "version_id": result.version_id,
        "expected_manifest_sha256": result.manifest_sha256,
        "symbol": "EURUSD", "timeframe": "M15", "profile_id": profile_id,
        "direction": "LONG", "requested_capital": 10_000.0,
        "requested_inputs": {"FastPeriod": 10},
        "evaluation_windows": pv._PROFILE_WINDOWS,
    }
    base.update(overrides)
    return StrategyReuseRequest(**base)


def _hashes(tmp_path: Path) -> dict[str, str]:
    """Every byte a preview could touch: the target database and the library root."""
    paths = [path for path in tmp_path.glob("target.db*") if not path.name.endswith("-shm")]
    paths += [path for path in _root(tmp_path).rglob("*") if path.is_file()]
    return {path.relative_to(tmp_path).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths}


def _statuses(preview) -> dict[str, str]:
    return {criterion.name: criterion.status for criterion in preview.criteria}


@pytest.fixture
def unreachable_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any attempt to open a registered origin database fails loudly."""

    def refuse(*_args, **_kwargs):
        raise AssertionError("the durable preview must never open an origin database")

    monkeypatch.setattr(catalogue_origins, "open_origin", refuse)
    monkeypatch.setattr(catalogue_origins, "resolve_origin", refuse)


# --------------------------------------------------------------------------
# a durable-only version previews from its verified durable source
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
class TestDurablePreview:
    def test_the_version_scoped_criteria_read_exactly_like_the_origin(
        self, tmp_path: Path
    ) -> None:
        origin, result = _retained_origin(tmp_path)
        pv._store_profile(origin)
        local = _preview_service(origin, tmp_path).preview_reuse(_request(result))
        origin.close()  # the origin is now unavailable to the target RUN
        target = _target(tmp_path)

        durable = _preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(
            _request(result))

        assert durable.qualification == local.qualification
        assert durable.qualified is True
        version_scoped = ("selection", "source_integrity", "kernel_dependencies",
                          "supported_inputs", "timeframe", "direction", "profile",
                          "capital", "volume_prerequisites")
        for name in version_scoped:
            assert (_statuses(durable)[name], _criterion(durable, name).evidence) == (
                _statuses(local)[name], _criterion(local, name).evidence), name

    def test_the_resolved_source_is_typed_and_durable(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = _target(tmp_path)
        source = _preview_service(target, tmp_path, _durable(tmp_path)).resolve_source(
            result.version_id)
        assert isinstance(source, ResolvedVersionSource)
        assert source.origin == "durable" and source.durable_sequence == 1
        assert source.version.manifest_sha256 == result.manifest_sha256
        assert source.original_design_json is not None and source.evidence

    def test_a_new_market_and_range_resolve_the_source_and_measure_the_target(
        self, tmp_path: Path
    ) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = db.connect(tmp_path / "target.db")
        profile_id, _ = pv._store_profile(target, symbol="AUDCAD")

        preview = _preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(
            _request(result, profile_id=profile_id, symbol="AUDCAD"))

        statuses = _statuses(preview)
        assert statuses["selection"] == statuses["source_integrity"] == "compatible"
        assert _criterion(preview, "profile").evidence.get("profile_id") == profile_id

    def test_the_original_designs_pinned_lot_drives_the_volume_check(
        self, tmp_path: Path
    ) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = _target(tmp_path)

        preview = _preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(
            _request(result))

        volume = _criterion(preview, "volume_prerequisites")
        assert volume.status == "compatible" and "pinned_lot_inputs" in volume.evidence

    def test_the_authored_currency_is_never_read_from_a_target_campaign(
        self, tmp_path: Path
    ) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = _target(tmp_path)

        preview = _preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(
            _request(result))

        risk = _criterion(preview, "risk_currency")
        assert risk.status == "unknown"
        assert "durable" in risk.reason
        assert preview.executable is False

    def test_a_preview_writes_nothing(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = _target(tmp_path)
        target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = _hashes(tmp_path)

        _preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(_request(result))

        assert _hashes(tmp_path) == before
        assert target.execute("SELECT COUNT(*) FROM strategy_library_versions").fetchone()[0] == 0


# --------------------------------------------------------------------------
# admission refusals: nothing durable that is unproven can become executable
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
class TestDurableRefusals:
    def _refused(self, tmp_path: Path, target, request, durable=None) -> None:
        before = _hashes(tmp_path)
        with pytest.raises(StrategyLibraryPreviewRefusedError):
            _preview_service(target, tmp_path, durable or _durable(tmp_path)).preview_reuse(
                request)
        assert _hashes(tmp_path) == before

    def test_a_pending_intent_refuses(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        _durable(tmp_path).begin_intent(
            version_id=result.version_id, intent_key="claim-never-retained",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),))
        self._refused(tmp_path, _target(tmp_path), _request(result))

    def test_a_tampered_commit_refuses(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        commit = next((_root(tmp_path) / "authority-commits").glob("*.00000001.json"))
        commit.write_bytes(commit.read_bytes().replace(b'"sequence":1', b'"sequence":2', 1))
        self._refused(tmp_path, _target(tmp_path), _request(result))

    def test_another_signer_refuses(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        self._refused(tmp_path, _target(tmp_path), _request(result),
                      durable=_durable(tmp_path, key=b"f" * 40))

    def test_a_missing_source_blob_refuses_without_another_root(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        blob = _root(tmp_path) / "sources" / result.authored_source_sha256
        blob.rename(blob.with_name(blob.name + ".aside"))
        self._refused(tmp_path, _target(tmp_path), _request(result))

    def test_a_local_catalog_row_that_disagrees_refuses(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = _target(tmp_path)
        view = _durable(tmp_path).load(result.version_id)
        library = StrategyLibrary(target, artifacts=StrategyLibraryArtifactStore(_root(tmp_path)))
        library.repository.register_strategy(
            library_strategy_id=view.strategy.library_strategy_id, name="a different name",
            description=view.strategy.description, created_at_utc=view.strategy.created_at_utc)
        self._refused(tmp_path, target, _request(result))

    @pytest.mark.parametrize("pin", [None, "0" * 64])
    def test_a_missing_or_wrong_pin_is_never_executable(self, tmp_path: Path, pin) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        target = _target(tmp_path)
        preview = _preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(
            _request(result, expected_manifest_sha256=pin))
        assert _statuses(preview)["selection"] in {"unknown", "incompatible"}
        assert preview.executable is False

    def test_a_latest_failed_smoke_stays_unqualified(self, tmp_path: Path) -> None:
        origin, result = _retained_origin(tmp_path, smoke_passed=False)
        origin.close()
        preview = _preview_service(_target(tmp_path), tmp_path, _durable(tmp_path)).preview_reuse(
            _request(result))
        assert preview.qualified is False and preview.executable is False

    def test_without_an_authority_a_durable_only_version_is_not_found(
        self, tmp_path: Path
    ) -> None:
        origin, result = _retained_origin(tmp_path)
        origin.close()
        with pytest.raises(StrategyLibraryPreviewNotFoundError):
            _preview_service(_target(tmp_path), tmp_path).preview_reuse(_request(result))


# --------------------------------------------------------------------------
# local history keeps today's behavior, with or without an authority
# --------------------------------------------------------------------------


class TestLocalCompatibility:
    @pytest.mark.parametrize("checks", [None, {"compile": "passed"}, {
        "compile": "passed", "static": "passed", "smoke": "passed", "semantic": "passed"}])
    def test_a_local_version_previews_exactly_as_before(
        self, tmp_path: Path, checks
    ) -> None:
        env = pv._build_env(tmp_path, checks=checks)
        request = pv._request(env)
        plain = env.service().preview_reuse(request)
        with_authority = StrategyLibraryPreviewService(
            env.conn, artifact_root=env.service().artifact_root,
            kernel_root=env.service().kernel_root, durable_authority=_durable(tmp_path))

        assert with_authority.preview_reuse(request).to_document() == plain.to_document()
        assert with_authority.get_version(env.version_id) == env.service().get_version(
            env.version_id)
        assert with_authority.list_library() == env.service().list_library()


# --------------------------------------------------------------------------
# independent-verifier regression (T4b2a B1): one source is one snapshot
# --------------------------------------------------------------------------


def test_a_local_source_is_one_snapshot_under_a_concurrent_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refresh committed by another connection mid-resolution never splits the view."""
    env = pv._build_env(tmp_path, checks={"compile": "passed", "static": "passed"})
    service = env.service()
    original = service._publication.list_technical_evidence
    writer = db.connect(tmp_path / "research.db")
    appended = False

    def read_then_append(version_id):
        nonlocal appended
        rows = original(version_id)
        if not appended:
            appended = True
            pv._record_checks(
                writer, version_id, states={"compile": "failed", "static": "passed"},
                declared_directions=pv._DECLARED_DIRECTIONS, evidence_id="concurrent-refresh")
        return rows

    monkeypatch.setattr(service._publication, "list_technical_evidence", read_then_append)
    try:
        source = service.resolve_source(env.version_id)
        latest = [row for row in source.evidence if row.check_kind == "compile"][-1]
        assert source.qualification.state_of("compile") == latest.state
        assert not env.conn.in_transaction  # the read snapshot is closed, nothing written
    finally:
        writer.close()


def test_a_caller_transaction_is_read_in_place_and_left_open(tmp_path: Path) -> None:
    env = pv._build_env(tmp_path, checks={"compile": "passed"})
    service = env.service()
    env.conn.execute("BEGIN")

    service.resolve_source(env.version_id)

    assert env.conn.in_transaction  # neither committed nor rolled back
    env.conn.execute("ROLLBACK")


def _criterion(preview, name: str):
    return next(criterion for criterion in preview.criteria if criterion.name == name)
