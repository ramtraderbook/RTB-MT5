"""Origin-side primitives for the federated strategy catalogue.

The READ side of feature `automatic-strategy-catalogue` is split in two, and the
PROJECTION contract stays in `rtb.strategy_library.catalogue`, which is still the
module callers import: what the reader never does, why an unusable origin is
partial rather than fatal, why an origin's own schema is checked instead of a
version number, and the layering rules. None of that is restated here.

This module is the half that touches an ORIGIN. It re-derives a reference
against the LIVE file it names, opens it strictly read-only, validates the
tables this build can actually read, and enumerates the registry under a shared
root. Nothing here projects a catalogue answer, and nothing here writes,
migrates, provisions, or merges identity.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import stat
import threading
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from rtb.strategy_library.origins import (
    ORIGINS_DIRECTORY,
    WORKSPACE_ORIGINS_DIRECTORY,
    OriginRegistration,
    OriginRegistrationError,
    _canonical_database_path,
    _identity,
    _is_link_like,
    _main_database_file,
    _origin_key,
    _read_existing,
    _reject_alias_components,
    _strict_workspace,
    _workspace_identity,
)

MAX_ORIGIN_REFERENCES = 2048
"""Maximum external database reads, after verifying the origin references."""

_MAX_REGISTRY_ENTRIES = 4096
"""Separate bound on directory discovery, including non-descriptor entries."""

_DESCRIPTOR_SUFFIX = ".json"
"""The filename suffix `origins.register_origin()` writes, and the only one read.

A private temporary from an interrupted atomic write (`.<name>.<random>.tmp`)
lives in the same directory, so a non-conforming NAME is not a reference and is
skipped. A `<64hex>.json` name of the WRONG TYPE is not skipped: it is resolved
and refused, so a substitution attempt is visible instead of absent.
"""

_SCHEMA_CACHE_LIMIT = 2048
_SCHEMA_CACHE: OrderedDict[tuple, None] = OrderedDict()
_SCHEMA_CACHE_LOCK = threading.Lock()

_BUSY_TIMEOUT_SECONDS = 1.0
"""A bounded wait for the origin's own lock. A catalogue read must not hang a GET."""

_REGISTRY_UNREADABLE = "origin_registry_unreadable"
_REGISTRY_LIMIT = "origin_registry_limit_exceeded"
_REFERENCE_UNUSABLE = "origin_reference_unusable"
_DATABASE_UNAVAILABLE = "origin_database_unavailable"
_SCHEMA_UNUSABLE = "origin_schema_unusable"

_LIBRARY_TABLES = (
    ("strategy_library_strategies", "_STRATEGY_COLUMNS"),
    ("strategy_library_versions", "_VERSION_COLUMNS"),
    ("strategy_library_registration_pending", "_PENDING_COLUMNS"),
    ("strategy_library_technical_evidence", "_EVIDENCE_COLUMNS"),
    ("strategy_library_native_smoke_receipts", "_SMOKE_RECEIPT_COLUMNS"),
)
"""The tables the LISTING projection reads, with the constant defining each.

Named rather than retyped: the SELECT list each entry points at is the same one
the storage layer reads, so this reader cannot ask for a column the repository
does not use. `_DETAIL_TABLES` below joins this set only when a caller asks for
a detail read -- listing a version is not reading its evaluation links.
"""

_DETAIL_TABLES = (("strategy_library_evaluation_links", "_LINK_COLUMNS"),)
"""The sixth table only a DETAIL read selects from; validated when asked for."""


class CatalogueOriginError(RuntimeError):
    """One source cannot be read; the catalogue reports it instead of failing.

    `reason` is a STABLE, PATH-FREE code and is the only part of this fault that
    may reach a projection. The message is for the local log.
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class CatalogueOriginSession:
    """One verified, open, read-only origin: the handle a detail read reuses.

    Yielded by `open_origin()`, which OWNS the connection's whole lifetime --
    the caller never opens, closes or re-checks one. Building the preview service
    is a method rather than a field so this module keeps importing the preview
    graph lazily, exactly as `project_catalogue()` does.
    """

    origin_key: str
    connection: sqlite3.Connection
    artifact_root: Path
    kernel_root: Path

    def preview(self) -> object:
        """The read-only preview service bound to THIS origin's connection.

        Returned as `object` because the concrete type is imported here, not at
        module scope; it is `rtb.strategy_library.preview.StrategyLibraryPreviewService`,
        which is the same type the primary projection uses, so a detail read over
        an origin cannot invent a second contract.
        """
        from rtb.strategy_library.preview import StrategyLibraryPreviewService

        return StrategyLibraryPreviewService(
            self.connection,
            artifact_root=self.artifact_root,
            kernel_root=self.kernel_root,
        )


def resolve_origin(*, artifact_root: str | Path, origin_key: str) -> OriginRegistration:
    """Verify one origin reference against the LIVE file it names.

    Read-only, and the whole check is a RE-DERIVATION: the descriptor must be a
    single regular non-link file carrying exactly the v1 document (its own codec,
    reused from `origins`, including the 4096-byte ceiling); the key must be the
    name it is filed under; the named database must still be a regular single-link
    file whose canonical path and physical identity reproduce that same key.

    A key this reader cannot reproduce is refused, never followed -- which is what
    makes a database replaced behind a reference an `unavailable` source rather
    than a different catalogue silently served in its place.
    """
    if not _is_origin_key(origin_key):
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "an origin key must be 64 lowercase hexadecimal characters"
        )
    root = Path(os.path.abspath(str(artifact_root)))
    descriptor = root / ORIGINS_DIRECTORY / f"{origin_key}{_DESCRIPTOR_SUFFIX}"
    try:
        document = _read_existing(descriptor)
    except OriginRegistrationError as exc:
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "an origin descriptor is not a usable v1 reference"
        ) from exc
    if document is None:
        raise CatalogueOriginError(_REFERENCE_UNUSABLE, "an origin descriptor is not present")
    # `_strict_descriptor` already refused anything but the exact v1 keys and
    # plain-integer identity, so these reads are the validated document.
    stored = document["database_identity"]
    if document["origin_key"] != origin_key:
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "an origin descriptor is not filed under its own key"
        )
    stored_path = str(document["database_path"])
    try:
        canonical = _canonical_database_path(Path(stored_path))
        device, file_index = _identity(Path(canonical))
    except (OriginRegistrationError, ValueError) as exc:
        # The filesystem rejects malformed path strings before it can stat them.
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "the origin database is not a regular single-link file"
        ) from exc
    if (device, file_index) != (stored["device"], stored["file_index"]):
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "the origin database is not the file it was registered from"
        )
    if canonical != stored_path or _origin_key(canonical, device, file_index) != origin_key:
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "the origin reference no longer derives its own key"
        )
    return OriginRegistration(
        origin_key=origin_key,
        database_path=canonical,
        device=device,
        file_index=file_index,
        descriptor_path=descriptor,
    )


def resolve_origin_workspace(*, artifact_root: str | Path, origin_key: str) -> Path | None:
    """Resolve a registered workspace without creating or repairing any state."""
    registration = resolve_origin(artifact_root=artifact_root, origin_key=origin_key)
    directory = Path(os.path.abspath(str(artifact_root))) / WORKSPACE_ORIGINS_DIRECTORY
    try:
        _reject_alias_components(directory)
        document = _read_existing(directory / f"{origin_key}.json", validator=_strict_workspace)
        if document is None:
            return None
        if document["origin_key"] != origin_key:
            raise OriginRegistrationError("workspace binding names a different origin")
        identity = document["workspace_identity"]
        expected = (document["workspace_path"], identity["device"], identity["file_index"])
        if _workspace_identity(Path(document["workspace_path"])) != expected:
            raise OriginRegistrationError(
                "the workspace binding no longer identifies its directory"
            )
        _require_identity(
            registration.database_path, (registration.device, registration.file_index)
        )
        if _workspace_identity(Path(document["workspace_path"])) != expected:
            raise OriginRegistrationError("the workspace changed while its binding was read")
        return Path(document["workspace_path"])
    except OriginRegistrationError as exc:
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "the workspace binding is unusable"
        ) from exc


@contextlib.contextmanager
def open_origin(
    *,
    artifact_root: str | Path,
    kernel_root: str | Path,
    origin_key: str,
    detail: bool = False,
) -> Iterator[CatalogueOriginSession]:
    """Open one verified origin read-only for the duration of the `with` block.

    The ONE owner of an origin connection's lifetime: the reference is verified,
    the connection is opened `mode=ro` with a bounded busy timeout, the schema
    this projection reads is validated, the block runs, and the file's identity
    is re-checked on the way out before the connection is closed. Nothing here
    writes, migrates or provisions -- in particular `<root>/origins` is never
    created, so a GET on a machine that never published leaves no trace.

    `detail=True` additionally requires the evaluation-links table, which the
    listing projection does not read. A caller asking for a version's evaluation
    links must pass it, so a database that cannot answer that question is refused
    up front instead of answering it with an empty list.
    """
    registration = resolve_origin(artifact_root=artifact_root, origin_key=origin_key)
    expected = (registration.device, registration.file_index)
    with _read_only_connection(registration.database_path, expected) as connection:
        _require_cached_library_tables(connection, registration.database_path, detail=detail)
        yield CatalogueOriginSession(
            origin_key=origin_key,
            connection=connection,
            artifact_root=Path(os.path.abspath(str(artifact_root))),
            kernel_root=Path(os.path.abspath(str(kernel_root))),
        )


def _schema_fingerprint(database_path: str, *, detail: bool) -> tuple | None:
    """Fingerprint SQLite data files; an uninspectable file disables reuse.

    The shared-memory WAL index is rebuilt from the database and WAL and may
    change during read-only opens; it cannot change persisted data by itself.
    """
    files = []
    try:
        for suffix in ("", "-wal", "-journal"):
            try:
                info = os.lstat(database_path + suffix)
            except FileNotFoundError:
                if not suffix:
                    return None
                files.append(None)
                continue
            if _is_link_like(info) or not stat.S_ISREG(info.st_mode):
                return None
            files.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                          info.st_ctime_ns, info.st_mode))
    except OSError:
        return None
    return (database_path, detail, _table_requirements(detail=detail), tuple(files))


def _require_cached_library_tables(
    conn: sqlite3.Connection, database_path: str, *, detail: bool
) -> None:
    """Reuse stable successful schema checks; never retain SQLite connections.

    Reference verification, opening and read-only transactions still run per request;
    their connection and projection costs remain. File metadata is cooperative change
    detection, not protection against an adversary restoring timestamps between checks.
    """
    before = _schema_fingerprint(database_path, detail=detail)
    # Establish SQLite's transaction snapshot between matching filesystem checks.
    # A transaction begun but not yet read has no snapshot to validate against.
    try:
        schema_version = conn.execute("PRAGMA schema_version").fetchone()[0]
    except sqlite3.Error as exc:
        # Same refusal the uncached schema check reports for an unreadable schema.
        raise CatalogueOriginError(
            _SCHEMA_UNUSABLE, f"the source schema could not be read: {exc}"
        ) from exc
    if before != _schema_fingerprint(database_path, detail=detail):
        before = None
    # WAL frames may precede commit publication: identical file metadata can
    # correspond to different SQLite snapshots, so bind reuse to the schema cookie.
    cache_key = (before, schema_version) if before is not None else None
    if cache_key is not None:
        with _SCHEMA_CACHE_LOCK:
            if cache_key in _SCHEMA_CACHE:
                _SCHEMA_CACHE.move_to_end(cache_key)
                return
    require_library_tables(conn, detail=detail)
    if before is None or _schema_fingerprint(database_path, detail=detail) != before:
        return
    with _SCHEMA_CACHE_LOCK:
        _SCHEMA_CACHE[cache_key] = None
        _SCHEMA_CACHE.move_to_end(cache_key)
        while len(_SCHEMA_CACHE) > _SCHEMA_CACHE_LIMIT:
            _SCHEMA_CACHE.popitem(last=False)


def require_library_tables(conn: sqlite3.Connection, *, detail: bool = False) -> None:
    """Refuse a database that does not hold the ordinary tables this reader selects from.

    Ordinary `type='table'` rows and the MINIMUM known columns only. A view would
    answer a SELECT and is not what a publication wrote; a column this projection
    does not read may legitimately be missing on an older origin, so it is not
    required. No `user_version` is consulted: an origin is served for the shape
    it actually has, never for a global latest-version claim.
    """
    for table, columns in _table_requirements(detail=detail):
        try:
            row = conn.execute(
                "SELECT type FROM sqlite_schema WHERE name = ?", (table,)
            ).fetchone()
            if row is None or row[0] != "table":
                raise CatalogueOriginError(
                    _SCHEMA_UNUSABLE, f"the source holds no ordinary {table} table"
                )
            present = {str(item[1]) for item in conn.execute(f"PRAGMA table_info({table})")}
        except sqlite3.Error as exc:
            raise CatalogueOriginError(
                _SCHEMA_UNUSABLE, f"the source schema could not be read: {exc}"
            ) from exc
        missing = sorted({name.strip() for name in columns.split(",")} - present)
        if missing:
            raise CatalogueOriginError(
                _SCHEMA_UNUSABLE, f"the source's {table} table is missing {', '.join(missing)}"
            )


def _is_origin_key(value: object) -> bool:
    """Whether `value` is a 64-lowercase-hex origin key and nothing else.

    The same shape `origins._origin_key()` produces, restated here because this
    is the READ gate: it is what makes a selector an opaque key rather than a
    path a request could name.
    """
    return (
        isinstance(value, str)
        and len(value) == 64
        and set(value) <= set("0123456789abcdef")
    )


def _table_requirements(*, detail: bool) -> tuple[tuple[str, str], ...]:
    """The (table, authoritative column list) pairs this projection reads.

    Imported HERE, not at module scope, for two reasons that both matter: the
    storage package must not be an import-time dependency of a reader the API
    composition loads, and the columns must come from the one place that defines
    them. A local copy of the SELECT lists would drift, and the drifted one would
    be this one.
    """
    from rtb.storage import strategy_library as storage

    required = _LIBRARY_TABLES + (_DETAIL_TABLES if detail else ())
    return tuple((table, getattr(storage, constant)) for table, constant in required)


def _enumerate_origins(root: Path) -> tuple[tuple[str, ...], str | None]:
    """Every origin key under `<root>/origins`, bounded, plus a registry fault.

    An ABSENT directory is not a fault: it means nothing durable ever published
    into this shared root, and the primary catalogue is still a complete answer.
    A directory that cannot be inspected, or that is itself a link/reparse point,
    is a REGISTRY fault -- there is no single key to blame, so it is reported
    against `origin_key=None`.

    The ancestry above `<root>` is deliberately NOT walked, matching the reason
    `origins` records for its own read side: a junctioned `%LOCALAPPDATA%` is a
    legitimate configuration, and turning it into a false visibility fault would
    hide a working catalogue. The directory and each descriptor leaf are checked.
    """
    directory = root / ORIGINS_DIRECTORY
    try:
        info = os.lstat(directory)
    except FileNotFoundError:
        return (), None
    except OSError:
        return (), _REGISTRY_UNREADABLE
    if _is_link_like(info) or not stat.S_ISDIR(info.st_mode):
        return (), _REGISTRY_UNREADABLE
    keys: list[str] = []
    try:
        with os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index == _MAX_REGISTRY_ENTRIES:
                    return tuple(sorted(keys)), _REGISTRY_LIMIT
                name = entry.name
                if not name.endswith(_DESCRIPTOR_SUFFIX):
                    continue
                candidate = name[: -len(_DESCRIPTOR_SUFFIX)]
                if not _is_origin_key(candidate):
                    continue
                keys.append(candidate)
    except OSError:
        return (), _REGISTRY_UNREADABLE
    return tuple(sorted(keys)), None


def _primary_identity(conn: sqlite3.Connection) -> tuple[int, int] | None:
    """The physical identity of the database this process serves, or `None`.

    Asked of SQLite itself (`PRAGMA database_list`), so no configured path can
    stand in for it. `None` means "no identity to compare against" -- an
    in-memory primary, or a file whose identity this process cannot establish --
    and it only disables the primary-origin skip. It never disables the catalogue.
    """
    try:
        database = _main_database_file(conn)
        if database is None:
            return None
        return _identity(Path(_canonical_database_path(database)))
    except OriginRegistrationError:
        return None


def _connect_read_only(database_path: str) -> sqlite3.Connection:
    """Open one SQLite file strictly read-only, with a bounded lock wait.

    `mode=ro` is the URI flag that makes a write fail instead of creating a file,
    and it is the whole reason this reader is safe on a database another process
    owns. `immutable=1` is deliberately absent: it asserts the file never changes
    and would hide a live WAL rather than report it.
    """
    try:
        return sqlite3.connect(
            f"{Path(database_path).as_uri()}?mode=ro",
            uri=True,
            isolation_level=None,
            timeout=_BUSY_TIMEOUT_SECONDS,
        )
    except sqlite3.Error as exc:
        raise CatalogueOriginError(
            _DATABASE_UNAVAILABLE, f"the source database could not be opened: {exc}"
        ) from exc


@contextlib.contextmanager
def _read_only_connection(
    database_path: str, expected_identity: tuple[int, int]
) -> Iterator[sqlite3.Connection]:
    """One read transaction whose reads are provably reads, closed afterwards.

    `isolation_level=None` puts the connection in true autocommit so the explicit
    `BEGIN` is the snapshot boundary rather than a driver-managed guess, and
    `query_only` makes a write refuse at the SQLite layer. On the way out the file
    is re-identified -- the reference was verified BEFORE this connection existed,
    and this is the check AFTER the read, so a swap during the read is caught --
    and `total_changes` must still be zero, which is what makes "this projection
    changed nothing" an observation instead of a claim.
    """
    connection = _connect_read_only(database_path)
    try:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        yield connection
        _require_identity(database_path, expected_identity)
        if connection.total_changes != 0:
            raise CatalogueOriginError(
                _DATABASE_UNAVAILABLE, "a catalogue read reported row changes"
            )
    except sqlite3.Error as exc:
        raise CatalogueOriginError(
            _DATABASE_UNAVAILABLE, f"the source database could not be read: {exc}"
        ) from exc
    finally:
        connection.close()


def _require_identity(database_path: str, expected: tuple[int, int]) -> None:
    """Refuse a file whose physical identity is no longer the registered one."""
    try:
        live = _identity(Path(database_path))
    except OriginRegistrationError as exc:
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "the source database is no longer a usable file"
        ) from exc
    if live != expected:
        raise CatalogueOriginError(
            _REFERENCE_UNUSABLE, "the source database changed identity while it was read"
        )
