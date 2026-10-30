"""Unit coverage for the shared-catalogue origin registry (AC1, registry half).

`rtb.strategy_library.origins` is driven DIRECTLY, with real temporary SQLite
files and real temporary artifact roots, never through the publication service:
the registry is an independent boundary and must hold whether or not a
publication layer calls it. The database is an ORDINARY EMPTY SQLite file: a
genuine main database with a real path and identity, which is all the contract
reads, so nothing is migrated, seeded or copied and only this module's own
temporary files are ever removed.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import rtb.strategy_library.origins as origins_module
from rtb.strategy_library.origins import (
    ORIGINS_DIRECTORY,
    OriginRegistration,
    OriginRegistrationError,
    register_origin,
)


def test_workspace_binding_public_contract(tmp_path: Path) -> None:
    from rtb.strategy_library.catalogue_origins import resolve_origin_workspace
    from rtb.strategy_library.origins import register_origin_workspace

    root = tmp_path / "artifacts"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    conn = sqlite3.connect(str(tmp_path / "database.db"))
    try:
        origin = register_origin(conn=conn, artifact_root=root)
        assert origin is not None
        before = origin.descriptor_path.read_bytes()
        assert resolve_origin_workspace(artifact_root=root, origin_key=origin.origin_key) is None
        assert not (root / "workspace-origins").exists()
        assert (
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
            == workspace
        )
        binding = root / "workspace-origins" / f"{origin.origin_key}.json"
        saved = binding.read_bytes()
        assert (
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
            == workspace
        )
        assert binding.read_bytes() == saved
        assert origin.descriptor_path.read_bytes() == before
        assert (
            resolve_origin_workspace(artifact_root=root, origin_key=origin.origin_key) == workspace
        )
        other = tmp_path / "other"
        other.mkdir()
        with pytest.raises(OriginRegistrationError):
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=other)
        assert binding.read_bytes() == saved
    finally:
        conn.close()


@pytest.mark.parametrize("bad", [b'null', b'{"origin_key":1,"origin_key":2}', b' ' * 4097])
def test_workspace_binding_corruption_refuses_without_repair(tmp_path: Path, bad: bytes) -> None:
    from rtb.strategy_library.catalogue_origins import (
        CatalogueOriginError,
        resolve_origin_workspace,
    )
    from rtb.strategy_library.origins import register_origin_workspace

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    root = tmp_path / "artifacts"
    with sqlite3.connect(str(tmp_path / "database.db")) as conn:
        register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
        origin = register_origin(conn=conn, artifact_root=root)
        binding = root / "workspace-origins" / f"{origin.origin_key}.json"
        binding.write_bytes(bad)
        with pytest.raises(CatalogueOriginError, match="workspace binding is unusable"):
            resolve_origin_workspace(artifact_root=root, origin_key=origin.origin_key)
        with pytest.raises(OriginRegistrationError):
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
        assert binding.read_bytes() == bad


def test_invalid_workspace_refuses_before_creating_registry(tmp_path: Path) -> None:
    from rtb.strategy_library.origins import register_origin_workspace

    root = tmp_path / "artifacts"
    with sqlite3.connect(str(tmp_path / "database.db")) as conn:
        with pytest.raises(
            OriginRegistrationError, match="workspace directory could not be inspected"
        ):
            register_origin_workspace(
                conn=conn, artifact_root=root, workspace_root=tmp_path / "missing"
            )
        assert not root.exists()
        assert conn.total_changes == 0


def test_workspace_replacement_is_unavailable(tmp_path: Path) -> None:
    from rtb.strategy_library.catalogue_origins import (
        CatalogueOriginError,
        resolve_origin_workspace,
    )
    from rtb.strategy_library.origins import register_origin_workspace

    root = tmp_path / "artifacts"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with sqlite3.connect(str(tmp_path / "database.db")) as conn:
        register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
        origin = register_origin(conn=conn, artifact_root=root)
        workspace.rename(tmp_path / "old-workspace")
        workspace.mkdir()
        with pytest.raises(CatalogueOriginError, match="workspace binding is unusable"):
            resolve_origin_workspace(artifact_root=root, origin_key=origin.origin_key)


def test_concurrent_first_workspace_binding_never_overwrites_winner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rtb.strategy_library.catalogue_origins import resolve_origin_workspace
    from rtb.strategy_library.origins import register_origin_workspace

    root = tmp_path / "artifacts"
    first, winner = tmp_path / "first", tmp_path / "winner"
    first.mkdir()
    winner.mkdir()
    real_identity = origins_module._workspace_identity
    calls = 0
    with sqlite3.connect(str(tmp_path / "database.db")) as conn:
        def interleave(path: Path):
            nonlocal calls
            result = real_identity(path)
            if path == first:
                calls += 1
                if calls == 2:
                    register_origin_workspace(conn=conn, artifact_root=root, workspace_root=winner)
            return result

        monkeypatch.setattr(origins_module, "_workspace_identity", interleave)
        with pytest.raises(OriginRegistrationError):
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=first)
        origin = register_origin(conn=conn, artifact_root=root)
        assert resolve_origin_workspace(artifact_root=root, origin_key=origin.origin_key) == winner


def test_concurrent_identical_workspace_binding_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rtb.strategy_library.origins import register_origin_workspace

    root, workspace = tmp_path / "artifacts", tmp_path / "workspace"
    workspace.mkdir()
    real_publish = origins_module._publish_workspace_exclusively
    invoked = False
    with sqlite3.connect(str(tmp_path / "database.db")) as conn:
        def interleave(descriptor: Path, payload: bytes) -> bool:
            nonlocal invoked
            if not invoked:
                invoked = True
                assert register_origin_workspace(
                    conn=conn, artifact_root=root, workspace_root=workspace
                ) == workspace
            return real_publish(descriptor, payload)

        monkeypatch.setattr(origins_module, "_publish_workspace_exclusively", interleave)
        assert register_origin_workspace(
            conn=conn, artifact_root=root, workspace_root=workspace
        ) == workspace


def test_workspace_alias_refused_before_registry_creation(tmp_path: Path) -> None:
    from rtb.strategy_library.origins import register_origin_workspace

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    alias = tmp_path / "alias"
    try:
        os.symlink(workspace, alias, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks unavailable on this host")
    root = tmp_path / "artifacts"
    with sqlite3.connect(str(tmp_path / "database.db")) as conn:
        with pytest.raises(OriginRegistrationError, match="link or reparse"):
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=alias)
        assert not root.exists()
        assert conn.total_changes == 0


def test_workspace_read_refuses_replaced_origin_database(tmp_path: Path) -> None:
    from rtb.strategy_library.catalogue_origins import (
        CatalogueOriginError,
        resolve_origin_workspace,
    )
    from rtb.strategy_library.origins import register_origin_workspace

    root, workspace = tmp_path / "artifacts", tmp_path / "workspace"
    workspace.mkdir()
    database = tmp_path / "database.db"
    with sqlite3.connect(str(database)) as conn:
        register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
        origin = register_origin(conn=conn, artifact_root=root)
    conn.close()
    database.rename(tmp_path / "old.db")
    with sqlite3.connect(str(database)):
        pass
    with pytest.raises(CatalogueOriginError, match="not the file it was registered from"):
        resolve_origin_workspace(artifact_root=root, origin_key=origin.origin_key)


@pytest.mark.parametrize("kind", ("file", "symlink"))
def test_invalid_workspace_registry_does_not_publish_origin(tmp_path: Path, kind: str) -> None:
    from rtb.strategy_library.origins import register_origin_workspace

    root = tmp_path / "artifacts"
    root.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    destination = root / "workspace-origins"
    outside = tmp_path / "outside"
    if kind == "file":
        destination.write_bytes(b"unchanged")
    else:
        outside.mkdir()
        try:
            os.symlink(outside, destination, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("directory symlinks unavailable on this host")
    before = destination.read_bytes() if kind == "file" else tuple(outside.iterdir())
    conn = sqlite3.connect(str(tmp_path / "database.db"))
    try:
        with pytest.raises(OriginRegistrationError):
            register_origin_workspace(conn=conn, artifact_root=root, workspace_root=workspace)
        after = destination.read_bytes() if kind == "file" else tuple(outside.iterdir())
        assert after == before
        assert not (root / "origins").exists()
        assert conn.total_changes == 0
    finally:
        conn.close()


_RED_SHAPES = ("json_null", "schema_version_bool")
"""Shapes the CURRENT reader ACCEPTS and must refuse: this unit's RED witnesses."""

_CONTROL_SHAPES = ("malformed_json", "different_origin", "extraneous_key", "schema_version_string")
"""Shapes the current reader already refuses; kept so a fix cannot regress them."""


def _register(conn: sqlite3.Connection, tmp_path: Path) -> OriginRegistration:
    registration = register_origin(conn=conn, artifact_root=tmp_path / "library-artifacts")
    assert isinstance(registration, OriginRegistration)
    return registration


def _tampered(descriptor: Path, shape: str) -> bytes:
    """The descriptor's own content with exactly one thing changed."""
    document = json.loads(descriptor.read_text(encoding="utf-8"))
    if shape == "json_null":
        return b"null"
    if shape == "malformed_json":
        return b'{"schema_version":'
    if shape == "schema_version_bool":
        document["schema_version"] = True
    elif shape == "schema_version_string":
        document["schema_version"] = "1"
    elif shape == "extraneous_key":
        document["unexpected"] = "value"
    elif shape == "different_origin":
        document["origin_key"] = "a" * 64
    else:  # pragma: no cover - a typo in a parametrization
        raise AssertionError(f"unknown shape {shape!r}")
    return json.dumps(document).encode("utf-8")


@pytest.fixture
def registered(tmp_path: Path):
    """One registered origin, with its connection still open for the next call."""
    conn = sqlite3.connect(str(tmp_path / "registry.db"))
    try:
        yield conn, _register(conn, tmp_path)
    finally:
        conn.close()


class TestTheRegistryContract:
    """What one durable database must produce, and what it must never produce."""

    def test_a_durable_main_registers_one_descriptor_beside_its_own_file(
        self, registered, tmp_path: Path
    ) -> None:
        conn, registration = registered
        descriptor = registration.descriptor_path
        reported = Path(conn.execute("PRAGMA database_list").fetchone()[2])

        assert descriptor.parent == tmp_path / "library-artifacts" / ORIGINS_DIRECTORY
        assert descriptor.name == f"{registration.origin_key}.json"
        assert len(registration.origin_key) == 64
        assert registration.file_index > 0
        assert Path(registration.database_path).resolve() == reported.resolve()
        assert json.loads(descriptor.read_text(encoding="utf-8")) == registration.to_document()
        assert list(descriptor.parent.iterdir()) == [descriptor]

    def test_a_replayed_registration_keeps_the_descriptor_byte_identical(
        self, registered, tmp_path: Path
    ) -> None:
        conn, registration = registered
        before = registration.descriptor_path.read_bytes()

        again = _register(conn, tmp_path)

        assert again.to_document() == registration.to_document()
        assert registration.descriptor_path.read_bytes() == before

    def test_an_in_memory_database_registers_nothing(self, tmp_path: Path) -> None:
        conn = sqlite3.connect(":memory:")
        root = tmp_path / "library-artifacts"
        try:
            assert register_origin(conn=conn, artifact_root=root) is None
        finally:
            conn.close()

        assert not (root / ORIGINS_DIRECTORY).exists()


class TestAnExistingDescriptorThisModuleCannotVouchFor:
    """An unreadable or non-v1 reference is refused and its bytes are kept."""

    @pytest.mark.parametrize("shape", _RED_SHAPES + _CONTROL_SHAPES)
    def test_an_unvouched_descriptor_is_refused_and_left_untouched(
        self, registered, tmp_path: Path, shape: str
    ) -> None:
        conn, registration = registered
        descriptor = registration.descriptor_path
        descriptor.write_bytes(_tampered(descriptor, shape))
        tampered = descriptor.read_bytes()

        with pytest.raises(OriginRegistrationError):
            register_origin(conn=conn, artifact_root=tmp_path / "library-artifacts")

        assert descriptor.read_bytes() == tampered


class TestADescriptorReachableByMoreThanOneName:
    """The LEAF gets the alias refusal the path applies; hardlink, symlink if host allows."""

    @pytest.mark.parametrize("kind", ("hardlink", "symlink"))
    def test_an_aliased_descriptor_is_refused_and_no_name_is_mutated(
        self, registered, tmp_path: Path, kind: str
    ) -> None:
        conn, registration = registered
        descriptor = registration.descriptor_path
        target = tmp_path / f"descriptor-{kind}.json"
        target.write_bytes(descriptor.read_bytes())
        descriptor.unlink()  # this fixture's own file, never a shared one
        try:
            if kind == "hardlink":
                os.link(target, descriptor)
            else:
                os.symlink(target, descriptor)
        except (OSError, NotImplementedError):
            pytest.skip(f"this host cannot create a {kind}")
        expected = target.read_bytes()
        with pytest.raises(OriginRegistrationError):
            register_origin(conn=conn, artifact_root=tmp_path / "library-artifacts")

        assert target.read_bytes() == expected
        assert descriptor.exists()


def test_an_aliased_origin_directory_keeps_its_existing_refusal(tmp_path: Path) -> None:
    """The write side refuses an aliased component; this unit changes none of it."""
    conn = sqlite3.connect(str(tmp_path / "registry.db"))
    try:
        root = tmp_path / "library-artifacts"
        outside = tmp_path / "outside"
        outside.mkdir()
        root.mkdir(parents=True)
        try:
            os.symlink(outside, root / ORIGINS_DIRECTORY, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("this host cannot create a directory symlink")

        with pytest.raises(OriginRegistrationError):
            register_origin(conn=conn, artifact_root=root)

        assert list(outside.iterdir()) == []
    finally:
        conn.close()


def test_a_zero_file_index_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An identity that cannot tell two databases apart is refused, not claimed."""
    conn = sqlite3.connect(str(tmp_path / "registry.db"))
    real_stat = os.stat
    database = os.path.normcase(os.path.abspath(str(tmp_path / "registry.db")))

    def zero_index(path: object, *args: object, **kwargs: object) -> object:
        info = real_stat(path, *args, **kwargs)
        if os.path.normcase(os.path.abspath(str(path))) != database:
            return info
        return SimpleNamespace(
            st_mode=info.st_mode, st_nlink=info.st_nlink, st_dev=info.st_dev, st_ino=0
        )
    monkeypatch.setattr(origins_module.os, "stat", zero_index)
    try:
        with pytest.raises(OriginRegistrationError):
            register_origin(conn=conn, artifact_root=tmp_path / "library-artifacts")
    finally:
        conn.close()


def test_the_descriptor_read_is_bounded_never_unlimited(
    registered, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader must never ask for "the rest of the file" (a `-1` read).

    The REQUESTED size is asserted: an unlimited read lets whatever wrote the
    descriptor decide this process's allocation.
    """
    conn, registration = registered
    real_fdopen = os.fdopen
    recorded: list[MagicMock] = []

    def fdopen(fd: int, mode: str) -> MagicMock:
        handle = MagicMock(wraps=real_fdopen(fd, mode))
        handle.__enter__.return_value = handle
        handle.__exit__.return_value = False
        recorded.append(handle)
        return handle

    monkeypatch.setattr(origins_module.os, "fdopen", fdopen)
    assert _register(conn, tmp_path).to_document() == registration.to_document()

    sizes = [call.args[0] for call in recorded[0].read.call_args_list]
    assert sizes and min(sizes) > 0


@pytest.mark.parametrize(("overshoot", "refused"), ((0, False), (1, True)))
def test_the_descriptor_byte_ceiling_is_exact(
    registered, tmp_path: Path, overshoot: int, refused: bool
) -> None:
    """The ceiling plus zero is still this reference; plus one is refused unmutated.

    Whitespace is not content, so padding to exactly the ceiling is accepted and
    one byte past it is refused without the file being written, truncated or
    replaced.
    """
    conn, registration = registered
    descriptor = registration.descriptor_path
    base = descriptor.read_bytes()
    ceiling = origins_module._MAX_DESCRIPTOR_BYTES
    descriptor.write_bytes(base + b" " * (ceiling + overshoot - len(base)))
    padded = descriptor.read_bytes()

    if refused:
        with pytest.raises(OriginRegistrationError):
            register_origin(conn=conn, artifact_root=tmp_path / "library-artifacts")
    else:
        assert _register(conn, tmp_path).to_document() == registration.to_document()

    assert descriptor.read_bytes() == padded


def test_a_descriptor_with_no_usable_file_index_is_refused(
    registered, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`0 == 0` must never be enough to accept an existing reference as its own.

    The custody comparison is preceded by a usable-identity check on both sides of
    the open, so an index that cannot distinguish two files is refused.
    """
    conn, registration = registered
    descriptor = registration.descriptor_path
    untouched = descriptor.read_bytes()
    real_lstat = os.lstat

    def zero_file_index(path: object, *args: object, **kwargs: object) -> object:
        info = real_lstat(path, *args, **kwargs)
        if Path(str(path)) != descriptor:
            return info
        return SimpleNamespace(
            st_mode=info.st_mode, st_nlink=1, st_size=info.st_size,
            st_reparse_tag=0, st_dev=0, st_ino=0,
        )

    monkeypatch.setattr(origins_module.os, "lstat", zero_file_index)

    with pytest.raises(OriginRegistrationError):
        register_origin(conn=conn, artifact_root=tmp_path / "library-artifacts")

    assert descriptor.read_bytes() == untouched
