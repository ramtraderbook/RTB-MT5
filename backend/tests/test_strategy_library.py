"""Acceptance coverage for the immutable strategy library (migration 086,
feature `reusable-strategy-library`, work unit T1).

What this file pins, in the order the task states it:

- Registration is transactional: an identical retry returns the same version,
  the same request with a different manifest is refused, and concurrent
  identical writers converge on one row.
- Managed artifact storage is content-addressed: publication writes a private
  temporary file, verifies the written digest, then atomically replaces it into
  place, and recovery refuses a missing blob and an altered blob.
- An interruption BEFORE the database transaction may leave an unreferenced
  blob but never a visible version row.
- Dependency and supported-input contracts are pinned by canonical digests,
  and a changed dependency set, kernel version or algorithm is a DIFFERENT
  version while the original stays recoverable.
- Evaluation links pin the version's manifest digest and are recoverable from
  the native candidate identity.
- Migration 086 upgrades a temporary previous-version database to the same
  canonical schema a clean bootstrap produces.
- Every library table is completely write-once, including the
  `NEW.<rowid alias> > 0` reinsert arm that keeps a planted non-positive rowid
  from blocking sanctioned inserts.

Nothing here touches a production database, MT5, a campaign drive, OOS or a
remote operation: every case runs against `tmp_path`.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from rtb.storage import db, strategy_library
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import (
    MIGRATIONS,
    _canonical_schema_sha256,
    apply_migrations,
    current_version,
    latest_version,
)
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    LIBRARY_INPUT_KINDS,
    LibraryDependency,
    LibraryDependencyManifest,
    LibraryStrategyRecord,
    LibrarySupportedInput,
    LibraryVersionManifest,
    StrategyLibrary,
    StrategyLibraryArtifactIntegrityError,
    StrategyLibraryArtifactMissingError,
    StrategyLibraryArtifactPublicationError,
    StrategyLibraryArtifactStore,
    StrategyLibraryConflictError,
    StrategyLibraryContractError,
    StrategyLibraryIntegrityError,
    StrategyLibraryNotFoundError,
    StrategyLibraryRepository,
    build_version_manifest,
    canonical_object_json,
    normalize_version_manifest,
    sha256_hex,
    version_manifest_payload,
    version_manifest_sha256,
)

STRATEGY = "20260923-eurusd-h1-turtle-donchian-001"
CREATED_AT = "2026-09-23T00:00:00Z"
REQUEST = "request-001"
SOURCE = (
    b"// Synthetic Turtle Donchian long-only H1 breakout (fixture, never compiled).\n"
    b"extern int InpMagicNumber = 1;\n"
    b"extern double InpRiskUsd = 50.0;\n"
)

_KERNEL_HASH = "a" * 64

_CLEANUP_REFUSED = "nothing was removed through that path"
"""The disclosure a confinement-refused cleanup carries.

A cleanup that cannot re-prove the pathname must NOT unlink through it, so the
failure message has to say so rather than claiming the temporary file is gone.
"""

_NO_HAND_REMOVAL_CLAIM = "safe to remove by hand"
"""A claim the store must NOT make about a path whose trust is not current.

Manual removal is an operator decision taken LATER, by which time any identity
this store proved may have changed, so no message may promise it.
"""
_VERSION_COLUMNS = (
    "version_id",
    "library_strategy_id",
    "registration_request_id",
    "description",
    "source_sha256",
    "dependencies_json",
    "dependencies_sha256",
    "supported_inputs_json",
    "supported_inputs_sha256",
    "provenance_sha256",
    "manifest_json",
    "manifest_sha256",
    "created_at_utc",
)


# --- fixtures and helpers -------------------------------------------------


def _dependency_manifest(
    *,
    kernel_version: str = "1.0.0",
    extra: tuple[LibraryDependency, ...] = (),
) -> LibraryDependencyManifest:
    return LibraryDependencyManifest(
        kernel_version=kernel_version,
        dependencies=(
            LibraryDependency(path="Include/RTB/StrategyContext.mqh", sha256=_KERNEL_HASH),
            *extra,
        ),
    )


def _inputs() -> tuple[LibrarySupportedInput, ...]:
    return (
        LibrarySupportedInput(
            name="InpMagicNumber", kind="integer", required=True, minimum=1, maximum=2147483647
        ),
        LibrarySupportedInput(name="InpRiskUsd", kind="float", required=True, minimum=0.01),
    )


def _manifest(
    *,
    version_id: str = "v-001",
    description: str = "Long-only H1 Donchian breakout, USD 50 calculated risk",
    source: bytes = SOURCE,
    strategy_id: str = STRATEGY,
    dependencies: LibraryDependencyManifest | None = None,
    supported_inputs: tuple[LibrarySupportedInput, ...] | None = None,
    provenance_sha256: str | None = None,
) -> LibraryVersionManifest:
    return build_version_manifest(
        library_strategy_id=strategy_id,
        version_id=version_id,
        description=description,
        source_sha256=sha256_hex(source),
        dependencies=dependencies if dependencies is not None else _dependency_manifest(),
        supported_inputs=supported_inputs if supported_inputs is not None else _inputs(),
        provenance_sha256=provenance_sha256,
    )


@pytest.fixture()
def database(tmp_path: Path) -> sqlite3.Connection:
    conn = db.connect(tmp_path / "library.db")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def artifacts(tmp_path: Path) -> StrategyLibraryArtifactStore:
    return StrategyLibraryArtifactStore(tmp_path / "artifacts")


@pytest.fixture()
def library(
    database: sqlite3.Connection, artifacts: StrategyLibraryArtifactStore
) -> StrategyLibrary:
    installed = StrategyLibrary(database, artifacts=artifacts)
    installed.repository.register_strategy(
        library_strategy_id=STRATEGY,
        name="Turtle Donchian",
        description="Long-only H1 channel breakout",
        created_at_utc=CREATED_AT,
    )
    return installed


def _publish(
    library: StrategyLibrary,
    *,
    manifest: LibraryVersionManifest | None = None,
    source: bytes = SOURCE,
    request: str = REQUEST,
):
    return library.publish_version(
        manifest=manifest if manifest is not None else _manifest(source=source),
        source_bytes=source,
        registration_request_id=request,
        created_at_utc=CREATED_AT,
    )


def _version_rows(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM strategy_library_versions").fetchone()[0])


def _link_rows(conn: sqlite3.Connection) -> int:
    return int(
        conn.execute("SELECT COUNT(*) FROM strategy_library_evaluation_links").fetchone()[0]
    )


def _artifact_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.is_file())


def _symlink_or_skip(link: Path, target: Path, *, directory: bool = False) -> None:
    """Create a symlink, or skip the test where the platform forbids it.

    Creating a symbolic link needs a privilege this repository's operator has
    (measured on the platform of record); the skip exists so an environment
    without it reports an unrun confinement check instead of a false pass.
    """
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - platform gate
        pytest.skip(f"this platform cannot create the symlink this check needs: {exc}")


def _junction_or_skip(link: Path, target: Path) -> None:
    """Create a real Windows directory junction, or skip where unavailable.

    Follows the repository's existing pattern (`test_flow_authoring.py`'s
    `test_junction_target_raises_before_any_write`): deliberately NOT skipped on
    Windows, where `mklink /J` needs no elevated privilege and where the
    junction-blindness this guards against actually exists; skipped only on a
    platform with no junction concept, or where `cmd`/`mklink` is genuinely
    unavailable. The `islink` assertion records the property the check exists
    for -- if a platform ever made `os.path.islink` see junctions, this test
    would be testing the wrong mechanism.
    """
    if os.name != "nt":
        pytest.skip("directory junctions are a Windows-only construct")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")
    assert not os.path.islink(str(link))


def _swap_managed_directory_for_a_link(
    artifacts: StrategyLibraryArtifactStore, outside: Path
) -> None:
    """Replace the managed directory with a symbolic link to `outside`."""
    directory = artifacts.source_path("a" * 64).parent
    if not directory.exists():
        directory.mkdir(parents=True, exist_ok=True)
    directory.rename(directory.with_name("sources-moved-aside"))
    _symlink_or_skip(directory, outside, directory=True)


def _swap_managed_directory_for_a_junction(
    artifacts: StrategyLibraryArtifactStore, outside: Path
) -> None:
    """Replace the managed directory with a real Windows junction to `outside`."""
    directory = artifacts.source_path("a" * 64).parent
    if not directory.exists():
        directory.mkdir(parents=True, exist_ok=True)
    directory.rename(directory.with_name("sources-moved-aside"))
    _junction_or_skip(directory, outside)


def _swap_root_for_a_link(artifacts: StrategyLibraryArtifactStore) -> Path:
    """Rename the real root aside and leave a symlink where it was.

    This is the swap a managed-directory-only identity pin cannot see: the SAME
    `sources` directory travels with the root, so its identity still matches.
    Returns the moved-aside real root.
    """
    root = artifacts.root
    moved = root.with_name(f"{root.name}-moved-aside")
    root.rename(moved)
    _symlink_or_skip(root, moved, directory=True)
    return moved


def _swapping_create(
    monkeypatch: pytest.MonkeyPatch,
    swap: Callable[[], None],
    record: dict[str, Path] | None = None,
) -> dict[str, Path]:
    """Run `swap()` immediately after the private temporary file is created.

    That is the exact instant both identities have been pinned and no byte has
    been written yet, so a test can inject a redirect or an identity change
    deterministically instead of racing real threads. `record` (created here
    when not supplied) receives the created path BEFORE `swap()` runs, so a swap
    that needs the generated name -- to plant a same-named victim, say -- can
    read it, and the test can assert what became of the REAL temporary file as
    opposed to whatever the swapped path now reaches.
    """
    if record is None:
        record = {}
    real_create = StrategyLibraryArtifactStore._create_private_temporary

    def wrapper(
        store: StrategyLibraryArtifactStore, directory: Path, digest: str
    ) -> tuple[Path, tuple[int, int]]:
        created = real_create(store, directory, digest)
        record["temporary"] = created[0]
        swap()
        return created

    monkeypatch.setattr(StrategyLibraryArtifactStore, "_create_private_temporary", wrapper)
    return record


def _racing_rename(
    monkeypatch: pytest.MonkeyPatch, winner_bytes: bytes | None
) -> dict[str, int]:
    """Simulate a denied rename, optionally with a concurrent winner landing.

    `winner_bytes is None` leaves the name absent -- the plain denied-rename
    case, which is also what drives a publication into the cleanup path.
    Anything else is written to the target name before the refusal, which is
    what a competing publisher does microseconds before our own rename is
    denied, and is the ONLY deterministic way to reach the adopt path
    (pre-creating the file would take `publish_source`'s fast path).

    Returns the rename-attempt counter, so a test can prove WHICH branch it
    exercised instead of inferring it from the outcome.
    """
    attempts = {"rename": 0}

    def racing(source: Path, target: Path) -> None:
        attempts["rename"] += 1
        if winner_bytes is not None:
            target.write_bytes(winner_bytes)
        raise PermissionError(5, "simulated denied replace")

    monkeypatch.setattr(strategy_library, "_atomic_rename", racing)
    monkeypatch.setattr(strategy_library, "_RENAME_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(strategy_library, "_CLEANUP_BACKOFF_SECONDS", 0.0)
    return attempts


def _unlink_once_then_swap(
    monkeypatch: pytest.MonkeyPatch, swap: Callable[[], None]
) -> dict[str, int]:
    """Make the FIRST `.tmp` unlink attempt swap the world, then fail transiently.

    Every later attempt is a REAL unlink, and that is what makes the tests using
    this non-vacuous: if the retry loop ever unlinked again without re-proving
    the pathname, the victim behind the swap would actually be deleted and the
    test's assertion on the victim's bytes would fail.
    """
    original = Path.unlink
    state = {"calls": 0}

    def unlink(self: Path, *args: object, **kwargs: object) -> None:
        if self.name.endswith(".tmp"):
            state["calls"] += 1
            if state["calls"] == 1:
                swap()
                raise PermissionError(32, "simulated transient sharing violation")
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "unlink", unlink)
    return state


def _fail_private_temporary_unlink(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make removal of a private temporary file fail like a Windows share does."""
    original = Path.unlink

    def unlink(self: Path, *args: object, **kwargs: object) -> None:
        if self.name.endswith(".tmp"):
            raise PermissionError(32, "simulated persistent sharing violation")
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "unlink", unlink)


def _stored_version_parameters(
    conn: sqlite3.Connection, version_id: str = "v-001"
) -> tuple[object, ...]:
    return conn.execute(
        "SELECT version_id, library_strategy_id, registration_request_id, description, "
        "source_sha256, dependencies_json, dependencies_sha256, supported_inputs_json, "
        "supported_inputs_sha256, provenance_sha256, manifest_json, manifest_sha256, "
        "created_at_utc FROM strategy_library_versions WHERE version_id = ?",
        (version_id,),
    ).fetchone()


def _rewrite_manifest(manifest_json: str, overrides: dict[str, object]) -> str:
    """Rewrite a stored manifest document, keeping its canonical encoding."""
    document = json.loads(manifest_json)
    document.update(overrides)
    return json.dumps(document, sort_keys=True, separators=(",", ":"))


def _make_campaign(conn: sqlite3.Connection, campaign_id: str) -> int:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits={
            "max_candidates": 10,
            "max_generations": 5,
            "max_optimization_passes": 3,
            "max_campaign_runtime_seconds": 3600,
            "max_parameter_count": 20,
            "max_strategy_complexity_score": 100.0,
        },
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    ).id


def _make_candidate(conn: sqlite3.Connection, campaign_row_id: int, candidate_id: str) -> int:
    return CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        state="IDEA",
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    ).id


def _make_minted_design(
    conn: sqlite3.Connection,
    *,
    campaign_row_id: int,
    candidate_row_id: int,
    design_id: str,
) -> None:
    """Bind a design to the candidate it minted, through the sanctioned repository.

    The design -> candidate linkage authority is `strategy_designs.candidate_id`
    (migration 015/016): a nullable FK written once by the mint, and migration
    016's trigger requires the bound candidate to be `GENERATED`. There is
    deliberately no reverse column on `candidates`, so this is the only place
    that linkage can come from.
    """
    conn.execute("UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate_row_id,))
    designs = StrategyDesignRepository(conn)
    designs.draft(
        campaign_id=campaign_row_id,
        design_id=design_id,
        design_json="{}",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    designs.finalize_generated(
        design_id=design_id,
        candidate_id=candidate_row_id,
        code_sha256="f" * 64,
        finalized_at_utc="2020-01-01T00:00:00Z",
    )


# --- registration identity and idempotency --------------------------------


class TestRegistrationIdentity:
    def test_an_identical_retry_returns_the_same_immutable_version(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        first = _publish(library)
        replay = _publish(library)

        assert first.created is True
        assert replay.created is False
        assert replay.version.id == first.version.id
        assert replay.version.version_id == first.version.version_id
        assert replay.version.manifest_sha256 == first.version.manifest_sha256
        assert _version_rows(database) == 1

    def test_the_same_request_with_a_different_manifest_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        first = _publish(library)
        conflicting_source = b"// a materially different algorithm\n"
        before = _artifact_files(library.artifacts.root)

        with pytest.raises(StrategyLibraryConflictError, match="already produced version"):
            _publish(
                library,
                manifest=_manifest(version_id="v-002", source=conflicting_source),
                source=conflicting_source,
            )

        assert _version_rows(database) == 1
        surviving = library.repository.get_version("v-001")
        assert surviving is not None
        assert surviving.manifest_sha256 == first.version.manifest_sha256
        assert _artifact_files(library.artifacts.root) == before

    def test_a_version_id_already_bound_to_another_request_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)

        with pytest.raises(StrategyLibraryConflictError, match="already bound"):
            _publish(
                library,
                manifest=_manifest(description="re-submitted under another request"),
                request="request-002",
            )

        assert _version_rows(database) == 1

    def test_registering_a_version_for_an_unknown_library_strategy_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        manifest = _manifest(strategy_id="20260923-audcad-h1-turtle-donchian-001")

        with pytest.raises(StrategyLibraryContractError, match="is not registered"):
            library.repository.register_version(
                manifest=manifest,
                registration_request_id="request-003",
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 0

    def test_replaying_a_library_strategy_with_different_descriptive_content_is_refused(
        self, library: StrategyLibrary
    ) -> None:
        replay = library.repository.register_strategy(
            library_strategy_id=STRATEGY,
            name="Turtle Donchian",
            description="Long-only H1 channel breakout",
            created_at_utc=CREATED_AT,
        )
        assert replay.created is False

        with pytest.raises(StrategyLibraryConflictError, match="already exists"):
            library.repository.register_strategy(
                library_strategy_id=STRATEGY,
                name="Renamed Turtle",
                description="Long-only H1 channel breakout",
                created_at_utc=CREATED_AT,
            )


class TestConcurrentRegistration:
    def test_concurrent_identical_writers_converge_on_one_version(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        artifacts: StrategyLibraryArtifactStore,
        tmp_path: Path,
    ) -> None:
        """Convergence through the SANCTIONED boundary, not around it.

        Every writer drives `StrategyLibrary.publish_version()`, so each one
        publishes (idempotently, content-addressed) and then registers through a
        repository that proves the blob before committing. Racing publishers of
        the same bytes are therefore harmless by construction, and exactly one
        writer is the creator.
        """
        database_path = tmp_path / "library.db"
        artifacts_root = artifacts.root
        manifest = _manifest()
        writers = 6
        barrier = threading.Barrier(writers)
        results: list[object] = [None] * writers

        def register(index: int) -> None:
            connection = db.connect(database_path)
            try:
                installed = StrategyLibrary(
                    connection,
                    artifacts=StrategyLibraryArtifactStore(artifacts_root),
                )
                barrier.wait(timeout=30)
                results[index] = installed.publish_version(
                    manifest=manifest,
                    source_bytes=SOURCE,
                    registration_request_id=REQUEST,
                    created_at_utc=CREATED_AT,
                )
            except BaseException as exc:  # surfaced through `results`, never swallowed
                results[index] = exc
            finally:
                connection.close()

        threads = [threading.Thread(target=register, args=(index,)) for index in range(writers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        failures = [value for value in results if isinstance(value, BaseException)]
        assert failures == []
        created = [value for value in results if getattr(value, "created", False)]
        assert len(created) == 1
        digests = {value.version.manifest_sha256 for value in results}  # type: ignore[union-attr]
        assert digests == {version_manifest_sha256(manifest)}
        sources = {value.source_sha256 for value in results}  # type: ignore[union-attr]
        assert sources == {sha256_hex(SOURCE)}
        assert [path.name for path in _artifact_files(artifacts.root)] == [sha256_hex(SOURCE)]
        assert _version_rows(database) == 1


# --- managed artifacts ----------------------------------------------------


class TestArtifactBoundary:
    """No authoritative version row exists without a verified blob."""

    def test_the_repository_cannot_be_constructed_without_an_artifact_store(
        self, database: sqlite3.Connection
    ) -> None:
        with pytest.raises(TypeError, match="artifacts"):
            StrategyLibraryRepository(database)  # type: ignore[call-arg]

        with pytest.raises(StrategyLibraryContractError, match="artifact boundary"):
            StrategyLibraryRepository(database, artifacts=None)  # type: ignore[arg-type]

    def test_a_version_cannot_be_registered_when_its_blob_is_absent(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        manifest = _manifest()

        with pytest.raises(StrategyLibraryArtifactMissingError):
            library.repository.register_version(
                manifest=manifest,
                registration_request_id=REQUEST,
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 0
        assert library.repository.registration_for(REQUEST) is None

    def test_a_version_cannot_be_registered_when_its_blob_is_altered(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        published = _publish(library)
        library.artifacts.source_path(published.source_sha256).write_bytes(b"// tampered\n")

        # The NEW-version path refuses first, using a fresh identity that is not
        # bound to anything yet.
        with pytest.raises(StrategyLibraryArtifactIntegrityError):
            library.repository.register_version(
                manifest=_manifest(version_id="v-002"),
                registration_request_id="request-002",
                created_at_utc=CREATED_AT,
            )

        # ... and so does the replay path, on the identity that already exists.
        with pytest.raises(StrategyLibraryArtifactIntegrityError):
            library.repository.register_version(
                manifest=published.version.manifest,
                registration_request_id=REQUEST,
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 1

    def test_a_replay_also_requires_its_blob_to_still_be_intact(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        published = _publish(library)
        library.artifacts.source_path(published.source_sha256).unlink()

        with pytest.raises(StrategyLibraryArtifactMissingError):
            library.repository.register_version(
                manifest=published.version.manifest,
                registration_request_id=REQUEST,
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 1

    def test_the_facade_remains_the_only_path_that_can_publish_a_version(
        self, library: StrategyLibrary, artifacts: StrategyLibraryArtifactStore
    ) -> None:
        published = _publish(library)

        assert isinstance(library.repository, StrategyLibraryRepository)
        assert library.artifacts is artifacts
        assert library.recover_version_source("v-001") == SOURCE
        assert library.artifacts.load_source(published.source_sha256) == SOURCE


class TestArtifactConfinement:
    """A redirect of the managed root must never become a read or a write."""

    def test_a_symlinked_root_is_refused_before_anything_is_written(
        self, database: sqlite3.Connection, tmp_path: Path
    ) -> None:
        real_root = tmp_path / "real-artifacts"
        real_root.mkdir()
        linked_root = tmp_path / "linked-artifacts"
        _symlink_or_skip(linked_root, real_root, directory=True)
        store = StrategyLibraryArtifactStore(linked_root)

        with pytest.raises(StrategyLibraryContractError, match="must not be a symbolic link"):
            store.publish_source(SOURCE)
        with pytest.raises(StrategyLibraryContractError, match="must not be a symbolic link"):
            store.load_source(sha256_hex(SOURCE))
        with pytest.raises(StrategyLibraryContractError, match="must not be a symbolic link"):
            store.source_path(sha256_hex(SOURCE))

        assert list(real_root.iterdir()) == []
        assert _version_rows(database) == 0

    def test_a_symlinked_managed_directory_blocks_publication(
        self, library: StrategyLibrary, database: sqlite3.Connection, tmp_path: Path
    ) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        _swap_managed_directory_for_a_link(library.artifacts, outside)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="symbolic link"):
            _publish(library)
        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="symbolic link"):
            library.artifacts.source_path(sha256_hex(SOURCE))

        assert list(outside.iterdir()) == []
        assert _version_rows(database) == 0

    def test_a_symlinked_managed_directory_refuses_recovery_of_a_retained_version(
        self, library: StrategyLibrary, database: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _publish(library)
        outside = tmp_path / "outside"
        outside.mkdir()
        _swap_managed_directory_for_a_link(library.artifacts, outside)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="symbolic link"):
            library.recover_version_source("v-001")

        assert list(outside.iterdir()) == []
        assert _version_rows(database) == 1

    def test_a_symlinked_blob_is_refused_even_when_its_target_has_the_same_bytes(
        self, library: StrategyLibrary, tmp_path: Path
    ) -> None:
        published = _publish(library)
        blob = library.artifacts.source_path(published.source_sha256)
        outside = tmp_path / "outside-source.mq5"
        outside.write_bytes(SOURCE)
        blob.unlink()
        _symlink_or_skip(blob, outside)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="symbolic link"):
            library.recover_version_source("v-001")

    def test_a_managed_directory_swapped_during_publication_is_refused(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The swap is injected exactly between creation and the first write.

        Cleanup afterwards may NOT run through the swapped path: the pathname is
        no longer proven to name this publication's file, so the private
        temporary file is disclosed as possibly remaining rather than deleted --
        deleting through that path is what would have removed a same-named file
        behind the redirect.
        """
        outside = tmp_path / "outside"
        outside.mkdir()
        artifacts = library.artifacts
        record = _swapping_create(
            monkeypatch, lambda: _swap_managed_directory_for_a_link(artifacts, outside)
        )

        with pytest.raises(StrategyLibraryArtifactPublicationError, match=_CLEANUP_REFUSED):
            _publish(library)

        assert (artifacts.root / "sources-moved-aside" / record["temporary"].name).is_file()
        assert list(outside.iterdir()) == []
        assert _version_rows(database) == 0

    def test_a_root_replaced_by_an_ordinary_directory_is_refused_without_any_link(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Isolates the ROOT identity pin: no symlink and no junction involved.

        The real root is renamed aside and an ordinary directory (fresh inode)
        takes its place, carrying a same-shaped `sources` directory and a
        file named exactly like the temporary file just created. Nothing here is
        a link, so no redirect rule can fire: only the pinned root identity can
        refuse, and only the file-identity proof keeps the victim safe.
        """
        artifacts = library.artifacts
        victim: dict[str, Path] = {}
        replacement: dict[str, Path] = {}
        record: dict[str, Path] = {}

        def swap() -> None:
            root = artifacts.root
            root.rename(root.with_name("artifacts-moved-aside"))
            root.mkdir()
            (root / "sources").mkdir()
            victim["path"] = root / "sources" / record["temporary"].name
            victim["path"].write_bytes(b"// a bystander file, not ours\n")
            replacement["root"] = root

        _swapping_create(monkeypatch, swap, record)

        with pytest.raises(StrategyLibraryArtifactPublicationError, match=_CLEANUP_REFUSED):
            _publish(library)

        replacement_root = replacement["root"]
        assert not os.path.islink(str(replacement_root))
        assert os.path.isjunction(str(replacement_root)) is False
        assert victim["path"].read_bytes() == b"// a bystander file, not ours\n"
        assert (
            artifacts.root.with_name("artifacts-moved-aside")
            / "sources"
            / record["temporary"].name
        ).is_file()
        assert _version_rows(database) == 0

    def test_a_managed_directory_swapped_during_verification_is_refused(
        self,
        library: StrategyLibrary,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The redirected copy holds the SAME bytes, so only the redirect can refuse.

        This isolates the post-operation revalidation: the digest matches, the
        blob's own checks pass, and the operation is nevertheless refused because
        the managed directory is no longer the directory the operation began in.
        """
        published = _publish(library)
        outside = tmp_path / "outside-reads"
        outside.mkdir()
        (outside / published.source_sha256).write_bytes(SOURCE)
        artifacts = library.artifacts
        real_read = StrategyLibraryArtifactStore._read_blob_bytes

        def swapping_read(
            store: StrategyLibraryArtifactStore, directory: Path, name: str, *, member: str
        ) -> bytes:
            data = real_read(store, directory, name, member=member)
            _swap_managed_directory_for_a_link(artifacts, outside)
            return data

        monkeypatch.setattr(StrategyLibraryArtifactStore, "_read_blob_bytes", swapping_read)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="symbolic link"):
            library.recover_version_source("v-001")

    def test_a_root_that_appears_as_a_link_during_creation_is_refused(
        self,
        database: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The creation-time re-check catches a link that appeared during `mkdir`."""
        real_root = tmp_path / "real-artifacts"
        real_root.mkdir()
        linked_root = tmp_path / "linked-artifacts"
        store = StrategyLibraryArtifactStore(linked_root)
        original_mkdir = Path.mkdir

        def mkdir(self: Path, *args: object, **kwargs: object) -> None:
            original_mkdir(self, *args, **kwargs)  # type: ignore[arg-type]
            if self == linked_root:
                self.rmdir()
                _symlink_or_skip(self, real_root, directory=True)

        monkeypatch.setattr(Path, "mkdir", mkdir)

        with pytest.raises(StrategyLibraryContractError, match="symbolic link"):
            store.publish_source(SOURCE)

        assert list(real_root.iterdir()) == []
        assert _version_rows(database) == 0


    def test_a_root_swapped_for_a_link_during_publication_is_refused(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The root-level swap that a managed-directory-only pin cannot see.

        The real root is renamed aside and a symlink takes its place, injected
        after both identities were pinned and before the first written byte. The
        `sources` directory travels WITH the root, so pinning only the managed
        directory would have left this swap self-consistent. Cleanup then
        refuses to unlink through the redirect and says the temporary file may
        remain in the moved trusted directory.
        """
        artifacts = library.artifacts
        digest = sha256_hex(SOURCE)
        moved: dict[str, Path] = {}

        def swap_root() -> None:
            moved["root"] = _swap_root_for_a_link(artifacts)

        record = _swapping_create(monkeypatch, swap_root)

        with pytest.raises(StrategyLibraryArtifactPublicationError, match=_CLEANUP_REFUSED):
            _publish(library)

        # Nothing was unlinked through the redirect, so the moved trusted
        # directory holds only the unreferenced private temporary file.
        assert [path.name for path in (moved["root"] / "sources").iterdir()] == [
            record["temporary"].name
        ]
        assert not (moved["root"] / "sources" / digest).exists()
        assert _version_rows(database) == 0

    def test_a_root_swapped_for_a_link_during_verification_is_refused(
        self,
        library: StrategyLibrary,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The retained blob is reachable through the redirect and still refused.

        The moved-aside real root still holds the blob with matching bytes, so
        the digest cannot be what refuses; only the pinned root identity (and the
        redirect rejection) can.
        """
        published = _publish(library)
        artifacts = library.artifacts
        real_read = StrategyLibraryArtifactStore._read_blob_bytes
        moved: dict[str, Path] = {}

        def swapping_read(
            store: StrategyLibraryArtifactStore, directory: Path, name: str, *, member: str
        ) -> bytes:
            data = real_read(store, directory, name, member=member)
            moved["root"] = _swap_root_for_a_link(artifacts)
            return data

        monkeypatch.setattr(StrategyLibraryArtifactStore, "_read_blob_bytes", swapping_read)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="symbolic link"):
            library.recover_version_source("v-001")

        through_redirect = moved["root"] / "sources" / published.source_sha256
        assert through_redirect.read_bytes() == SOURCE


class TestWindowsJunctions:
    """Real `mklink /J` redirects, which `os.path.islink` cannot see."""

    def test_a_junction_at_the_managed_directory_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A decoy store behind the junction is never read, adopted or written."""
        published = _publish(library)
        outside = tmp_path / "decoy-store"
        outside.mkdir()
        decoy = outside / published.source_sha256
        decoy.write_bytes(SOURCE)
        _swap_managed_directory_for_a_junction(library.artifacts, outside)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="junction"):
            library.recover_version_source("v-001")
        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="junction"):
            _publish(library)

        assert decoy.read_bytes() == SOURCE
        assert [path.name for path in sorted(outside.iterdir())] == [decoy.name]
        assert _version_rows(database) == 1

    def test_a_junction_at_the_root_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`os.path.islink` is blind to this one -- the junction guard is not."""
        published = _publish(library)
        root = library.artifacts.root
        moved = root.with_name("artifacts-moved-aside")
        root.rename(moved)
        _junction_or_skip(root, moved)

        with pytest.raises(StrategyLibraryContractError, match="junction"):
            _publish(library)
        with pytest.raises(StrategyLibraryContractError, match="junction"):
            library.recover_version_source("v-001")

        assert os.path.isjunction(str(root)) is True
        assert (moved / "sources" / published.source_sha256).read_bytes() == SOURCE
        assert _version_rows(database) == 1

    def test_a_junction_appearing_during_publication_is_refused(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The interleaved junction: it exists only after the identities are pinned."""
        outside = tmp_path / "decoy-store"
        outside.mkdir()
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")
        artifacts = library.artifacts
        record = _swapping_create(
            monkeypatch, lambda: _swap_managed_directory_for_a_junction(artifacts, outside)
        )

        with pytest.raises(StrategyLibraryArtifactPublicationError, match=_CLEANUP_REFUSED):
            _publish(library)

        assert (artifacts.root / "sources-moved-aside" / record["temporary"].name).is_file()
        assert list(outside.iterdir()) == []
        assert _version_rows(database) == 0

    def test_a_junction_victim_at_the_managed_directory_survives_exception_cleanup(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A path-based unlink would delete the victim the junction now names.

        The junction is installed AFTER the temporary file exists, and a file
        with that exact generated name is planted behind it. Cleanup runs on the
        failure path (the post-create revalidation refuses the junction) and must
        not reach that victim: it refuses, discloses the private temporary file
        as possibly remaining, and leaves the victim byte-identical.
        """
        outside = tmp_path / "victim-store"
        outside.mkdir()
        artifacts = library.artifacts
        victim: dict[str, Path] = {}
        record: dict[str, Path] = {}

        def swap() -> None:
            _swap_managed_directory_for_a_junction(artifacts, outside)
            victim["path"] = outside / record["temporary"].name
            victim["path"].write_bytes(b"// a bystander file, not ours\n")

        _swapping_create(monkeypatch, swap, record)

        with pytest.raises(StrategyLibraryArtifactPublicationError, match=_CLEANUP_REFUSED):
            _publish(library)

        assert victim["path"].read_bytes() == b"// a bystander file, not ours\n"
        assert [path.name for path in outside.iterdir()] == [victim["path"].name]
        assert (artifacts.root / "sources-moved-aside" / record["temporary"].name).is_file()
        assert _version_rows(database) == 0

    def test_a_junction_victim_at_the_root_survives_exception_cleanup(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The same arbitrary-delete shape one level up, reached through the root."""
        outside = tmp_path / "victim-root"
        (outside / "sources").mkdir(parents=True)
        artifacts = library.artifacts
        victim: dict[str, Path] = {}
        record: dict[str, Path] = {}

        def swap() -> None:
            root = artifacts.root
            root.rename(root.with_name("artifacts-moved-aside"))
            _junction_or_skip(root, outside)
            victim["path"] = outside / "sources" / record["temporary"].name
            victim["path"].write_bytes(b"// a bystander file, not ours\n")

        _swapping_create(monkeypatch, swap, record)

        with pytest.raises(StrategyLibraryArtifactPublicationError, match=_CLEANUP_REFUSED):
            _publish(library)

        assert victim["path"].read_bytes() == b"// a bystander file, not ours\n"
        assert [path.name for path in (outside / "sources").iterdir()] == [
            victim["path"].name
        ]
        assert _version_rows(database) == 0

    def test_a_junction_swap_during_the_cleanup_backoff_saves_the_victim(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The junction variant of the per-attempt proof, on the failure path.

        The first unlink attempt fails transiently and installs a real junction
        over the managed directory with a same-named victim behind it. The retry
        must re-prove confinement and refuse; a carried-over proof would have
        deleted the victim on the second attempt.
        """
        outside = tmp_path / "victim-store"
        outside.mkdir()
        artifacts = library.artifacts
        record: dict[str, Path] = {}
        _swapping_create(monkeypatch, lambda: None, record)
        _racing_rename(monkeypatch, None)
        victim: dict[str, Path] = {}

        def swap() -> None:
            _swap_managed_directory_for_a_junction(artifacts, outside)
            victim["path"] = outside / record["temporary"].name
            victim["path"].write_bytes(b"// a bystander file, not ours\n")

        state = _unlink_once_then_swap(monkeypatch, swap)

        with pytest.raises(StrategyLibraryArtifactPublicationError) as raised:
            _publish(library)

        assert state["calls"] == 1, "no second unlink attempt may run"
        assert victim["path"].read_bytes() == b"// a bystander file, not ours\n"
        assert [path.name for path in outside.iterdir()] == [victim["path"].name]
        assert (artifacts.root / "sources-moved-aside" / record["temporary"].name).is_file()
        assert _CLEANUP_REFUSED in str(raised.value)
        assert _NO_HAND_REMOVAL_CLAIM not in str(raised.value)
        assert _version_rows(database) == 0

    def test_a_junction_at_the_blob_name_is_refused(
        self, library: StrategyLibrary, tmp_path: Path
    ) -> None:
        """`mklink /J` happily names a junction after a blob; it is still refused."""
        published = _publish(library)
        blob = library.artifacts.source_path(published.source_sha256)
        decoy = tmp_path / "decoy-blobs"
        decoy.mkdir()
        (decoy / published.source_sha256).write_bytes(SOURCE)
        blob.unlink()
        _junction_or_skip(blob, decoy)

        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="junction"):
            library.recover_version_source("v-001")

        assert (decoy / published.source_sha256).read_bytes() == SOURCE


class TestPublicationFailurePaths:
    """Deterministic coverage for the Windows rename, adopt and cleanup paths."""

    def test_a_denied_rename_is_adopted_when_the_winner_has_the_same_bytes(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        attempts = _racing_rename(monkeypatch, SOURCE)
        digest = sha256_hex(SOURCE)

        published = _publish(library)

        assert attempts["rename"] == 1, "the adopt branch, not the fast path, must be exercised"
        assert published.source_sha256 == digest
        assert published.created is True
        assert [path.name for path in _artifact_files(library.artifacts.root)] == [digest]
        assert list(library.artifacts.root.rglob("*.tmp")) == []
        assert _version_rows(database) == 1

    def test_a_denied_rename_refuses_a_winner_with_foreign_bytes(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        attempts = _racing_rename(monkeypatch, b"// not the bytes the digest names\n")

        with pytest.raises(StrategyLibraryArtifactIntegrityError):
            _publish(library)

        assert attempts["rename"] == 1
        assert list(library.artifacts.root.rglob("*.tmp")) == []
        assert _version_rows(database) == 0

    def test_a_denied_rename_with_no_winner_cleans_up_and_fails(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        attempts = _racing_rename(monkeypatch, None)

        with pytest.raises(PermissionError):
            _publish(library)

        assert attempts["rename"] == strategy_library._RENAME_ATTEMPTS

        assert list(library.artifacts.root.rglob("*.tmp")) == []
        assert _artifact_files(library.artifacts.root) == []
        assert _version_rows(database) == 0

    def test_a_rename_retry_succeeds_on_the_second_attempt(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        real_rename = strategy_library._atomic_rename
        attempts = {"count": 0}

        def flaky_rename(source: Path, target: Path) -> None:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise PermissionError(5, "simulated transient denial")
            real_rename(source, target)

        monkeypatch.setattr(strategy_library, "_atomic_rename", flaky_rename)
        monkeypatch.setattr(strategy_library, "_RENAME_BACKOFF_SECONDS", 0.0)

        published = _publish(library)

        assert attempts["count"] == 2
        assert published.created is True
        assert list(library.artifacts.root.rglob("*.tmp")) == []
        assert _version_rows(database) == 1

    def test_a_successful_ordinary_cleanup_removes_the_real_temporary(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The refusal above must not cost the ordinary case its cleanup.

        With no swap and no adversary, the proven path is the real temporary file
        and the bounded retry removes it: the failure that follows is the denied
        rename itself, not a cleanup refusal.
        """
        record: dict[str, Path] = {}
        _swapping_create(monkeypatch, lambda: None, record)
        _racing_rename(monkeypatch, None)

        with pytest.raises(PermissionError):
            _publish(library)

        assert not record["temporary"].exists()
        assert list(library.artifacts.root.rglob("*.tmp")) == []
        assert _version_rows(database) == 0

    def test_a_pathname_swap_during_the_cleanup_backoff_is_refused_before_the_next_unlink(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A one-time proof is NOT carried across retries.

        The first unlink attempt fails transiently and, during that backoff, the
        pathname is replaced by a same-named victim -- with both directory
        identities untouched, so ONLY the per-attempt file-identity proof can
        refuse. The second attempt must refuse instead of unlinking; were the
        proof still one-time, that attempt would be a real unlink and would
        delete the victim.
        """
        record: dict[str, Path] = {}
        _swapping_create(monkeypatch, lambda: None, record)
        _racing_rename(monkeypatch, None)
        victim: dict[str, Path] = {}
        moved: dict[str, Path] = {}

        def swap() -> None:
            temporary = record["temporary"]
            moved["path"] = temporary.with_name(f"{temporary.name}.moved-aside")
            temporary.rename(moved["path"])
            victim["path"] = temporary
            victim["path"].write_bytes(b"// a bystander file, not ours\n")

        state = _unlink_once_then_swap(monkeypatch, swap)

        with pytest.raises(StrategyLibraryArtifactPublicationError) as raised:
            _publish(library)

        assert state["calls"] == 1, "no second unlink attempt may run"
        assert victim["path"].read_bytes() == b"// a bystander file, not ours\n"
        assert moved["path"].is_file(), "the real temporary file was not removed"
        assert _CLEANUP_REFUSED in str(raised.value)
        assert _NO_HAND_REMOVAL_CLAIM not in str(raised.value)
        assert _version_rows(database) == 0

    def test_a_root_swap_during_the_cleanup_backoff_is_refused_before_the_next_unlink(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The ROOT identity is re-proved per attempt, with no link involved.

        The real root is replaced by an ordinary directory (fresh inode) holding
        a same-shaped `sources/` and a same-named victim. Only the root identity
        can refuse, and only because it is re-checked before the retry's unlink.
        """
        record: dict[str, Path] = {}
        _swapping_create(monkeypatch, lambda: None, record)
        _racing_rename(monkeypatch, None)
        victim: dict[str, Path] = {}
        replacement: dict[str, Path] = {}

        def swap() -> None:
            root = library.artifacts.root
            root.rename(root.with_name("artifacts-moved-aside"))
            root.mkdir()
            (root / "sources").mkdir()
            victim["path"] = root / "sources" / record["temporary"].name
            victim["path"].write_bytes(b"// a bystander file, not ours\n")
            replacement["root"] = root

        state = _unlink_once_then_swap(monkeypatch, swap)

        with pytest.raises(StrategyLibraryArtifactPublicationError) as raised:
            _publish(library)

        assert state["calls"] == 1, "no second unlink attempt may run"
        assert not os.path.islink(str(replacement["root"]))
        assert os.path.isjunction(str(replacement["root"])) is False
        assert victim["path"].read_bytes() == b"// a bystander file, not ours\n"
        assert (
            library.artifacts.root.with_name("artifacts-moved-aside")
            / "sources"
            / record["temporary"].name
        ).is_file()
        assert _CLEANUP_REFUSED in str(raised.value)
        assert _version_rows(database) == 0

    def test_a_transient_unlink_failure_still_retries_when_nothing_changes(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The per-attempt proof must not cost the ordinary transient retry."""
        record: dict[str, Path] = {}
        _swapping_create(monkeypatch, lambda: None, record)
        _racing_rename(monkeypatch, None)
        state = _unlink_once_then_swap(monkeypatch, lambda: None)

        with pytest.raises(PermissionError, match="simulated denied replace"):
            _publish(library)

        assert state["calls"] == 2, "the transient failure must be retried once"
        assert not record["temporary"].exists()
        assert list(library.artifacts.root.rglob("*.tmp")) == []
        assert _version_rows(database) == 0

    def test_a_cleanup_failure_on_a_denied_rename_is_reported_with_its_path(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        attempts = _racing_rename(monkeypatch, None)
        _fail_private_temporary_unlink(monkeypatch)

        with pytest.raises(StrategyLibraryArtifactPublicationError) as raised:
            _publish(library)

        assert attempts["rename"] == strategy_library._RENAME_ATTEMPTS
        message = str(raised.value)
        assert ".tmp" in message
        assert str(library.artifacts.root) in message
        assert "no version row" in message
        assert _NO_HAND_REMOVAL_CLAIM not in message
        assert _version_rows(database) == 0
        assert library.artifacts.source_path(sha256_hex(SOURCE)).exists() is False

    def test_a_cleanup_failure_while_adopting_a_winner_is_reported_with_its_path(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        attempts = _racing_rename(monkeypatch, SOURCE)
        _fail_private_temporary_unlink(monkeypatch)

        with pytest.raises(StrategyLibraryArtifactPublicationError) as raised:
            _publish(library)

        assert attempts["rename"] == 1
        assert ".tmp" in str(raised.value)
        assert _NO_HAND_REMOVAL_CLAIM not in str(raised.value)
        assert _version_rows(database) == 0


class TestManagedArtifacts:
    def test_the_source_is_recoverable_byte_for_byte(self, library: StrategyLibrary) -> None:
        published = _publish(library)

        assert published.source_sha256 == sha256_hex(SOURCE)
        assert library.recover_version_source("v-001") == SOURCE

    def test_the_blob_is_content_addressed_so_identical_bytes_share_one_file(
        self, library: StrategyLibrary
    ) -> None:
        _publish(library)
        library.repository.register_strategy(
            library_strategy_id="20260923-audcad-h1-turtle-donchian-002",
            name="Turtle Donchian (AUDCAD)",
            description="same source, another market",
            created_at_utc=CREATED_AT,
        )
        second = library.publish_version(
            manifest=_manifest(
                version_id="v-002",
                strategy_id="20260923-audcad-h1-turtle-donchian-002",
            ),
            source_bytes=SOURCE,
            registration_request_id="request-002",
            created_at_utc=CREATED_AT,
        )
        files = _artifact_files(library.artifacts.root)

        assert second.source_sha256 == sha256_hex(SOURCE)
        assert [path.name for path in files] == [sha256_hex(SOURCE)]

    def test_publication_leaves_no_temporary_file_behind(self, library: StrategyLibrary) -> None:
        _publish(library)

        assert list(library.artifacts.root.rglob("*.tmp")) == []

    def test_a_missing_blob_is_refused(self, library: StrategyLibrary) -> None:
        published = _publish(library)
        library.artifacts.source_path(published.source_sha256).unlink()

        with pytest.raises(StrategyLibraryArtifactMissingError):
            library.recover_version_source("v-001")

    def test_an_altered_blob_is_refused(self, library: StrategyLibrary) -> None:
        published = _publish(library)
        library.artifacts.source_path(published.source_sha256).write_bytes(b"// tampered\n")

        with pytest.raises(StrategyLibraryArtifactIntegrityError):
            library.recover_version_source("v-001")

    def test_recovery_refuses_an_unknown_version(self, library: StrategyLibrary) -> None:
        with pytest.raises(StrategyLibraryNotFoundError):
            library.recover_version_source("v-absent")

    def test_publication_refuses_bytes_that_do_not_match_the_manifest(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        with pytest.raises(StrategyLibraryArtifactIntegrityError, match="does not describe"):
            library.publish_version(
                manifest=_manifest(),
                source_bytes=b"// different bytes than the manifest names\n",
                registration_request_id=REQUEST,
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 0
        assert _artifact_files(library.artifacts.root) == []

    @pytest.mark.parametrize(
        "digest",
        ("not-a-digest", "../../etc/passwd", "", "../" + "a" * 64, "A" * 64),
    )
    def test_a_blob_digest_that_is_not_hexadecimal_is_refused(
        self, library: StrategyLibrary, digest: str
    ) -> None:
        with pytest.raises(StrategyLibraryContractError):
            library.artifacts.source_path(digest)


class TestInterruptedPublication:
    def test_an_interruption_before_the_transaction_leaves_no_visible_version(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _interrupt(**_kwargs: object) -> None:
            raise KeyboardInterrupt("simulated interruption before the database transaction")

        monkeypatch.setattr(library.repository, "register_version", _interrupt)
        with pytest.raises(KeyboardInterrupt):
            _publish(library)
        monkeypatch.undo()

        digest = sha256_hex(SOURCE)
        assert library.artifacts.source_path(digest).is_file()
        assert _version_rows(database) == 0
        assert library.artifacts.load_source(digest) == SOURCE

    def test_a_refused_transaction_leaves_the_blob_unreferenced_and_no_partial_row(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        """A failure INSIDE the transaction rolls back every row, keeping the blob.

        The blob is deliberately NOT cleaned up: unreferenced bytes are the
        documented, allowed outcome of an interrupted publication, and history
        is never deleted automatically to tidy one away.
        """
        digest = sha256_hex(SOURCE)

        with pytest.raises(StrategyLibraryContractError, match="is not registered"):
            library.publish_version(
                manifest=_manifest(strategy_id="20260923-nzdusd-h1-turtle-donchian-003"),
                source_bytes=SOURCE,
                registration_request_id=REQUEST,
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 0
        assert library.artifacts.load_source(digest) == SOURCE

    def test_a_retry_after_an_interruption_converges_on_one_version(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _interrupt(**_kwargs: object) -> None:
            raise KeyboardInterrupt("simulated interruption before the database transaction")

        monkeypatch.setattr(library.repository, "register_version", _interrupt)
        with pytest.raises(KeyboardInterrupt):
            _publish(library)
        monkeypatch.undo()

        published = _publish(library)

        assert published.created is True
        assert _version_rows(database) == 1
        assert library.recover_version_source("v-001") == SOURCE


# --- canonical digests and contracts --------------------------------------


class TestManifestIdentity:
    def test_dependency_order_does_not_change_the_manifest_digest(self) -> None:
        first = LibraryDependency(path="Include/RTB/StrategyContext.mqh", sha256=_KERNEL_HASH)
        second = LibraryDependency(path="Include/RTB/TradeKernel.mqh", sha256="b" * 64)
        left = _manifest(dependencies=LibraryDependencyManifest("1.0.0", (first, second)))
        right = _manifest(dependencies=LibraryDependencyManifest("1.0.0", (second, first)))

        assert version_manifest_sha256(left) == version_manifest_sha256(right)
        assert left.dependencies.dependencies[0].path < left.dependencies.dependencies[1].path

    def test_supported_input_order_and_numeric_spelling_converge(self) -> None:
        integer = LibrarySupportedInput(
            name="InpMagicNumber", kind="integer", required=True, minimum=1, maximum=99
        )
        numeric = LibrarySupportedInput(
            name="InpRiskUsd", kind="float", required=True, minimum=0.01, maximum=50.0
        )
        rewritten = LibrarySupportedInput(
            name="InpMagicNumber", kind="integer", required=True, minimum=1.0, maximum=99.0
        )
        left = _manifest(supported_inputs=(integer, numeric))
        right = _manifest(supported_inputs=(numeric, integer))
        respelled = _manifest(supported_inputs=(rewritten, numeric))

        assert version_manifest_sha256(left) == version_manifest_sha256(right)
        assert version_manifest_sha256(left) == version_manifest_sha256(respelled)

    def test_a_changed_dependency_digest_changes_the_manifest_digest(self) -> None:
        baseline = _manifest()
        changed = _manifest(
            dependencies=_dependency_manifest(
                extra=(LibraryDependency(path="Include/RTB/TradeKernel.mqh", sha256="c" * 64),)
            )
        )
        same_path_new_hash = _manifest(
            dependencies=LibraryDependencyManifest(
                kernel_version="1.0.0",
                dependencies=(
                    LibraryDependency(path="Include/RTB/StrategyContext.mqh", sha256="d" * 64),
                ),
            )
        )

        assert version_manifest_sha256(baseline) != version_manifest_sha256(changed)
        assert version_manifest_sha256(baseline) != version_manifest_sha256(same_path_new_hash)

    def test_a_changed_kernel_version_changes_the_manifest_digest(self) -> None:
        baseline = _manifest()
        changed = _manifest(dependencies=_dependency_manifest(kernel_version="2.0.0"))

        assert version_manifest_sha256(baseline) != version_manifest_sha256(changed)

    @pytest.mark.parametrize("kind", ("integer",))
    def test_integer_bounds_above_two_to_the_fifty_third_stay_exact_and_distinct(
        self, library: StrategyLibrary, kind: str
    ) -> None:
        """Two distinct >2**53 integer bounds must NOT share a digest.

        Casting an integer bound to `float` collapses 2**53 + 1 and 2**53 + 3
        onto one value, and two genuinely different supported-input contracts
        would then canonicalize to one identity -- a retry would be accepted (or
        refused) against the wrong contract.
        """

        def manifest_with(maximum: int) -> LibraryVersionManifest:
            return _manifest(
                supported_inputs=(
                    LibrarySupportedInput(
                        name="InpMagicNumber",
                        kind=kind,
                        required=True,
                        minimum=1,
                        maximum=maximum,
                    ),
                )
            )

        first = manifest_with(2**53 + 1)
        second = manifest_with(2**53 + 3)
        stored = version_manifest_payload(first).supported_inputs_json

        assert version_manifest_sha256(first) != version_manifest_sha256(second)
        assert isinstance(first.supported_inputs[0].maximum, int)
        assert first.supported_inputs[0].maximum == 2**53 + 1
        assert '"maximum":9007199254740993' in stored
        assert "9007199254740992" not in stored
        # The exact integer survives the whole persist-and-read-back path.
        _publish(library, manifest=first)
        record = library.repository.get_version("v-001")
        assert record is not None
        assert isinstance(record.manifest.supported_inputs[0].maximum, int)
        assert record.manifest.supported_inputs[0].maximum == 2**53 + 1
        assert record.supported_inputs_json == stored
        assert record.manifest_json == version_manifest_payload(first).manifest_json

    def test_a_float_bound_is_still_a_float_and_an_integral_spelling_converges(self) -> None:
        spelled_as_int = _manifest(
            supported_inputs=(
                LibrarySupportedInput(
                    name="InpRiskUsd", kind="float", required=True, minimum=1, maximum=50.0
                ),
            )
        )
        spelled_as_float = _manifest(
            supported_inputs=(
                LibrarySupportedInput(
                    name="InpRiskUsd", kind="float", required=True, minimum=1.0, maximum=50.0
                ),
            )
        )

        assert version_manifest_sha256(spelled_as_int) == version_manifest_sha256(spelled_as_float)
        assert isinstance(spelled_as_int.supported_inputs[0].minimum, float)

    def test_the_provenance_digest_participates_in_the_manifest_digest(self) -> None:
        baseline = _manifest()
        with_provenance = _manifest(provenance_sha256="e" * 64)

        assert version_manifest_sha256(baseline) != version_manifest_sha256(with_provenance)

    def test_the_stored_document_reproduces_the_manifest_digest(
        self, library: StrategyLibrary
    ) -> None:
        published = _publish(library)
        payload = version_manifest_payload(published.version.manifest)
        stored = library.repository.get_version("v-001")

        assert stored is not None
        assert payload.manifest_json == stored.manifest_json
        assert sha256_hex(stored.manifest_json.encode()) == stored.manifest_sha256
        assert stored.manifest_sha256 == published.version.manifest_sha256
        assert stored.manifest == published.version.manifest

    def test_the_dependency_and_supported_input_digests_are_stored_and_bound(
        self, library: StrategyLibrary
    ) -> None:
        stored = _publish(library).version

        assert sha256_hex(stored.dependencies_json.encode()) == stored.dependencies_sha256
        assert sha256_hex(stored.supported_inputs_json.encode()) == stored.supported_inputs_sha256
        # Migration 086 also ties each stored digest to the manifest carrying it.
        assert stored.manifest_json.count(stored.dependencies_sha256) == 1
        assert stored.manifest_json.count(stored.supported_inputs_sha256) == 1


class TestContractRefusals:
    @pytest.mark.parametrize(
        "dependencies,inputs",
        (
            (
                LibraryDependencyManifest(
                    kernel_version="1.0.0",
                    dependencies=(LibraryDependency(path="/abs/kernel.mqh", sha256=_KERNEL_HASH),),
                ),
                _inputs(),
            ),
            (
                LibraryDependencyManifest(
                    kernel_version="1.0.0",
                    dependencies=(
                        LibraryDependency(path="../../escape.mqh", sha256=_KERNEL_HASH),
                    ),
                ),
                _inputs(),
            ),
            (
                LibraryDependencyManifest(
                    kernel_version="1.0.0",
                    dependencies=(LibraryDependency(path="Include/RTB/A.mqh", sha256="zz"),),
                ),
                _inputs(),
            ),
            (
                LibraryDependencyManifest(
                    kernel_version="1.0.0",
                    dependencies=(
                        LibraryDependency(path="Include/RTB/A.mqh", sha256=_KERNEL_HASH),
                        LibraryDependency(path="Include/RTB/A.mqh", sha256="b" * 64),
                    ),
                ),
                _inputs(),
            ),
            (LibraryDependencyManifest(kernel_version="", dependencies=()), _inputs()),
            (
                _dependency_manifest(),
                (LibrarySupportedInput(name="InpX", kind="percentage", required=True),),
            ),
            (
                _dependency_manifest(),
                (
                    LibrarySupportedInput(
                        name="InpX", kind="integer", required=True, minimum=5, maximum=1
                    ),
                ),
            ),
            (
                _dependency_manifest(),
                (LibrarySupportedInput(name="InpX", kind="string", required=True, minimum=1.0),),
            ),
            (
                _dependency_manifest(),
                (
                    LibrarySupportedInput(
                        name="InpX", kind="integer", required=True, minimum=1.5
                    ),
                ),
            ),
            (
                _dependency_manifest(),
                (
                    LibrarySupportedInput(
                        name="InpX", kind="float", required=True, minimum=float("nan")
                    ),
                ),
            ),
            (
                _dependency_manifest(),
                (
                    LibrarySupportedInput(
                        name="InpX", kind="float", required=True, maximum=float("inf")
                    ),
                ),
            ),
            (
                _dependency_manifest(),
                (
                    LibrarySupportedInput(name="InpX", kind="float", required=True),
                    LibrarySupportedInput(name="InpX", kind="float", required=False),
                ),
            ),
        ),
    )
    def test_a_malformed_manifest_is_refused_before_anything_is_written(
        self,
        library: StrategyLibrary,
        database: sqlite3.Connection,
        dependencies: LibraryDependencyManifest,
        inputs: tuple[LibrarySupportedInput, ...],
    ) -> None:
        manifest = LibraryVersionManifest(
            library_strategy_id=STRATEGY,
            version_id="v-001",
            description="malformed",
            source_sha256=sha256_hex(SOURCE),
            dependencies=dependencies,
            supported_inputs=inputs,
        )

        with pytest.raises(StrategyLibraryContractError):
            library.publish_version(
                manifest=manifest,
                source_bytes=SOURCE,
                registration_request_id=REQUEST,
                created_at_utc=CREATED_AT,
            )

        assert _version_rows(database) == 0
        assert _artifact_files(library.artifacts.root) == []

    @pytest.mark.parametrize(
        "value",
        (
            {"InpRiskUsd": float("nan")},
            {"InpRiskUsd": float("inf")},
            {1: "non-string key"},
            ("not", "a", "mapping"),
        ),
    )
    def test_an_effective_input_record_that_is_not_canonical_json_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection, value: object
    ) -> None:
        _publish(library)

        with pytest.raises(StrategyLibraryContractError):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs=value,  # type: ignore[arg-type]
                created_at_utc=CREATED_AT,
            )

        assert _link_rows(database) == 0

    @pytest.mark.parametrize("identifier", ("v 1", "v/1", "vñ1"))
    def test_an_identity_that_is_not_path_free_ascii_is_refused(
        self, identifier: str
    ) -> None:
        manifest = _manifest()
        tampered = LibraryVersionManifest(
            library_strategy_id=manifest.library_strategy_id,
            version_id=identifier,
            description=manifest.description,
            source_sha256=manifest.source_sha256,
            dependencies=manifest.dependencies,
            supported_inputs=manifest.supported_inputs,
        )

        with pytest.raises(StrategyLibraryContractError):
            normalize_version_manifest(tampered)


def test_canonical_object_json_is_sorted_and_refuses_non_finite() -> None:
    assert canonical_object_json({"b": 1, "a": 2}, field="inputs") == '{"a":2,"b":1}'

    with pytest.raises(StrategyLibraryContractError):
        canonical_object_json({"a": float("nan")}, field="inputs")


def test_the_supported_input_kinds_are_a_closed_codebase_owned_set() -> None:
    assert LIBRARY_INPUT_KINDS == ("boolean", "float", "integer", "string")


# --- immutability of a changed algorithm or dependency set ----------------


class TestVersionImmutability:
    def test_a_changed_algorithm_is_a_new_version_and_the_original_survives(
        self, library: StrategyLibrary
    ) -> None:
        first = _publish(library)
        changed_source = SOURCE + b"// a materially changed entry rule\n"
        second = library.publish_version(
            manifest=_manifest(version_id="v-002", source=changed_source),
            source_bytes=changed_source,
            registration_request_id="request-002",
            created_at_utc=CREATED_AT,
        )

        assert second.version.manifest_sha256 != first.version.manifest_sha256
        assert library.recover_version_source("v-001") == SOURCE
        assert library.recover_version_source("v-002") == changed_source
        assert [record.version_id for record in library.repository.list_versions(STRATEGY)] == [
            "v-001",
            "v-002",
        ]

    def test_a_changed_dependency_set_keeps_the_original_dependencies_resolvable(
        self, library: StrategyLibrary
    ) -> None:
        first = _publish(library)
        upgraded = library.publish_version(
            manifest=_manifest(
                version_id="v-002",
                dependencies=_dependency_manifest(
                    kernel_version="2.0.0",
                    extra=(LibraryDependency(path="Include/RTB/TradeKernel.mqh", sha256="f" * 64),),
                ),
            ),
            source_bytes=SOURCE,
            registration_request_id="request-002",
            created_at_utc=CREATED_AT,
        )

        original = library.repository.get_version("v-001")
        assert original is not None
        assert original.manifest.dependencies.kernel_version == "1.0.0"
        assert len(original.manifest.dependencies.dependencies) == 1
        assert upgraded.version.manifest.dependencies.kernel_version == "2.0.0"
        assert len(upgraded.version.manifest.dependencies.dependencies) == 2
        assert first.version.manifest_sha256 == original.manifest_sha256

    def test_an_altered_stored_manifest_is_refused_on_read(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        published = _publish(library)
        # Migration 086's write-once triggers make any of this unreachable
        # through a sanctioned writer, and its CHECKs still hold here -- the
        # tamper below only rewrites the manifest's own `description`, which no
        # CHECK ties to the column (deliberately: SQLite's JSON re-rendering
        # cannot be assumed byte-identical to the canonical Python encoding for
        # arbitrary free text). The read path is therefore what refuses it.
        stripped = _rewrite_manifest(published.version.manifest_json, {"description": "tampered"})
        database.execute("DROP TRIGGER strategy_library_versions_no_update")
        database.execute(
            "UPDATE strategy_library_versions SET manifest_json = ?, manifest_sha256 = ?",
            (stripped, sha256_hex(stripped.encode())),
        )
        database.commit()

        with pytest.raises(StrategyLibraryIntegrityError):
            library.repository.get_version("v-001")

    def test_an_altered_stored_dependency_document_is_refused_on_read(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        published = _publish(library)
        # Same shape as above, one level down: the manifest's EMBEDDED
        # dependency manifest is rewritten, so the row still satisfies every
        # schema CHECK while its two copies of the dependency set disagree.
        rewritten = _rewrite_manifest(
            published.version.manifest_json,
            {"dependencies": {"dependencies": [], "kernel_version": "9.9.9"}},
        )
        database.execute("DROP TRIGGER strategy_library_versions_no_update")
        database.execute(
            "UPDATE strategy_library_versions SET manifest_json = ?, manifest_sha256 = ?",
            (rewritten, sha256_hex(rewritten.encode())),
        )
        database.commit()

        with pytest.raises(StrategyLibraryIntegrityError):
            library.repository.get_version("v-001")


# --- evaluation links -----------------------------------------------------


class TestEvaluationLinks:
    def test_a_link_pins_the_version_manifest_digest(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        published = _publish(library)
        registered = library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={"InpMagicNumber": 900001, "InpRiskUsd": 50.0},
            created_at_utc=CREATED_AT,
            symbol="AUDCAD",
            timeframe="H1",
            native_result_reference="candidate:20260923-audcad-h1-turtle-donchian-002-c001",
        )

        assert registered.created is True
        assert registered.link.version_id == "v-001"
        assert registered.link.manifest_sha256 == published.version.manifest_sha256
        assert registered.link.effective_inputs_json == (
            '{"InpMagicNumber":900001,"InpRiskUsd":50.0}'
        )
        assert (
            sha256_hex(registered.link.effective_inputs_json.encode())
            == registered.link.effective_inputs_sha256
        )
        assert _link_rows(database) == 1

    def test_an_identical_link_replay_is_a_no_op_and_a_conflicting_one_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        first = library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={"InpMagicNumber": 900001},
            created_at_utc=CREATED_AT,
            symbol="AUDCAD",
            timeframe="H1",
        )
        replay = library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={"InpMagicNumber": 900001},
            created_at_utc=CREATED_AT,
            symbol="AUDCAD",
            timeframe="H1",
        )
        assert replay.created is False
        assert replay.link.effective_inputs_sha256 == first.link.effective_inputs_sha256

        with pytest.raises(StrategyLibraryConflictError, match="different identity"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={"InpMagicNumber": 900002},
                created_at_utc=CREATED_AT,
                symbol="AUDCAD",
                timeframe="H1",
            )

        assert _link_rows(database) == 1

    def test_a_link_refuses_a_version_that_is_not_registered(
        self, library: StrategyLibrary
    ) -> None:
        with pytest.raises(StrategyLibraryNotFoundError):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-absent",
                effective_inputs={},
                created_at_utc=CREATED_AT,
            )

    def test_a_link_cannot_pin_a_foreign_manifest_digest(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)

        with pytest.raises(sqlite3.IntegrityError, match="must pin its version manifest"):
            database.execute(
                "INSERT INTO strategy_library_evaluation_links (evaluation_link_id, version_id, "
                "manifest_sha256, effective_inputs_json, effective_inputs_sha256, created_at_utc) "
                "VALUES ('link-001','v-001',?, '{}', ?, ?)",
                ("0" * 64, sha256_hex(b"{}"), CREATED_AT),
            )

    def test_links_are_recoverable_from_the_native_candidate_identity(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        published = _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        candidate_row_id = _make_candidate(database, campaign_row_id, "audcad-c001")
        library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={"InpMagicNumber": 900001},
            created_at_utc=CREATED_AT,
            campaign_id=campaign_row_id,
            candidate_id=candidate_row_id,
            symbol="AUDCAD",
            timeframe="H1",
        )

        links = library.repository.evaluation_links_for_candidate(candidate_row_id)

        assert [link.evaluation_link_id for link in links] == ["link-001"]
        assert links[0].manifest_sha256 == published.version.manifest_sha256
        assert library.repository.list_evaluation_links("v-001") == links
        assert library.repository.list_evaluation_links("v-002") == ()
        # Native identity is only ever READ: no library row is written into a
        # native table by this feature.
        assert database.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1

    def test_a_link_refuses_native_identities_that_disagree(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        first_campaign = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        other_campaign = _make_campaign(database, "20260923-nzdusd-h1-turtle-donchian")
        foreign_candidate = _make_candidate(database, other_campaign, "nzdusd-c001")

        with pytest.raises(StrategyLibraryContractError, match="belongs to campaign row"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={"InpMagicNumber": 900001},
                created_at_utc=CREATED_AT,
                campaign_id=first_campaign,
                candidate_id=foreign_candidate,
            )

        assert _link_rows(database) == 0

    def test_a_link_may_name_a_campaign_on_its_own(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        """Campaign context without design/candidate is complete, not partial."""
        _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")

        registered = library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={},
            created_at_utc=CREATED_AT,
            campaign_id=campaign_row_id,
            symbol="AUDCAD",
            timeframe="H1",
        )

        assert registered.created is True
        assert registered.link.design_id is None
        assert registered.link.candidate_id is None

    @pytest.mark.parametrize("named", ("design_id", "candidate_id"))
    def test_a_link_refuses_a_design_or_candidate_without_its_campaign(
        self, library: StrategyLibrary, database: sqlite3.Connection, named: str
    ) -> None:
        _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        candidate_row_id = _make_candidate(database, campaign_row_id, "audcad-c001")
        _make_minted_design(
            database,
            campaign_row_id=campaign_row_id,
            candidate_row_id=candidate_row_id,
            design_id="20260923-audcad-h1-turtle-donchian-design-001",
        )
        identity = {
            "design_id": "20260923-audcad-h1-turtle-donchian-design-001",
            "candidate_id": candidate_row_id,
        }

        with pytest.raises(StrategyLibraryContractError, match="partial native identity"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={},
                created_at_utc=CREATED_AT,
                **{named: identity[named]},
            )

        assert _link_rows(database) == 0

    def test_a_link_accepts_a_design_and_the_candidate_it_actually_minted(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        candidate_row_id = _make_candidate(database, campaign_row_id, "audcad-c001")
        _make_minted_design(
            database,
            campaign_row_id=campaign_row_id,
            candidate_row_id=candidate_row_id,
            design_id="20260923-audcad-h1-turtle-donchian-design-001",
        )

        registered = library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={"InpMagicNumber": 900001},
            created_at_utc=CREATED_AT,
            campaign_id=campaign_row_id,
            design_id="20260923-audcad-h1-turtle-donchian-design-001",
            candidate_id=candidate_row_id,
            symbol="AUDCAD",
            timeframe="H1",
        )

        assert registered.created is True
        assert registered.link.design_id == (
            "20260923-audcad-h1-turtle-donchian-design-001"
        )
        assert registered.link.candidate_id == candidate_row_id

    def test_a_link_refuses_a_candidate_that_is_not_the_designs_minted_candidate(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        minted_candidate = _make_candidate(database, campaign_row_id, "audcad-c001")
        _make_minted_design(
            database,
            campaign_row_id=campaign_row_id,
            candidate_row_id=minted_candidate,
            design_id="20260923-audcad-h1-turtle-donchian-design-001",
        )
        other_candidate = _make_candidate(database, campaign_row_id, "audcad-c002")

        with pytest.raises(StrategyLibraryContractError, match="is not the candidate minted from"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={},
                created_at_utc=CREATED_AT,
                campaign_id=campaign_row_id,
                design_id="20260923-audcad-h1-turtle-donchian-design-001",
                candidate_id=other_candidate,
            )

        assert _link_rows(database) == 0

    def test_a_link_refuses_a_design_that_never_minted_a_candidate(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        candidate_row_id = _make_candidate(database, campaign_row_id, "audcad-c001")
        StrategyDesignRepository(database).draft(
            campaign_id=campaign_row_id,
            design_id="20260923-audcad-h1-turtle-donchian-design-002",
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(StrategyLibraryContractError, match="is not the candidate minted from"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={},
                created_at_utc=CREATED_AT,
                campaign_id=campaign_row_id,
                design_id="20260923-audcad-h1-turtle-donchian-design-002",
                candidate_id=candidate_row_id,
            )

        assert _link_rows(database) == 0

    def test_a_link_refuses_an_unknown_native_design_or_candidate(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")

        with pytest.raises(StrategyLibraryContractError, match="is not registered"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={},
                created_at_utc=CREATED_AT,
                campaign_id=campaign_row_id,
                design_id="20260923-audcad-h1-turtle-donchian-design-404",
            )

        with pytest.raises(StrategyLibraryContractError, match="is not registered"):
            library.repository.register_evaluation_link(
                evaluation_link_id="link-001",
                version_id="v-001",
                effective_inputs={},
                created_at_utc=CREATED_AT,
                campaign_id=campaign_row_id,
                candidate_id=9999,
            )

        assert _link_rows(database) == 0

    def test_the_database_refuses_the_same_native_identity_violations(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        """The migration-086 trigger holds against raw SQL that skips the repository."""
        published = _publish(library)
        campaign_row_id = _make_campaign(database, "20260923-audcad-h1-turtle-donchian")
        other_campaign = _make_campaign(database, "20260923-nzdusd-h1-turtle-donchian")
        candidate_row_id = _make_candidate(database, campaign_row_id, "audcad-c001")
        _make_minted_design(
            database,
            campaign_row_id=campaign_row_id,
            candidate_row_id=candidate_row_id,
            design_id="20260923-audcad-h1-turtle-donchian-design-001",
        )
        foreign_candidate = _make_candidate(database, other_campaign, "nzdusd-c001")
        statement = (
            "INSERT INTO strategy_library_evaluation_links (evaluation_link_id, version_id, "
            "manifest_sha256, campaign_id, design_id, candidate_id, effective_inputs_json, "
            "effective_inputs_sha256, created_at_utc) VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?)"
        )
        digest = published.version.manifest_sha256
        attempts = (
            ("link-001", None, "20260923-audcad-h1-turtle-donchian-design-001", None),
            ("link-002", None, None, candidate_row_id),
            ("link-003", other_campaign, None, candidate_row_id),
            (
                "link-004",
                campaign_row_id,
                "20260923-audcad-h1-turtle-donchian-design-001",
                foreign_candidate,
            ),
        )
        for link_id, campaign, design, candidate in attempts:
            with pytest.raises(sqlite3.IntegrityError, match="native identities must agree"):
                database.execute(
                    statement,
                    (link_id, "v-001", digest, campaign, design, candidate,
                     sha256_hex(b"{}"), CREATED_AT),
                )
            database.rollback()

        assert _link_rows(database) == 0


# --- write-once protection at the raw-database layer ----------------------


class TestWriteOnceProtection:
    def test_every_library_table_refuses_update_delete_and_identity_reuse(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        library.repository.register_evaluation_link(
            evaluation_link_id="link-001",
            version_id="v-001",
            effective_inputs={"InpMagicNumber": 900001},
            created_at_utc=CREATED_AT,
        )
        version_values = _stored_version_parameters(database)
        version_insert = ", ".join("?" for _ in _VERSION_COLUMNS)
        statements = (
            ("UPDATE strategy_library_strategies SET name='x'", (), "write-once"),
            ("DELETE FROM strategy_library_strategies", (), "write-once"),
            ("UPDATE strategy_library_versions SET description='x'", (), "write-once"),
            ("DELETE FROM strategy_library_versions", (), "write-once"),
            (
                "INSERT OR REPLACE INTO strategy_library_versions "
                f"({', '.join(_VERSION_COLUMNS)}) VALUES ({version_insert})",
                version_values,
                "identity is write-once",
            ),
            (
                "INSERT OR REPLACE INTO strategy_library_versions (id, "
                f"{', '.join(_VERSION_COLUMNS)}) VALUES (1, {version_insert})",
                version_values,
                "identity is write-once",
            ),
            ("UPDATE strategy_library_evaluation_links SET symbol='x'", (), "write-once"),
            ("DELETE FROM strategy_library_evaluation_links", (), "write-once"),
            (
                "INSERT OR REPLACE INTO strategy_library_evaluation_links (evaluation_link_id, "
                "version_id, manifest_sha256, effective_inputs_json, effective_inputs_sha256, "
                "created_at_utc) VALUES ('link-001','v-001',?, '{}', ?, ?)",
                (version_values[11], sha256_hex(b"{}"), CREATED_AT),
                "identity is write-once",
            ),
        )
        for statement, parameters, message in statements:
            with pytest.raises(sqlite3.IntegrityError, match=message):
                database.execute(statement, parameters)
            database.rollback()

        assert _version_rows(database) == 1
        assert _link_rows(database) == 1

    def test_a_non_positive_rowid_cannot_be_planted_and_the_guard_stays_qualified(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        """The `NEW.<rowid alias> > 0` arm is load-bearing and present.

        Two independent structural facts are checked here. First, the tables'
        own `CHECK (id > 0)` refuses a planted non-positive rowid outright.
        Second, every `*_no_reinsert` guard nevertheless carries the
        `NEW.id > 0` qualifier, which is what makes an insert that OMITS the
        rowid (`NEW.id` is SQLite's `-1` placeholder in a BEFORE INSERT
        trigger) ignore the rowid arm instead of matching on it -- the exact
        denial migration 028 repaired elsewhere in this schema.
        """
        for table in (
            "strategy_library_strategies",
            "strategy_library_versions",
            "strategy_library_evaluation_links",
        ):
            guard = database.execute(
                "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",
                (f"{table}_no_reinsert",),
            ).fetchone()
            assert guard is not None
            assert "NEW.id > 0" in guard[0]

        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            database.execute(
                "INSERT INTO strategy_library_strategies "
                "(id, library_strategy_id, name, description, created_at_utc) "
                "VALUES (-1, 'planted', 'planted', 'planted', ?)",
                (CREATED_AT,),
            )
        database.rollback()

        report = audit_non_positive_rowids(database)
        assert report.verdict == "clean"
        assert "strategy_library_strategies" in report.immune

        registered = library.repository.register_strategy(
            library_strategy_id="20260923-audcad-h1-turtle-donchian-002",
            name="Turtle Donchian (AUDCAD)",
            description="sanctioned insert after a refused planted row",
            created_at_utc=CREATED_AT,
        )
        assert registered.created is True

    @pytest.mark.parametrize(
        "column",
        ("manifest_sha256", "dependencies_sha256", "supported_inputs_sha256"),
    )
    def test_a_hash_that_does_not_describe_its_json_column_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection, column: str
    ) -> None:
        _publish(library)
        parameters = dict(
            zip(
                _VERSION_COLUMNS,
                _stored_version_parameters(database),
                strict=True,
            )
        )
        parameters["version_id"] = "v-002"
        parameters["registration_request_id"] = "request-002"
        parameters[column] = "0" * 64

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                f"INSERT INTO strategy_library_versions ({', '.join(_VERSION_COLUMNS)}) "
                f"VALUES ({', '.join('?' for _ in _VERSION_COLUMNS)})",
                tuple(parameters[name] for name in _VERSION_COLUMNS),
            )

    def test_a_manifest_missing_a_key_it_must_pin_is_refused(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        parameters = _stored_version_parameters(database)
        stripped = '{"manifest_version":1}'

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO strategy_library_versions (version_id, library_strategy_id, "
                "registration_request_id, description, source_sha256, dependencies_json, "
                "dependencies_sha256, supported_inputs_json, supported_inputs_sha256, "
                "provenance_sha256, manifest_json, manifest_sha256, created_at_utc) "
                "VALUES ('v-002', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    parameters[1],
                    "request-002",
                    parameters[3],
                    parameters[4],
                    parameters[5],
                    parameters[6],
                    parameters[7],
                    parameters[8],
                    parameters[9],
                    stripped,
                    sha256_hex(stripped.encode()),
                    parameters[12],
                ),
            )


# --- migration coverage ---------------------------------------------------


class TestMigration086:
    def test_migration_086_is_appended_to_the_append_only_tuple(self) -> None:
        versions = [version for version, _ in MIGRATIONS]

        assert versions == sorted(versions)
        assert 86 in dict(MIGRATIONS)
        assert latest_version() >= 86

    def test_a_previous_version_database_upgrades_to_the_clean_bootstrap_schema(
        self, tmp_path: Path
    ) -> None:
        previous_path = tmp_path / "previous.db"
        fresh_path = tmp_path / "fresh.db"
        previous = sqlite3.connect(previous_path)
        try:
            apply_migrations(previous, target_version=latest_version() - 1)
        finally:
            previous.close()

        upgraded = db.connect(previous_path)
        fresh = db.connect(fresh_path)
        try:
            assert current_version(upgraded) == latest_version()
            assert current_version(fresh) == latest_version()
            assert _canonical_schema_sha256(upgraded) == _canonical_schema_sha256(fresh)
            for conn in (upgraded, fresh):
                assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert verify_migration_attestation(conn).verdict == "verified"
                assert audit_non_positive_rowids(conn).verdict == "clean"
                assert conn.execute(
                    "SELECT source FROM schema_migrations WHERE version=86"
                ).fetchone() == ("executed",)
                assert {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ("
                        "'strategy_library_strategies','strategy_library_versions',"
                        "'strategy_library_evaluation_links','strategy_library_pending_reuses')"
                    )
                } == {
                    "strategy_library_strategies",
                    "strategy_library_versions",
                    "strategy_library_evaluation_links",
                    "strategy_library_pending_reuses",
                }
                assert {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger' "
                        "AND name LIKE 'strategy_library_%'"
                    )
                } == {
                    "strategy_library_strategies_no_update",
                    "strategy_library_strategies_no_delete",
                    "strategy_library_strategies_no_reinsert",
                    "strategy_library_versions_no_update",
                    "strategy_library_versions_no_delete",
                    "strategy_library_versions_no_reinsert",
                    "strategy_library_evaluation_links_no_update",
                    "strategy_library_evaluation_links_no_delete",
                    "strategy_library_evaluation_links_no_reinsert",
                    "strategy_library_evaluation_links_manifest_pin",
                    "strategy_library_evaluation_links_native_identity",
                    "strategy_library_registration_pending_no_update",
                    "strategy_library_registration_pending_no_delete",
                    "strategy_library_registration_pending_no_reinsert",
                    "strategy_library_technical_evidence_no_update",
                    "strategy_library_technical_evidence_no_delete",
                    "strategy_library_technical_evidence_no_reinsert",
                    "strategy_library_technical_evidence_binds_version",
                    "strategy_library_native_semantic_attestations_no_update",
                    "strategy_library_native_semantic_attestations_no_delete",
                    "strategy_library_native_semantic_attestations_no_reinsert",
                    "strategy_library_native_smoke_receipts_no_update",
                    "strategy_library_native_smoke_receipts_no_delete",
                    "strategy_library_native_smoke_receipts_no_reinsert",
                    "strategy_library_native_smoke_receipts_subject",
                    "strategy_library_native_smoke_receipts_observation_requires_claim",
                    "strategy_library_pending_reuses_no_update",
                    "strategy_library_pending_reuses_no_delete",
                    "strategy_library_pending_reuses_no_reinsert",
                    "strategy_library_pending_reuses_subject",
                }
        finally:
            upgraded.close()
            fresh.close()

    def test_the_library_tables_are_strict_and_store_no_source_path(
        self, library: StrategyLibrary, database: sqlite3.Connection
    ) -> None:
        _publish(library)
        for table in (
            "strategy_library_strategies",
            "strategy_library_versions",
            "strategy_library_evaluation_links",
        ):
            row = database.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            assert row is not None
            assert "STRICT" in row[0]

        columns = {
            row[1] for row in database.execute("PRAGMA table_info(strategy_library_versions)")
        }
        assert columns.isdisjoint({"path", "source_path", "blob_path", "artifact_path"})


def test_a_library_strategy_record_is_an_immutable_value_object() -> None:
    record = LibraryStrategyRecord(
        id=1,
        library_strategy_id=STRATEGY,
        name="Turtle Donchian",
        description="Long-only H1 channel breakout",
        created_at_utc=CREATED_AT,
    )
    same = LibraryStrategyRecord(
        id=1,
        library_strategy_id=STRATEGY,
        name="Turtle Donchian",
        description="Long-only H1 channel breakout",
        created_at_utc=CREATED_AT,
    )

    assert record == same
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.name = "changed"  # type: ignore[misc]
