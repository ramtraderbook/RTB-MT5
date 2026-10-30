"""Trusted shared-catalogue origin references for durable library databases.

Feature `automatic-strategy-catalogue`, work unit AC1. A publication made from a
durable SQLite database records WHERE that database is, so a catalogue reader
served from a different database can find it without merging, copying or
ATTACHing anything. Nothing is copied: the reference is the canonical main-file
path beside the file's physical identity, and the opaque key is derived from
both, so a substituted or aliased database cannot inherit a version.

STDLIB ONLY, deliberately. The read side will import the DTO below, and this
module must never drag the publication writer, `rtb.tester` or `rtb.flow` into
that process; it writes no ORM state and migrates nothing.

WHAT THE CHECKS ARE AND ARE NOT. Link components, multi-link files, a missing or
unusable physical identity and an identity that changes while the reference is
prepared are all REFUSED rather than followed, and the descriptor is written
atomically so a concurrent reader never observes a partial one. No
descriptor-relative (open-by-handle) primitive is used, so a redirect that
appears and disappears entirely between two checks is not claimed to be
impossible: this is cooperative custody, not filesystem isolation.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

__all__ = ["ORIGINS_DIRECTORY", "OriginRegistration", "OriginRegistrationError", "register_origin"]

ORIGINS_DIRECTORY = "origins"
"""The directory, under the library artifact root, that holds origin references."""

_SCHEMA_VERSION = 1

_MAX_DESCRIPTOR_BYTES = 4096
"""The largest descriptor this module will read: a v1 reference is ~hundreds.

An explicit ceiling sized BEFORE any allocation, so a descriptor grown by anything
else cannot decide how much memory this reader spends on it.
"""


class OriginRegistrationError(RuntimeError):
    """A trusted durable origin could not be registered; nothing may be claimed."""


@dataclass(frozen=True, slots=True)
class OriginRegistration:
    """One registered origin reference: the value the read side reuses.

    `database_path` is canonical (absolute, physically resolved, case-normalized
    on Windows) and `device`/`file_index` are the physical identity read from the
    file itself, so an origin names ONE database rather than a string that
    happens to resolve to one today.
    """

    origin_key: str
    database_path: str
    device: int
    file_index: int
    descriptor_path: Path

    def to_document(self) -> dict[str, object]:
        """The exact v1 reference document a registration writes."""
        return _v1_document(
            origin_key=self.origin_key,
            database_path=self.database_path,
            device=self.device,
            file_index=self.file_index,
        )


def _v1_document(
    *, origin_key: str, database_path: str, device: int, file_index: int
) -> dict[str, object]:
    """The strict v1 reference document: no timestamp and no research row content.

    Deterministic BY CONSTRUCTION, since the same database always produces the
    same bytes. That is what makes a replayed registration a no-op instead of an
    ever-growing log of events, and why no clock is read here at all.
    """
    return {
        "database_identity": {"device": device, "file_index": file_index},
        "database_path": database_path,
        "origin_key": origin_key,
        "schema_version": _SCHEMA_VERSION,
    }


def _main_database_file(conn: sqlite3.Connection) -> Path | None:
    """The main database FILE this connection actually opened, or `None`.

    Asked of SQLite itself, never of a caller: `PRAGMA database_list` names the
    file the connection is really using, so no supplied, API-selected or
    remembered path can stand in for it. An in-memory database reports an EMPTY
    main filename, which is the honest "there is no durable origin here" answer
    and not a failure.
    """
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error as exc:
        raise OriginRegistrationError(
            "the publication database could not report its main file"
        ) from exc
    for row in rows:
        if row[1] == "main":
            name = row[2]
            return Path(name) if isinstance(name, str) and name else None
    raise OriginRegistrationError("the publication connection reports no main database")


def _is_link_like(info: os.stat_result) -> bool:
    """Whether one directory entry is a link, a junction or another reparse point.

    `S_ISLNK` covers POSIX symlinks and Windows symbolic links. A Windows
    JUNCTION is visible ONLY through its reparse tag -- `os.path.islink()` is
    blind to one, measured on the platform of record, where creating one needs no
    elevated privilege either. Where a platform reports no tag at all, NT fails
    CLOSED rather than assuming the entry is ordinary, because assuming is how a
    redirect becomes a read.
    """
    if stat.S_ISLNK(info.st_mode):
        return True
    tag = getattr(info, "st_reparse_tag", None)
    if tag is None:
        return os.name == "nt"
    return bool(tag)


def _reject_alias_components(path: Path) -> None:
    """Refuse a link anywhere between the filesystem anchor and `path`.

    Every EXISTING component is examined with `lstat`, so a symlinked ancestor on
    POSIX and a junctioned one on Windows are refused rather than followed into
    an arbitrary target -- which is the substitution this reference exists to
    make visible instead of inheriting. Components that do not exist yet (the
    origin directory before it is created) are skipped: they cannot hide
    anything.
    """
    chain = [Path(os.path.abspath(str(path)))]
    while chain[-1].parent != chain[-1]:
        chain.append(chain[-1].parent)
    for component in reversed(chain):
        try:
            info = os.lstat(component)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise OriginRegistrationError(
                "a component of a trusted origin path could not be inspected"
            ) from exc
        if _is_link_like(info):
            raise OriginRegistrationError(
                "a link or reparse point is in the way of a trusted origin path"
            )


def _canonical_database_path(database: Path) -> str:
    """The canonical text of one main database file, after the link refusal.

    The FILE is refused when it is a link or reparse point. Its ambient ancestry
    is not walked here: `realpath` plus the physical identity already neutralize
    a substituted ancestor, while a junctioned `%LOCALAPPDATA%` is a legitimate
    configuration this reference must not turn into a false visibility fault.
    The WRITE side below keeps the full ancestry walk, which is where an alias
    could actually redirect bytes this module creates.
    """
    try:
        info = os.lstat(database)
    except OSError as exc:
        raise OriginRegistrationError(
            "the publication database file could not be inspected"
        ) from exc
    if _is_link_like(info):
        raise OriginRegistrationError(
            "the publication database is a link or reparse point, not a database file"
        )
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(str(database))))
    except OSError as exc:
        raise OriginRegistrationError(
            "the publication database path could not be resolved"
        ) from exc


def _identity(database: Path) -> tuple[int, int]:
    """The physical identity `(device, file_index)` of one main database file.

    Every unusable answer FAILS CLOSED. A non-regular file, a file reachable by
    more than one name (a hard-link alias of another path) and a platform that
    reports no file index are refusals, never a registration carrying a weak
    identity that could not distinguish two databases.
    """
    try:
        info = os.stat(database)
    except OSError as exc:
        raise OriginRegistrationError(
            "the publication database file could not be inspected"
        ) from exc
    if not stat.S_ISREG(info.st_mode):
        raise OriginRegistrationError("the publication database is not a regular file")
    if info.st_nlink != 1:
        raise OriginRegistrationError(
            "the publication database file is reachable by more than one name"
        )
    return _usable_identity(info)


def _origin_key(database_path: str, device: int, file_index: int) -> str:
    """The opaque 64-lowerhex key binding the canonical path AND the identity."""
    material = "\x00".join((database_path, str(device), str(file_index)))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


_V1_KEYS = frozenset({"database_identity", "database_path", "origin_key", "schema_version"})
_V1_IDENTITY_KEYS = frozenset({"device", "file_index"})


def _is_plain_int(value: object) -> bool:
    """`bool` is an `int` in Python; a version or an identity must never be one."""
    return isinstance(value, int) and not isinstance(value, bool)


def _usable_identity(info: os.stat_result) -> tuple[int, int]:
    """The usable `(device, file_index)` of one stat result, or a refusal.

    A missing, zero, negative or non-integer component cannot tell two files
    apart, so it is refused BEFORE any comparison: `0 == 0` would otherwise make
    any two files look like the same one, and an accepted descriptor would then
    vouch for a file it never identified.
    """
    if not _is_plain_int(info.st_dev) or info.st_dev < 0:
        raise OriginRegistrationError("the platform reports no usable device identity")
    if not _is_plain_int(info.st_ino) or info.st_ino <= 0:
        raise OriginRegistrationError("the platform reports no usable file index")
    return info.st_dev, info.st_ino


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """`json` silently keeps the LAST duplicate key; one present is a refusal."""
    document: dict[str, object] = {}
    for key, value in pairs:
        if key in document:
            raise OriginRegistrationError("an existing origin descriptor repeats a key")
        document[key] = value
    return document


def _reject_nonfinite(_token: str) -> object:
    """`json` accepts NaN/Infinity by default; a reference carrying one refuses."""
    raise OriginRegistrationError("an existing origin descriptor is not finite JSON")


def _strict_json(raw: bytes) -> object:
    """Decode strictly: no non-UTF-8, no duplicate key, no non-finite constant."""
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonfinite,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise OriginRegistrationError("an existing origin descriptor is not readable JSON") from exc


def _strict_descriptor(document: object) -> dict[str, object]:
    """Refuse a non-v1 reference BEFORE comparison; `True == 1` in Python.

    An equality-only reader would accept a bool version, so types are settled first.
    """
    if not isinstance(document, dict) or set(document) != _V1_KEYS:
        raise OriginRegistrationError("an existing origin descriptor is not exactly the v1 keys")
    identity = document["database_identity"]
    if not isinstance(identity, dict) or set(identity) != _V1_IDENTITY_KEYS:
        raise OriginRegistrationError("an existing origin descriptor's identity is not v1")
    version = document["schema_version"]
    if not _is_plain_int(version) or version != _SCHEMA_VERSION:
        raise OriginRegistrationError("an existing origin descriptor's version is not 1")
    device, file_index = identity["device"], identity["file_index"]
    if not _is_plain_int(device) or device < 0 or not _is_plain_int(file_index):
        raise OriginRegistrationError("an existing origin descriptor's identity is not int")
    if file_index <= 0:
        raise OriginRegistrationError("an existing origin descriptor's file_index is not positive")
    key = document["origin_key"]
    if not isinstance(key, str) or len(key) != 64 or not set(key) <= set("0123456789abcdef"):
        raise OriginRegistrationError("an existing origin descriptor's origin_key is not hex")
    path = document["database_path"]
    if not isinstance(path, str) or not path:
        raise OriginRegistrationError("an existing origin descriptor's path is not text")
    return document


def _read_existing(descriptor: Path, *, validator=_strict_descriptor) -> object | None:
    """The verified document at `descriptor`, or `None` when the NAME is absent.

    Absent and unusable are DIFFERENT answers: an existing descriptor that is a
    link, a reparse point, reachable by another name, not a regular file, or not
    an exact v1 reference is a refusal -- never an absence to overwrite over and
    never a link whose target gets accepted. Identity and size are re-checked
    after the read, so a swap during it cannot pass as the original.
    """
    try:
        before = os.lstat(descriptor)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise OriginRegistrationError("an existing descriptor could not be inspected") from exc
    if _is_link_like(before) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise OriginRegistrationError("an existing descriptor is not a single regular file")
    before_identity = _usable_identity(before)
    if before.st_size > _MAX_DESCRIPTOR_BYTES:
        raise OriginRegistrationError("an existing origin descriptor exceeds the byte ceiling")
    try:
        handle_fd = os.open(descriptor, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise OriginRegistrationError("an existing descriptor could not be opened") from exc
    try:
        with os.fdopen(handle_fd, "rb") as handle:
            raw = handle.read(_MAX_DESCRIPTOR_BYTES + 1)
            after = os.fstat(handle.fileno())
    except OSError as exc:
        raise OriginRegistrationError("an existing descriptor could not be read") from exc
    if len(raw) > _MAX_DESCRIPTOR_BYTES:
        raise OriginRegistrationError("an existing origin descriptor exceeds the byte ceiling")
    if _usable_identity(after) != before_identity:
        raise OriginRegistrationError("an existing origin descriptor was swapped while read")
    if after.st_size != len(raw):
        raise OriginRegistrationError("an existing origin descriptor changed while read")
    return validator(_strict_json(raw))


def _atomic_write(descriptor: Path, payload: bytes) -> None:
    """Write one descriptor atomically: private temp file, fsync, then one replace.

    Only the temporary file THIS call created is ever removed, and only when the
    replace did not happen; nothing outside is cleaned up, deleted or reset.
    """
    handle_fd, temporary = tempfile.mkstemp(
        dir=str(descriptor.parent), prefix=f".{descriptor.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, descriptor)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


WORKSPACE_ORIGINS_DIRECTORY = "workspace-origins"


def _workspace_identity(path: Path) -> tuple[str, int, int]:
    """Validate an existing directory and its ancestry without following aliases."""
    absolute = Path(os.path.abspath(str(path)))
    _reject_alias_components(absolute)
    try:
        info = os.lstat(absolute)
    except OSError as exc:
        raise OriginRegistrationError("the workspace directory could not be inspected") from exc
    if _is_link_like(info) or not stat.S_ISDIR(info.st_mode):
        raise OriginRegistrationError("the workspace is not a non-aliased directory")
    device, index = _usable_identity(info)
    canonical = os.path.normcase(os.path.realpath(str(absolute)))
    return canonical, device, index


def _strict_workspace(document: object) -> dict[str, object]:
    if not isinstance(document, dict) or set(document) != {
        "schema_version", "origin_key", "workspace_path", "workspace_identity"
    }:
        raise OriginRegistrationError("the workspace binding has invalid keys")
    identity = document["workspace_identity"]
    if not isinstance(identity, dict) or set(identity) != {"device", "file_index"}:
        raise OriginRegistrationError("the workspace binding has invalid identity")
    if (not _is_plain_int(document["schema_version"]) or document["schema_version"] != 1
            or not isinstance(document["origin_key"], str)
            or len(document["origin_key"]) != 64
            or not set(document["origin_key"]) <= set("0123456789abcdef")
            or not isinstance(document["workspace_path"], str)
            or not os.path.isabs(document["workspace_path"])
            or not _is_plain_int(identity["device"]) or identity["device"] < 0
            or not _is_plain_int(identity["file_index"]) or identity["file_index"] <= 0):
        raise OriginRegistrationError("the workspace binding is malformed")
    return document


def _publish_workspace_exclusively(descriptor: Path, payload: bytes) -> bool:
    """Publish complete bytes without replacing a concurrent winner."""
    fd, temporary = tempfile.mkstemp(
        dir=str(descriptor.parent), prefix=f".{descriptor.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, descriptor)
        except FileExistsError:
            return False
        return True
    finally:
        os.unlink(temporary)


def register_origin_workspace(
    *, conn: sqlite3.Connection, artifact_root: str | Path, workspace_root: str | Path
) -> Path:
    """Bind a durable origin to its explicitly configured, existing workspace."""
    canonical, device, index = _workspace_identity(Path(workspace_root))
    database = _main_database_file(conn)
    if database is None:
        raise OriginRegistrationError("an in-memory database has no durable origin")
    database_path = _canonical_database_path(database)
    db_device, db_index = _identity(Path(database_path))
    key = _origin_key(database_path, db_device, db_index)
    root = Path(os.path.abspath(str(artifact_root)))
    directory = root / WORKSPACE_ORIGINS_DIRECTORY
    _reject_alias_components(directory)
    try:
        directory_info = os.lstat(directory)
    except FileNotFoundError:
        directory_info = None
    except OSError as exc:
        raise OriginRegistrationError("the workspace registry could not be inspected") from exc
    if directory_info is not None and not stat.S_ISDIR(directory_info.st_mode):
        raise OriginRegistrationError("the workspace registry is not a directory")
    descriptor = directory / f"{key}.json"
    document = {
        "schema_version": 1,
        "origin_key": key,
        "workspace_path": canonical,
        "workspace_identity": {"device": device, "file_index": index},
    }
    existing = _read_existing(descriptor, validator=_strict_workspace)
    if existing is not None and existing != document:
        raise OriginRegistrationError("the origin already has a different workspace binding")
    registration = register_origin(conn=conn, artifact_root=artifact_root)
    if registration is None or (
        registration.origin_key != key or registration.database_path != database_path
        or (registration.device, registration.file_index) != (db_device, db_index)
    ):
        raise OriginRegistrationError("the origin database changed during registration")
    if existing is None:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            _reject_alias_components(directory)
            if _workspace_identity(Path(canonical)) != (canonical, device, index):
                raise OriginRegistrationError("the workspace changed during registration")
            if _identity(Path(registration.database_path)) != (
                registration.device, registration.file_index
            ):
                raise OriginRegistrationError("the origin database changed during registration")
            payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
            published = _publish_workspace_exclusively(descriptor, payload)
            if not published:
                winner = _read_existing(descriptor, validator=_strict_workspace)
                if winner != document:
                    raise OriginRegistrationError(
                        "the origin already has a different workspace binding"
                    )
        except OSError as exc:
            raise OriginRegistrationError("the workspace binding could not be written") from exc
    if _workspace_identity(Path(canonical)) != (canonical, device, index):
        raise OriginRegistrationError("the workspace changed during registration")
    if _identity(Path(registration.database_path)) != (
        registration.device, registration.file_index
    ):
        raise OriginRegistrationError("the origin database changed during registration")
    if _read_existing(registration.descriptor_path) != registration.to_document():
        raise OriginRegistrationError("the origin descriptor changed during registration")
    if _read_existing(descriptor, validator=_strict_workspace) != document:
        raise OriginRegistrationError("the workspace binding changed during registration")
    return Path(canonical)


def register_origin(
    *, conn: sqlite3.Connection, artifact_root: str | Path
) -> OriginRegistration | None:
    """Register this connection's durable database as a shared catalogue origin.

    Returns `None` -- registering nothing and claiming nothing -- when the
    connection has no durable main file at all, which is an in-memory database.
    Everything else either produces exactly one descriptor at
    `<artifact_root>/origins/<origin_key>.json` or raises
    `OriginRegistrationError`.

    IDEMPOTENT: an existing descriptor for the same key must EQUAL the document
    this call would write, so a replay writes nothing and returns the same
    values, while a descriptor for that key carrying different data is a refusal
    rather than an overwrite. The database's identity is re-read immediately
    before the descriptor is committed, so a file replaced while the reference
    was being prepared cannot be registered under the old identity.
    """
    database = _main_database_file(conn)
    if database is None:
        return None
    database_path = _canonical_database_path(database)
    device, file_index = _identity(Path(database_path))
    origin_key = _origin_key(database_path, device, file_index)
    root = Path(os.path.abspath(str(artifact_root)))
    _reject_alias_components(root)
    origins = root / ORIGINS_DIRECTORY
    try:
        origins.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        raise OriginRegistrationError("the shared origin directory could not be prepared") from exc
    _reject_alias_components(origins)
    descriptor = origins / f"{origin_key}.json"
    registration = OriginRegistration(
        origin_key=origin_key,
        database_path=database_path,
        device=device,
        file_index=file_index,
        descriptor_path=descriptor,
    )
    document = registration.to_document()
    existing = _read_existing(descriptor)
    if existing is not None:
        if existing != document:
            raise OriginRegistrationError(
                "an origin descriptor already exists for this key with different data"
            )
        return registration
    if _identity(Path(database_path)) != (device, file_index):
        raise OriginRegistrationError(
            "the publication database changed while its origin was being registered"
        )
    payload = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    try:
        _atomic_write(descriptor, payload)
    except OSError as exc:
        raise OriginRegistrationError(
            "the origin descriptor could not be written atomically"
        ) from exc
    return registration
