"""Durable materialization into a fresh target RUN (T4b2b).

A version authored in one mission database must be reusable by a later RUN
whose database never authored it, without regenerating the strategy and
without the origin database. The materialization resolves ONE verified source
from the program-owned durable authority, re-measures it, installs the
version's program-owned catalog identity (strategy and version rows only,
D1=A) together with the pending-reuse marker in one transaction, and writes the
retained bytes into the target's own DRAFTED design. The target then compiles,
smokes, verifies and mints under its own context.

Every origin, target, library root, profile and signing key here is SYNTHETIC
and lives under pytest's temporary directory. Origins are closed and any attempt
to open one is refused; nothing is deleted or moved.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

import rtb.storage.evidence as evidence_module
import rtb.strategy_library.materialization as materialization_module
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import VerificationDeps
from rtb.storage import db
from rtb.storage.campaigns import CandidateRepository, ExecutionProfileRepository
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.storage.strategy_library import (
    StrategyLibraryArtifactStore,
    StrategyLibraryConflictError,
    StrategyLibraryRepository,
)
from rtb.strategy_library.authority import DurableVersionAuthority, RequiredOriginRow
from rtb.strategy_library.materialization import (
    StrategyLibraryMaterializationRefusedError,
    StrategyLibraryMaterializationService,
    StrategyMaterializationRequest,
)
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewError,
    StrategyLibraryPreviewService,
    StrategyReuseRequest,
)
from rtb.strategy_library.service import (
    StrategyLibraryPublicationService,
    verify_reuse_dispatch_provenance,
)
from tests import test_strategy_library_authored_account as aa
from tests import test_strategy_library_preview as pv
from tests import test_strategy_library_publication as pub
from tests import test_strategy_library_source_resolution as sr
from tests.test_strategy_library_source_resolution import unreachable_origins  # noqa: F401

_KEY = aa._KEY
_TARGET_CAMPAIGN = "camp_lib_target"
_TARGET_DESIGN = "design-lib-target-01"
_TARGET_STRATEGY = "lib-target-01"
_NOW = "2026-10-29T00:00:00Z"
_CANDIDATE = "cand-lib-target-01"


@pytest.fixture(autouse=True)
def _no_real_local_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy signer must never read or create a real per-user key here."""
    monkeypatch.setattr(evidence_module, "_local_authority_path",
                        lambda: tmp_path / "isolated-local-authority" / "authority.json")


@pytest.fixture(autouse=True)
def _verified_semantic_example(monkeypatch: pytest.MonkeyPatch) -> None:
    """The origin's native semantic run VERIFIED its LONG example (a qualified chain)."""
    original = pub._native_semantic_request
    monkeypatch.setattr(
        pub, "_native_semantic_request",
        lambda **kwargs: original(**{"example_verdicts": (("ex-structured", "VERIFIED"),),
                                     **kwargs}))


# --- fixtures ------------------------------------------------------------


def _durable(tmp_path: Path) -> DurableVersionAuthority:
    return DurableVersionAuthority(sr._root(tmp_path), authority=HmacEvidenceAuthority(_KEY))


def _origin(tmp_path: Path, *, bind: bool = True, retain: bool = True,
            smoke_passed: bool = True):
    """A qualified native chain, bound to a READY profile and durably retained (open)."""
    origin, result = aa._origin(tmp_path, bind=bind, smoke_passed=smoke_passed)
    if retain:
        aa._retain(_durable(tmp_path), origin, tmp_path, result)
    return origin, result


def _target_profile(conn, monkeypatch, *, symbol: str = "EURUSD",
                    currency: str = "USD"):
    """A READY target profile whose dataset period is the version's own (M15)."""
    original = pv._symbol_manifest_for
    with monkeypatch.context() as patch:
        patch.setattr(pv, "_SYMBOL", "")  # always re-declare the dataset manifest
        patch.setattr(pv, "_symbol_manifest_for",
                      lambda name: dataclasses.replace(original(name), period="M15"))
        return pv._store_profile(conn, currency=currency, symbol=symbol)


@dataclasses.dataclass
class _Target:
    conn: sqlite3.Connection
    campaign_row_id: int
    profile_id: int
    symbol: str


def _target(tmp_path: Path, monkeypatch, *, symbol: str = "EURUSD",
            bind: bool = False) -> _Target:
    """A FRESH RUN database: its own campaign, its own READY profile, a DRAFTED design.

    `bind` binds the target campaign to its own profile, as a profile-bound RUN
    is created; the mint then records the target's native generation authority.
    """
    conn = db.connect(tmp_path / "target.db")
    campaign = pub._campaign(conn, campaign_id=_TARGET_CAMPAIGN)
    profile_id, profile = _target_profile(conn, monkeypatch, symbol=symbol)
    if bind:
        ExecutionProfileRepository(conn).bind_once(
            campaign.id, profile=profile, recorded_at_utc="2020-01-01T00:00:00Z")
    conn.commit()
    design = pub._design(strategy_id=_TARGET_STRATEGY)
    design = design.model_copy(
        update={"market": design.market.model_copy(update={"symbol": symbol})})
    register_strategy_design(
        AuthoringWorkspace(conn=conn, workspace_root=pub._workspace_root(tmp_path),
                           kernel_root=DEFAULT_KERNEL_ROOT),
        design=design, design_id=_TARGET_DESIGN, campaign_id=campaign.id, created_at_utc=_NOW)
    conn.commit()
    return _Target(conn, campaign.id, profile_id, symbol)


def _service(conn, tmp_path: Path, *, durable: bool = True):
    return StrategyLibraryMaterializationService(
        conn, artifact_root=sr._root(tmp_path), workspace_root=pub._workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=_durable(tmp_path) if durable else None)


def _reuse(result, target: _Target, **overrides) -> StrategyReuseRequest:
    return sr._request(result, profile_id=target.profile_id, symbol=target.symbol,
                       direction="LONG", requested_capital=10_000.0, **overrides)


def _request(result, target: _Target, **overrides) -> StrategyMaterializationRequest:
    return StrategyMaterializationRequest(reuse=_reuse(result, target, **overrides),
                                          design_id=_TARGET_DESIGN,
                                          campaign_id=_TARGET_CAMPAIGN)


def _materialize(target: _Target, tmp_path: Path, result, *, conn=None, durable=True,
                 **overrides):
    return _service(conn or target.conn, tmp_path, durable=durable).materialize(
        _request(result, target, **overrides),
        campaign_row_id=target.campaign_row_id, now_utc=_NOW)


def _db_state(conn: sqlite3.Connection) -> dict[str, str]:
    """Every row of every table, digested: what a refusal must leave unchanged."""
    tables = [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {table: hashlib.sha256(json.dumps(
        conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall(),
        default=str).encode()).hexdigest() for table in tables}


def _files(tmp_path: Path) -> dict[str, str]:
    roots = (pub._workspace_root(tmp_path), sr._root(tmp_path))
    return {path.as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for root in roots if root.exists() for path in sorted(root.rglob("*"))
            if path.is_file()}


def _catalog(conn, version_id: str) -> tuple[object, object]:
    repository = StrategyLibraryRepository(conn, artifacts=StrategyLibraryArtifactStore(
        Path("unused-for-reads")))
    version = repository.get_version(version_id)
    strategy = None if version is None else repository.get_strategy(version.library_strategy_id)
    return strategy, version


def _non_id(record) -> dict[str, object]:
    return {field.name: getattr(record, field.name)
            for field in dataclasses.fields(record) if field.name != "id"}


def _destination(tmp_path: Path) -> Path:
    return pub._workspace_root(tmp_path) / _TARGET_DESIGN / "Experts" / f"{_TARGET_STRATEGY}.mq5"


def _blob(tmp_path: Path, result) -> bytes:
    digest = _durable(tmp_path).load(result.version_id).version.source_sha256
    return (sr._root(tmp_path) / "sources" / digest).read_bytes()


# --------------------------------------------------------------------------
# a durable-only version is materialized from its verified durable source
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
class TestDurableMaterialization:
    def test_the_verified_source_and_its_exact_catalog_identity_are_installed(
        self, tmp_path, monkeypatch
    ):
        origin, result = _origin(tmp_path)
        origin.close()  # the origin is unavailable to the target RUN
        target = _target(tmp_path, monkeypatch)
        view = _durable(tmp_path).load(result.version_id)

        outcome = _materialize(target, tmp_path, result)

        assert outcome.version_id == result.version_id
        assert _destination(tmp_path).read_bytes() == _blob(tmp_path, result)
        strategy, version = _catalog(target.conn, result.version_id)
        assert _non_id(strategy) == _non_id(view.strategy)
        assert _non_id(version) == _non_id(view.version)
        marker = target.conn.execute(
            "SELECT design_id, version_id, manifest_sha256, source_sha256 "
            "FROM strategy_library_pending_reuses").fetchall()
        assert marker == [(_TARGET_DESIGN, result.version_id, view.version.manifest_sha256,
                           view.version.source_sha256)]

    def test_no_foreign_run_history_is_copied(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch)

        _materialize(target, tmp_path, result)

        count = lambda table: target.conn.execute(  # noqa: E731
            f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        assert count("strategy_library_technical_evidence") == 0
        assert count("strategy_library_native_smoke_receipts") == 0
        assert count("strategy_library_native_semantic_attestations") == 0
        assert count("campaigns") == 1 and count("candidates") == 0
        assert [row[0] for row in target.conn.execute(
            "SELECT design_id FROM strategy_designs")] == [_TARGET_DESIGN]
        links = target.conn.execute(
            "SELECT design_id FROM strategy_library_evaluation_links").fetchall()
        assert links == [(_TARGET_DESIGN,)]

    def test_an_exact_replay_is_idempotent(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch)
        first = _materialize(target, tmp_path, result)
        state, files = _db_state(target.conn), _files(tmp_path)

        again = _materialize(target, tmp_path, result)

        assert again.to_document() == first.to_document()
        assert _db_state(target.conn) == state and _files(tmp_path) == files

    def test_a_new_market_reuses_the_logic_under_the_targets_own_criteria(
        self, tmp_path, monkeypatch
    ):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch, symbol="AUDCAD")

        outcome = _materialize(target, tmp_path, result)

        assert outcome.version_id == result.version_id
        assert _destination(tmp_path).read_bytes() == _blob(tmp_path, result)

    def test_concurrent_identical_materializations_converge(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch)
        documents, errors = [], []

        def run() -> None:
            conn = db.connect(tmp_path / "target.db")
            try:
                documents.append(_materialize(target, tmp_path, result, conn=conn).to_document())
            except BaseException as exc:  # reported below
                errors.append(exc)
            finally:
                conn.close()

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == [] and documents[0] == documents[1]
        assert target.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_versions").fetchone()[0] == 1
        assert target.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_pending_reuses").fetchone()[0] == 1


# --------------------------------------------------------------------------
# refusals happen before any write and leave the target unchanged
# --------------------------------------------------------------------------


def _snapshot(target: _Target, tmp_path: Path):
    """Rows of every table, every managed file AND the target's physical SQLite files.

    The rows are read first: reading is what settles the shared-memory file, so
    the physical bytes hashed afterwards are the state a refusal must preserve.
    """
    rows = _db_state(target.conn)
    files = _files(tmp_path)
    for suffix in ("", "-wal", "-shm"):
        path = tmp_path / f"target.db{suffix}"
        if path.exists():
            files[path.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return rows, files


def _refused(target: _Target, tmp_path: Path, result, *, errors=None, **overrides) -> None:
    before = _snapshot(target, tmp_path)
    with pytest.raises(errors or (StrategyLibraryMaterializationRefusedError,
                                  StrategyLibraryPreviewError)):
        _materialize(target, tmp_path, result, **overrides)
    assert _snapshot(target, tmp_path) == before


@pytest.mark.usefixtures("unreachable_origins")
class TestDurableRefusals:
    def test_without_a_durable_authority_the_version_is_not_found(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        _refused(_target(tmp_path, monkeypatch), tmp_path, result, durable=False)

    def test_a_pending_intent_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        _durable(tmp_path).begin_intent(
            version_id=result.version_id, intent_key="claim-never-retained",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),))
        _refused(_target(tmp_path, monkeypatch), tmp_path, result)

    def test_a_latest_failed_smoke_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path, smoke_passed=False)
        origin.close()
        _refused(_target(tmp_path, monkeypatch), tmp_path, result)

    def test_a_tampered_commit_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        commit = sr._root(tmp_path) / "authority-commits" / f"{result.version_id}.00000001.json"
        commit.write_bytes(commit.read_bytes().replace(b'"sequence":1', b'"sequence":2'))
        _refused(_target(tmp_path, monkeypatch), tmp_path, result)

    def test_no_attested_account_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path, bind=False)
        origin.close()
        _refused(_target(tmp_path, monkeypatch), tmp_path, result)

    def test_a_wrong_manifest_pin_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        _refused(_target(tmp_path, monkeypatch), tmp_path, result,
                 expected_manifest_sha256="0" * 64)

    def test_an_unsupported_input_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        _refused(_target(tmp_path, monkeypatch), tmp_path, result,
                 requested_inputs={"FastPeriod": 999})

    def test_a_qualification_lowered_after_the_preview_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        target = _target(tmp_path, monkeypatch)
        preview = StrategyLibraryPreviewService(
            target.conn, artifact_root=sr._root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
            durable_authority=_durable(tmp_path)).preview_reuse(_reuse(result, target))
        assert preview.executable is True, preview.blockers
        pub._native_smoke_run(
            origin, tmp_path, service=pub._service(origin, tmp_path), design_id=aa._DESIGN,
            smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
            now_fn=pub._advancing_clock(start_second=900))
        aa._retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        _refused(target, tmp_path, result)

    def test_a_disagreeing_target_catalog_row_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch)
        view = _durable(tmp_path).load(result.version_id)
        StrategyLibraryRepository(target.conn, artifacts=StrategyLibraryArtifactStore(
            sr._root(tmp_path))).register_strategy(
            library_strategy_id=view.strategy.library_strategy_id, name="Another name",
            description=view.strategy.description, created_at_utc=view.strategy.created_at_utc)
        _refused(target, tmp_path, result)

    def test_a_caller_transaction_refuses_before_any_mutation(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch)
        state, files = _db_state(target.conn), _files(tmp_path)
        target.conn.execute("BEGIN")
        with pytest.raises(StrategyLibraryMaterializationRefusedError):
            _materialize(target, tmp_path, result)
        assert target.conn.in_transaction
        target.conn.rollback()
        assert _db_state(target.conn) == state and _files(tmp_path) == files

    def test_a_different_file_at_the_destination_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        origin.close()
        target = _target(tmp_path, monkeypatch)
        destination = _destination(tmp_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"// authored elsewhere\n")
        _refused(target, tmp_path, result)


@pytest.mark.usefixtures("unreachable_origins")
def test_a_failed_source_write_leaves_the_resumable_commit_point(tmp_path, monkeypatch):
    """The catalog identity and marker are the write-ahead point, as for a local reuse.

    Rows are write-once, so a write that fails AFTER the committed marker leaves
    exactly that marker and the identity it needs; ordinary authoring paths
    refuse the design, and the exact same materialization resumes it.
    """
    import rtb.strategy_library.materialization as materialization_module

    origin, result = _origin(tmp_path)
    origin.close()
    target = _target(tmp_path, monkeypatch)
    files = _files(tmp_path)

    def failing(*_args, **_kwargs):
        raise OSError("synthetic: the exclusive create failed")

    with monkeypatch.context() as patch:
        patch.setattr(materialization_module, "write_project_file_exclusive", failing)
        with pytest.raises(StrategyLibraryMaterializationRefusedError):
            _materialize(target, tmp_path, result)
    assert _files(tmp_path) == files and not _destination(tmp_path).exists()
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_pending_reuses").fetchone()[0] == 1

    outcome = _materialize(target, tmp_path, result)

    assert outcome.version_id == result.version_id
    assert _destination(tmp_path).read_bytes() == _blob(tmp_path, result)


# --------------------------------------------------------------------------
# independent verifier regressions (mvt4jbcs-12-8h0x), persisted
#
# Coverage map of its 21 probes: the wrong pin, FastPeriod=999, the catalog
# `name` collision and the FAILED smoke after an earlier executable preview are
# the cases `test_a_wrong_manifest_pin_refuses`, `test_an_unsupported_input_
# refuses`, `test_a_disagreeing_target_catalog_row_refuses` and `test_a_
# qualification_lowered_after_the_preview_refuses` above (whose `_refused` now
# also hashes the physical SQLite files); the other 17 are below.
# --------------------------------------------------------------------------


def _fresh(tmp_path: Path, monkeypatch) -> tuple[_Target, object]:
    origin, result = _origin(tmp_path)
    origin.close()
    return _target(tmp_path, monkeypatch), result


@pytest.mark.usefixtures("unreachable_origins")
@pytest.mark.parametrize("overrides", [
    {"expected_manifest_sha256": None},
    {"requested_inputs": {"FastPeriod": True}},
    {"requested_inputs": {"FastPeriod": 0}},
    {"requested_inputs": {"IgnoredInput": 1}},
    {"profile_id": 999},
    {"requested_capital": 0},
    {"direction": "SHORT"},
    {"evaluation_windows": ()},
])
def test_a_malformed_or_out_of_contract_request_preserves_every_byte(
    tmp_path, monkeypatch, overrides
):
    target, result = _fresh(tmp_path, monkeypatch)
    before = _snapshot(target, tmp_path)
    with pytest.raises(StrategyLibraryPreviewError):
        request = dataclasses.replace(
            _request(result, target),
            reuse=dataclasses.replace(_reuse(result, target), **overrides))
        _service(target.conn, tmp_path).materialize(
            request, campaign_row_id=target.campaign_row_id, now_utc=_NOW)
    assert _snapshot(target, tmp_path) == before


@pytest.mark.usefixtures("unreachable_origins")
@pytest.mark.parametrize("field", ["description", "strategy_time", "request", "version_time"])
def test_every_non_key_catalog_collision_refuses_unchanged(tmp_path, monkeypatch, field):
    target, result = _fresh(tmp_path, monkeypatch)
    view = _durable(tmp_path).load(result.version_id)
    repository = _service(target.conn, tmp_path)._repository
    repository.register_strategy(
        library_strategy_id=view.strategy.library_strategy_id, name=view.strategy.name,
        description="Different" if field == "description" else view.strategy.description,
        created_at_utc=("2026-10-30T00:00:00Z" if field == "strategy_time"
                        else view.strategy.created_at_utc))
    if field in ("request", "version_time"):
        repository.register_version(
            manifest=view.version.manifest,
            registration_request_id=("other-registration" if field == "request"
                                     else view.version.registration_request_id),
            created_at_utc=("2026-10-30T00:00:00Z" if field == "version_time"
                            else view.version.created_at_utc))
    before = _snapshot(target, tmp_path)
    with pytest.raises(StrategyLibraryPreviewError):
        _materialize(target, tmp_path, result)
    assert _snapshot(target, tmp_path) == before


@pytest.mark.usefixtures("unreachable_origins")
def test_a_marker_failure_rolls_back_both_catalog_rows(tmp_path, monkeypatch):
    target, result = _fresh(tmp_path, monkeypatch)
    service = _service(target.conn, tmp_path)
    before = _snapshot(target, tmp_path)

    def fail(**_kwargs):
        assert service._repository.get_version(result.version_id) is not None  # installed...
        raise StrategyLibraryConflictError("synthetic marker collision")

    monkeypatch.setattr(service._repository, "register_pending_reuse_marker", fail)
    with pytest.raises(StrategyLibraryMaterializationRefusedError):
        service.materialize(
            _request(result, target), campaign_row_id=target.campaign_row_id, now_utc=_NOW)
    assert not target.conn.in_transaction
    assert _snapshot(target, tmp_path) == before  # ...and rolled back with the marker


@pytest.mark.usefixtures("unreachable_origins")
def test_one_source_is_judged_and_a_new_pending_proof_refuses_the_install(
    tmp_path, monkeypatch
):
    target, result = _fresh(tmp_path, monkeypatch)
    service = _service(target.conn, tmp_path)
    resolve, recheck = service._preview.resolve_source, service._recheck_source
    calls, judged = [], []

    def resolving(*args, **kwargs):
        source = resolve(*args, **kwargs)
        calls.append(source)
        if len(calls) == 1:  # an intent lands between the resolution and the install
            _durable(tmp_path).begin_intent(
                version_id=result.version_id, intent_key="between-resolve-and-verdict",
                purpose="native_smoke_claim",
                required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),))
        return source

    def checking(request, preview, source):
        assert preview.executable and source is calls[0]
        judged.append(source)
        return recheck(request, preview, source)

    monkeypatch.setattr(service._preview, "resolve_source", resolving)
    monkeypatch.setattr(service, "_recheck_source", checking)
    before_db = _db_state(target.conn)

    def workspace_bytes():
        return {path.as_posix(): path.read_bytes()
                for path in pub._workspace_root(tmp_path).rglob("*") if path.is_file()}

    before_workspace = workspace_bytes()
    with pytest.raises(StrategyLibraryPreviewError):
        service.materialize(
            _request(result, target), campaign_row_id=target.campaign_row_id, now_utc=_NOW)
    assert len(calls) == len(judged) == 1
    assert _db_state(target.conn) == before_db and workspace_bytes() == before_workspace


@pytest.mark.usefixtures("unreachable_origins")
def test_an_earlier_preview_does_not_authorize_an_interrupted_claim(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path)
    target = _target(tmp_path, monkeypatch)
    preview = StrategyLibraryPreviewService(
        target.conn, artifact_root=sr._root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=_durable(tmp_path))
    assert preview.preview_reuse(_reuse(result, target)).executable

    def interrupted(*_args):
        raise RuntimeError("synthetic interruption after native CLAIM")

    with pytest.raises(RuntimeError):
        pub._native_smoke_run(
            origin, tmp_path, service=pub._service(origin, tmp_path), design_id=aa._DESIGN,
            smoke_fn=interrupted, now_fn=pub._advancing_clock(start_second=900))
    aa._retain(_durable(tmp_path), origin, tmp_path, result)
    origin.close()
    before = _snapshot(target, tmp_path)
    with pytest.raises(StrategyLibraryPreviewError):
        _materialize(target, tmp_path, result)
    assert _snapshot(target, tmp_path) == before


@pytest.mark.usefixtures("unreachable_origins")
def test_a_concurrent_different_catalog_writer_leaves_no_partial_install(
    tmp_path, monkeypatch
):
    target, result = _fresh(tmp_path, monkeypatch)
    view = _durable(tmp_path).load(result.version_id)
    service = _service(target.conn, tmp_path)
    original = materialization_module.transaction
    after_writer, errors = [], []

    def external_writer() -> None:
        conn = db.connect(tmp_path / "target.db")
        try:
            _service(conn, tmp_path)._repository.register_strategy(
                library_strategy_id=view.strategy.library_strategy_id,
                name="Concurrent identity", description=view.strategy.description,
                created_at_utc=view.strategy.created_at_utc)
        except BaseException as exc:  # reported below
            errors.append(exc)
        finally:
            conn.close()

    @contextmanager
    def interleaved(conn):
        """Another connection commits a different identity just before the install."""
        worker = threading.Thread(target=external_writer)
        worker.start()
        worker.join(timeout=10)
        assert not worker.is_alive() and not errors
        after_writer.append(_snapshot(target, tmp_path))
        with original(conn):
            yield

    monkeypatch.setattr(materialization_module, "transaction", interleaved)
    with pytest.raises(StrategyLibraryMaterializationRefusedError):
        service.materialize(
            _request(result, target), campaign_row_id=target.campaign_row_id, now_utc=_NOW)
    assert _snapshot(target, tmp_path) == after_writer[0]
    assert target.conn.execute("SELECT COUNT(*) FROM strategy_library_versions").fetchone()[0] == 0
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_pending_reuses").fetchone()[0] == 0


@pytest.mark.usefixtures("unreachable_origins")
def test_a_concurrent_workspace_writer_is_never_overwritten(tmp_path, monkeypatch):
    target, result = _fresh(tmp_path, monkeypatch)
    service = _service(target.conn, tmp_path)
    write = service._write
    foreign = b"// concurrent operator-authored source\r\n"

    def racing(*args, **kwargs):
        _destination(tmp_path).write_bytes(foreign)  # appears just before the exclusive create
        return write(*args, **kwargs)

    monkeypatch.setattr(service, "_write", racing)
    with pytest.raises(StrategyLibraryMaterializationRefusedError):
        service.materialize(
            _request(result, target), campaign_row_id=target.campaign_row_id, now_utc=_NOW)
    assert _destination(tmp_path).read_bytes() == foreign
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_pending_reuses").fetchone()[0] == 1


# --------------------------------------------------------------------------
# public end to end: MCP preview -> materialize -> target validation -> mint
# --------------------------------------------------------------------------


@pytest.mark.parametrize("source_fault", [None, "pending", "unavailable", "identity"])
def test_the_target_validates_mints_and_dispatches_from_its_own_context(
    tmp_path, monkeypatch, fake_mt5, source_fault
):
    from rtb.mcp.campaign_binding import BoundCampaign
    from rtb.mcp.server import RtbMcpServer
    from rtb.mcp.strategy_library import StrategyLibraryContext
    from tests import test_mcp_strategy_library as mcp

    # A profile-bound target statically requires canonical dependency
    # declarations, so the origin authors the declared-dependency source.
    register = pub._register
    monkeypatch.setattr(pub, "_register", lambda *args, **kwargs: register(
        *args, **{"source": mcp._RETAINED_EMA_SOURCE, **kwargs}))
    origin, result = _origin(tmp_path)
    origin.close()
    import rtb.strategy_library.catalogue_origins as catalogue_origins

    def refuse(*_args, **_kwargs):
        raise AssertionError("the target RUN must never open an origin database")

    monkeypatch.setattr(catalogue_origins, "open_origin", refuse)
    monkeypatch.setattr(catalogue_origins, "resolve_origin", refuse)
    target = _target(tmp_path, monkeypatch, bind=True)
    bound = BoundCampaign(row_id=target.campaign_row_id, public_id=_TARGET_CAMPAIGN)
    service = StrategyLibraryPublicationService(
        conn=target.conn, artifacts=pub._artifacts(tmp_path),
        workspace_root=pub._workspace_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=_durable(tmp_path))
    authoring = mcp._authoring_context(target.conn, tmp_path)
    verification = mcp._verification_context(
        target.conn, tmp_path,
        deps=VerificationDeps(compile_fn=pub._default_compile_fn,
                              smoke_fn=lambda *_: SmokeReport(passed=True, trades=5),
                              diagnostic_backtest_fn=pub._default_diagnostic_fn))
    server = RtbMcpServer(
        mcp._terminal_config(mcp.Mode.RESEARCH, "research_durable_reuse_01"),
        mcp._connected(fake_mt5),
        authoring_context=dataclasses.replace(authoring, campaign=bound),
        verification_context=dataclasses.replace(verification, campaign=bound),
        strategy_library_context=StrategyLibraryContext(
            conn=target.conn, service=service, now_fn=lambda: _NOW, campaign=bound))
    reuse = _reuse(result, target)
    arguments = {
        "version_id": reuse.version_id, "expected_manifest_sha256":
        reuse.expected_manifest_sha256, "symbol": reuse.symbol, "timeframe": reuse.timeframe,
        "direction": reuse.direction, "profile_id": reuse.profile_id,
        "requested_capital": reuse.requested_capital,
        "requested_inputs": dict(reuse.requested_inputs or {}),
        "evaluation_windows": [list(window) for window in reuse.evaluation_windows or ()],
    }

    preview = mcp._dispatch(server, arguments, tool="preview_strategy_reuse")
    assert preview["executable"] is True, preview
    materialized = mcp._dispatch(
        server, {**arguments, "design_id": _TARGET_DESIGN, "campaign_id": _TARGET_CAMPAIGN},
        tool="materialize_strategy_version")
    assert materialized["outcome"] == "materialized", materialized
    assert _destination(tmp_path).read_bytes() == _blob(tmp_path, result)

    assert mcp._dispatch(server, {"design_id": _TARGET_DESIGN},
                         tool="run_static_checks")["passed"] is True
    assert mcp._dispatch(server, {"design_id": _TARGET_DESIGN},
                         tool="compile_project")["status"] == "ok"
    assert mcp._dispatch(server, {"design_id": _TARGET_DESIGN}, tool="run_smoke")["passed"]
    assert mcp._dispatch(server, {"design_id": _TARGET_DESIGN},
                         tool="run_semantic")["outcome"] == "VERIFIED"
    durable = service._durable
    before_source = durable.load(result.version_id)
    def source_files():
        roots = tuple(sr._root(tmp_path) / name for name in
                      ("authority-objects", "authority-commits", "sources"))
        return {name: digest for name, digest in _files(tmp_path).items()
                if any(Path(name).is_relative_to(root) for root in roots)}

    before_files = source_files()
    target_retentions = []
    retain = durable.retain
    load = durable.load

    def recording_retain(conn, **kwargs):
        target_retentions.append(conn is target.conn)
        return retain(conn, **kwargs)

    def publication_sink(*args, **kwargs):
        from rtb.strategy_library.authority import (
            DurableAuthorityError,
            DurableVersionPendingError,
        )

        def source_load(*args, **kwargs):
            if source_fault == "pending":
                raise DurableVersionPendingError("synthetic pending source update")
            if source_fault == "unavailable":
                raise DurableAuthorityError("synthetic unverifiable source")
            view = load(*args, **kwargs)
            if source_fault == "identity":
                return dataclasses.replace(view, version=dataclasses.replace(
                    view.version, manifest_sha256="f" * 64))
            return view

        monkeypatch.setattr(durable, "load", source_load)
        monkeypatch.setattr(durable, "retain", recording_retain)
        return service.mint_publication_sink(metadata=pub._METADATA)(*args, **kwargs)

    minted = pub.freeze_and_mint(
        pub.VerificationWorkspace(conn=target.conn, workspace_root=pub._workspace_root(tmp_path),
                                  kernel_root=DEFAULT_KERNEL_ROOT),
        pub._deps(), design_id=_TARGET_DESIGN, campaign_id=_TARGET_CAMPAIGN,
        candidate_id=_CANDIDATE, generation=1, complexity_score=1.0, now_utc=_NOW,
        usage_fn=pub._usage_fn,
        publication_sink=publication_sink)
    assert minted["status"] == "minted", minted
    publication = minted["publication"]
    assert publication["status"] == "linked", publication
    expected = ("pending" if source_fault == "pending" else
                "unavailable" if source_fault else "retained")
    assert publication["durable_authority"] == expected, publication
    if source_fault:
        assert publication["durable_authority_code"] == (
            "durable_update_pending" if source_fault == "pending"
            else "durable_authority_unavailable")
    else:
        assert "durable_authority_code" not in publication
    assert target_retentions == [], "a target RUN must not export the source version"
    assert load(result.version_id) == before_source
    assert source_files() == before_files
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_versions").fetchone()[0] == 1
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_technical_evidence").fetchone()[0] == 0
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_native_semantic_attestations").fetchone()[0] == 1

    candidate = CandidateRepository(target.conn).get(_CANDIDATE)
    link = target.conn.execute(
        "SELECT design_id, version_id FROM strategy_library_evaluation_links "
        "WHERE candidate_id = ?", (candidate.id,)).fetchone()
    assert tuple(link) == (_TARGET_DESIGN, result.version_id)
    verify_reuse_dispatch_provenance(
        target.conn, workspace_root=pub._workspace_root(tmp_path), design_id=_TARGET_DESIGN,
        candidate_id=_CANDIDATE)
    # The target's own validation never borrowed the source's proof.
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_technical_evidence WHERE design_id = ?",
        (aa._DESIGN,)).fetchone()[0] == 0


def test_limit_reuse_dispatch_authenticates_the_selected_bake_not_a_receipt(monkeypatch, tmp_path):
    """Native H1 reuse 2026-11-29: the minted LIMIT target has no authored receipt, so
    dispatch provenance must use its selected generation, like publication does."""
    from types import SimpleNamespace

    import pytest

    from rtb.flow.models import StrategyDesign
    from rtb.strategy_library import service as library_service
    from tests.test_tester_limit_requirements import _ea08_baked_case

    design, _authored, _ = _ea08_baked_case("H1")
    assert StrategyDesign.model_validate(design.model_dump(mode="json"))
    version = SimpleNamespace(manifest_sha256="m" * 64)
    link = SimpleNamespace(design_id="target", campaign_id=7, candidate_id=3,
                           version_id="v-1", manifest_sha256="m" * 64)
    monkeypatch.setattr(library_service, "StrategyLibraryPublicationRepository",
                        lambda _conn: SimpleNamespace(get_evaluation_link=lambda _id: link,
                                                      get_version=lambda _id: version))
    record = SimpleNamespace(candidate_id=3, campaign_id=7, code_sha256="e" * 64,
                             design_json=design.model_dump_json())
    monkeypatch.setattr(library_service, "StrategyDesignRepository",
                        lambda _conn: SimpleNamespace(get=lambda _id: record))
    monkeypatch.setattr(library_service, "CandidateRepository",
                        lambda _conn: SimpleNamespace(get=lambda _id: SimpleNamespace(id=3)))
    monkeypatch.setattr(library_service, "_resolve_artifact_paths",
                        lambda *_a: (tmp_path / "a.mq5", tmp_path / "a.ex5", tmp_path))
    monkeypatch.setattr(library_service, "GenerationAttemptRepository",
                        lambda _conn: SimpleNamespace(
                            selected=lambda _key: SimpleNamespace(attempt_id="att")))
    monkeypatch.setattr(library_service, "_verify_baked_limit_generation",
                        lambda *_a, **_k: ("authored", "s" * 64, "e" * 64))

    def no_receipt(*_a, **_k):
        raise AssertionError("LIMIT reuse must not read an authored compile receipt")

    monkeypatch.setattr(library_service.StrategyLibraryPublicationService,
                        "_resolve_artifacts", staticmethod(no_receipt))

    class Reached(Exception):
        pass

    def authority(_conn, *, design_key, candidate_key, ex5_sha256):
        assert (design_key, candidate_key, ex5_sha256) == ("target", "cand", "e" * 64)
        raise Reached

    monkeypatch.setattr(library_service.StrategyLibraryPublicationService,
                        "_resolve_generation_authority", staticmethod(authority))
    with pytest.raises(Reached):
        library_service.verify_reuse_dispatch_provenance(
            None, workspace_root=tmp_path, design_id="target", candidate_id="cand")
