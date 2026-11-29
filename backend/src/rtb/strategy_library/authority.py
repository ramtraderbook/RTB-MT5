"""Durable, program-owned library version authority (T4a).

A published version must outlive the mission database that minted it, without
copying foreign campaigns, designs or results into a target RUN database and
without freezing its qualification at publication time. Two kinds of record
live under the existing program library root:

- the VERSION IDENTITY, immutable: the verbatim strategy and version rows, the
  provenance document re-derived from the live origin and workspace (its digest
  must equal the version's pinned `provenance_sha256`), the original design
  document and the origin identity. One content-addressed, signed object.
- EVIDENCE SNAPSHOTS, append-only: each export commits one COMPLETE, signed
  snapshot of the version's technical evidence rows, its chain's native smoke
  claims and observations, and its semantic attestation, every row verbatim
  with its origin row id. A snapshot is published as a content-addressed
  object first; only then is a named, signed commit record created
  (`<version_id>.<sequence>.json`, exclusive create via hard link), chained to
  the previous commit's digest. The commit is the completeness boundary: a
  reader sees the previous complete state or the new one, never a hybrid, and
  an interrupted export leaves at most an unreferenced object.

A later export appends a new commit only when its snapshot is a strict superset
of the latest committed one with every committed row byte-identical; an equal
snapshot is a replay (nothing written) and a subset is a stale exporter (nothing
written, the newer commit stands). Anything else -- a changed committed row,
another origin or identity claiming the version, tampered bytes, a missing
referenced object, a broken chain -- refuses before any write.

`load()` rebuilds the qualification with the SAME readers the origin uses
(`newest_technical_evidence`, `native_smoke_check_from_rows`,
`qualification_from_evidence`) over rows ordered by their origin row id, never
by directory order or time, so a later CLAIM or FAIL supersedes an older PASS
exactly as it does in the origin. Without a passing smoke captured, the version
stays unqualified: nothing here relabels or creates a qualification.

SIGNING reuses the program evidence authority policy
(`load_professional_evidence_authority`): writes require it and refuse before
any file is written when it is missing or unusable; reads use the non-creating
probe and refuse when it is absent. No key, configuration or custody change is
made, and verification on another machine without that authority is not
claimed.

SIGNED HEAD RECORDS (`<version_id>.head.<sequence>.json`, one per commit,
write-once and created exclusively like the commits, never replaced) are a
LOWER BOUND on the chain: a head naming a commit that is missing, or a
different commit at its sequence, refuses instead of exposing an older state
(an older PASS). With nothing replaced, a slow writer cannot move it back. `retain()` decodes
the whole batch exactly as `load()` will, and refuses before any write.

PENDING INTENTS (T4b1a, user decision "vamos con B"). Before an origin write
that may LOWER an exported version's qualification -- a native smoke CLAIM, or a
publication refresh -- the caller records a signed intent with `begin_intent()`
(`<version_id>.intent.<sha256 of version and intent key>.json`, created
exclusively, never replaced; the same key again is a replay that writes
nothing, and the same key with other rows is refused). It binds the latest
durable commit at that moment (its sequence and commit digest) and names the
EXACT origin rows (table plus column values) whose committed presence completes
the update. While any intent is unresolved,
`load()` raises `DurableVersionPendingError` instead of presenting the older
qualification; `load(allow_pending=True)` inspects without admitting reuse.

Completion is PROVED, never declared: an intent is resolved exactly when the
latest verified commit's snapshot contains, for every named match, a row whose
origin id is newer than every row of that table in the bound base commit. No
completion record, flag or caller input can clear it, so an unrelated or stale
retain, another intent, or a row that predates the intent cannot resolve it,
and resolution is monotonic (commits only extend). Conservative recovery: an
interrupted `begin_intent()` leaves no intent or one complete intent; an
origin write that never happens, or a retain that fails, leaves the intent
pending (reuse stays blocked) until the exact named rows are committed in the
origin and retained. Nothing here fabricates origin rows or changes how native
qualification is read.

AUTHORED ACCOUNT (T4b2c, user decision "aprobado, A"). A version's risk and lot
bounds are account-currency quantities, bound by the ORIGIN campaign's execution
profile, which a target RUN never reads. `retain()` derives that account from the
origin's committed rows with the ONE shared rule the local preview uses
(`rtb.strategy_library.authored_account`) and attests it once in a separate,
write-once signed record (`<version_id>.account.<sha256 of version and identity
digest>.json`) bound to the version's immutable identity digest and to the
campaign its provenance names. Identity, snapshot, commit, head and intent bytes
are unchanged, and a store without the record stays readable (the account is
then unknown). The prospective record is validated before any write; an equal
record is a replay, another one is refused and never replaced; nothing is
written when the account cannot be established. `load()` verifies every record
of the version and refuses a malformed, foreign, unsigned or misbound one. The
fact states the binding at retain time: profiles and bindings are write-once,
and the origin is not re-read later.

LIMITS, stated exactly. The head detects the loss of the newest commit FILE
alone. It is not whole-store rollback resistance: an actor who removes the
newest commit together with its head record still rolls the readable state
back to an earlier complete commit; that needs
external monotonic state, which is not added here. A head record that could not
be created after a durable commit is missing until the next retain.
Nothing here deletes, and automatic retention after publication and native
smoke (T4b) is not wired yet.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import stat
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from rtb.storage.authored_revisions import (
    AuthoredRevisionBinding,
    AuthoredRevisionRepository,
    authored_revision_sha256,
)
from rtb.storage.authored_revisions import (
    _validate as _validate_revision_binding,
)
from rtb.storage.errors import StorageError
from rtb.storage.evidence import (
    HmacEvidenceAuthority,
    _CompositeEvidenceAuthority,
    load_professional_evidence_authority,
)
from rtb.storage.strategy_library import (
    _ATTESTATION_COLUMNS,
    _EVIDENCE_COLUMNS,
    _SMOKE_RECEIPT_COLUMNS,
    _STRATEGY_COLUMNS,
    _VERSION_COLUMNS,
    LibraryNativeSmokeReceiptRecord,
    LibrarySemanticAttestationRecord,
    LibraryStrategyRecord,
    LibraryTechnicalEvidenceRecord,
    LibraryVersionRecord,
    StrategyLibraryArtifactStore,
    StrategyLibraryAuthorityCommitStore,
    StrategyLibraryAuthorityObjectStore,
    StrategyLibraryConflictError,
    StrategyLibraryError,
    _attestation_record,
    _evidence_record,
    _manifest_sha256_of_json,
    _smoke_receipt_record,
    _strategy_record,
    _version_record,
    newest_technical_evidence,
)
from rtb.strategy_library.authored_account import (
    REQUIRED_MODEL,
    REQUIRED_SCHEMA_VERSION,
    AuthoredAccount,
    derive_authored_account,
)
from rtb.strategy_library.models import TechnicalQualification
from rtb.strategy_library.origins import (
    OriginRegistrationError,
    _canonical_database_path,
    _identity,
    _main_database_file,
    _origin_key,
)

__all__ = [
    "AuthorityCommit",
    "DurableAuthorityError",
    "DurableVersionAuthority",
    "DurableVersionPendingError",
    "DurableVersionView",
    "PendingIntent",
    "RequiredOriginRow",
]

_IDENTITY_KIND = "rtb.library_version_identity/v1"
_SNAPSHOT_KIND = "rtb.library_evidence_snapshot/v1"
_COMMIT_KIND = "rtb.library_authority_commit/v1"
_HEAD_KIND = "rtb.library_authority_head/v1"
_HEAD_ATTEMPTS = 8
_HEAD_BACKOFF_SECONDS = 0.05
_TABLES = ("technical_evidence", "native_smoke_receipts", "semantic_attestations")
_COMMIT_NAME = re.compile(r"^(?P<version>.+?)\.(?P<sequence>\d{8})\.json$")
_HEAD_NAME = re.compile(r"^(?P<version>.+?)\.head\.(?P<sequence>\d{8})\.json$")
_COMMIT_ATTEMPTS = 8
_INTENT_KIND = "rtb.library_authority_intent/v1"
_INTENT_NAME = re.compile(r"^(?P<version>.+?)\.intent\.(?P<digest>[0-9a-f]{64})\.json$")
_INTENT_PURPOSES = frozenset({"native_smoke_claim", "publication_refresh"})
_INTENT_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ACCOUNT_KIND = "rtb.library_authored_account/v1"
_ACCOUNT_KEYS = frozenset({
    "kind", "version_id", "identity_sha256", "campaign_id", "campaign_row_id", "profile_id",
    "profile_sha256", "schema_version", "model", "currency"})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ACCOUNT_RECORD = re.compile(r"^(?P<version>.+?)\.account\..+\.json$")
# An exclusive create's private temporary file, present only while a write is in flight.
_PRIVATE_TEMPORARY = re.compile(r"^\.[0-9a-f]{64}\.[0-9a-f]{16}\.tmp$")
_TABLE_COLUMNS = {
    "technical_evidence": _EVIDENCE_COLUMNS,
    "native_smoke_receipts": _SMOKE_RECEIPT_COLUMNS,
    "semantic_attestations": _ATTESTATION_COLUMNS,
}


# Only known verifier implementations have a safely identifiable complete policy.
_CACHE_LIMIT = 512
_CACHE_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple, tuple[dict[Path, tuple], tuple[str, ...], object]] = OrderedDict()
_DEPENDENCIES: ContextVar[dict[Path, tuple] | None] = ContextVar(
    "durable_load_dependencies", default=None)


def _stamp(path: Path) -> tuple:
    info = path.stat(follow_symlinks=False)
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, getattr(info, "st_file_attributes", 0))


def _record(path: Path) -> None:
    dependencies = _DEPENDENCIES.get()
    if dependencies is not None and path not in dependencies:
        try:
            dependencies[path] = _stamp(path)
        except OSError:
            dependencies[path] = ()  # force a miss without changing the reader's refusal


def _policy_identity(signer) -> tuple | None:
    # A fixed challenge identifies each HMAC key without retaining key material.
    challenge = b"RTB durable cache verifier identity v1"
    if type(signer) is HmacEvidenceAuthority:
        return ("hmac", signer.sign(challenge))
    if type(signer) is _CompositeEvidenceAuthority and all(
        type(item) is HmacEvidenceAuthority for item in signer._verifiers
    ):
        return ("composite", tuple(sorted(item.sign(challenge) for item in signer._verifiers)))
    return None  # unknown/mutable verifier policies cannot safely be cached


def _names(directory: Path) -> tuple[str, ...]:
    with os.scandir(directory) as entries:
        return tuple(sorted(entry.name for entry in entries))


def _still_readable(path: Path) -> None:
    # Open (never read) so a revoked read permission refuses a hit like a full load would.
    os.close(os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0)))


def _unchanged(dependencies: dict[Path, tuple], directory: Path,
               names: tuple[str, ...]) -> bool:
    try:
        if _names(directory) != names:
            return False
        for path, stamp in dependencies.items():
            if _stamp(path) != stamp:
                return False
            if not stat.S_ISDIR(stamp[5]):
                _still_readable(path)
        return True
    except OSError:
        return False


class DurableAuthorityError(StrategyLibraryError):
    """A durable version authority could not be written, read or verified."""


class DurableVersionPendingError(DurableAuthorityError):
    """A signed intent is unresolved: the durable qualification may be superseded."""


@dataclass(frozen=True, slots=True)
class RequiredOriginRow:
    """One origin row an intent waits for: its table and exact column values."""

    table: str
    match: Mapping[str, str | int | None]


@dataclass(frozen=True, slots=True)
class PendingIntent:
    """One verified intent of a version, and whether this call created it."""

    version_id: str
    intent_sha256: str
    intent_key: str
    purpose: str
    base_sequence: int
    required: tuple[RequiredOriginRow, ...]
    created: bool = False


@dataclass(frozen=True, slots=True)
class AuthorityCommit:
    """What one retain/adopt did: the committed sequence and whether it is new."""

    version_id: str
    sequence: int
    created: bool
    snapshot_sha256: str


@dataclass(frozen=True, slots=True)
class DurableVersionView:
    """One verified durable version: identity, ordered evidence and qualification."""

    version_id: str
    sequence: int
    origin_key: str
    strategy: LibraryStrategyRecord
    version: LibraryVersionRecord
    provenance_document: Mapping[str, Any]
    design_json: str
    evidence: tuple[LibraryTechnicalEvidenceRecord, ...]
    smoke_rows: tuple[LibraryNativeSmokeReceiptRecord, ...]
    attestations: tuple[LibrarySemanticAttestationRecord, ...]
    qualification: TechnicalQualification
    pending_intents: tuple[PendingIntent, ...] = ()
    authored_account: AuthoredAccount | None = None
    authored_revision: AuthoredRevisionBinding | None = None


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _envelope(payload: Mapping[str, Any], signer) -> bytes:
    """A signed document: the canonical payload and the signature over exactly it."""
    try:
        signature = signer.sign(_canonical(payload).encode("utf-8"))
    except Exception as exc:  # any signer fault, keeping its cause; nothing was written
        raise DurableAuthorityError(
            f"the evidence authority could not sign ({type(exc).__name__}); nothing was written"
        ) from exc
    return _canonical({"payload": payload, "signature": signature}).encode("utf-8")


def _open_envelope(data: bytes, signer, *, kind: str, what: str) -> dict[str, Any]:
    try:
        document = json.loads(data, parse_constant=lambda _c: (_ for _ in ()).throw(ValueError()))
    except (TypeError, ValueError, UnicodeError) as exc:
        raise DurableAuthorityError(f"the {what} is not a canonical signed document") from exc
    if (not isinstance(document, dict) or set(document) != {"payload", "signature"}
            or _canonical(document).encode("utf-8") != data
            or not isinstance(document["payload"], dict)
            or not isinstance(document["signature"], str)):
        raise DurableAuthorityError(f"the {what} is not a canonical signed document")
    payload = document["payload"]
    if not signer.verify(_canonical(payload).encode("utf-8"), document["signature"]):
        raise DurableAuthorityError(f"the {what} signature does not verify")
    if payload.get("kind") != kind:
        raise DurableAuthorityError(f"the {what} is not a {kind} document")
    return payload


def _columns(text: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in text.split(","))


def _origin_rows(conn: sqlite3.Connection, version_id: str) -> dict[str, list[list[Any]]]:
    """The version's evidence, its chain's smoke rows and its attestation, verbatim.

    Each table in origin insertion order (`ORDER BY id`); the chain's smoke rows
    are scoped by the design and campaign every evidence row of the version names.
    """
    evidence = [list(row) for row in conn.execute(
        f"SELECT {_EVIDENCE_COLUMNS} FROM strategy_library_technical_evidence "
        "WHERE version_id = ? ORDER BY id ASC", (version_id,)).fetchall()]
    names = _columns(_EVIDENCE_COLUMNS)
    subjects = {(row[names.index("design_id")], row[names.index("campaign_id")])
                for row in evidence}
    if len(subjects) != 1:
        raise DurableAuthorityError(
            f"library version {version_id!r} has no single design/campaign subject in its "
            "technical evidence; its native chain cannot be established"
        )
    ((design_id, campaign_id),) = subjects
    smoke = [list(row) for row in conn.execute(
        f"SELECT {_SMOKE_RECEIPT_COLUMNS} FROM strategy_library_native_smoke_receipts "
        "WHERE design_id = ? AND campaign_id = ? ORDER BY id ASC",
        (design_id, campaign_id)).fetchall()]
    provenance = conn.execute(
        "SELECT provenance_sha256 FROM strategy_library_versions WHERE version_id = ?",
        (version_id,)).fetchone()
    attestations = [list(row) for row in conn.execute(
        f"SELECT {_ATTESTATION_COLUMNS} FROM strategy_library_native_semantic_attestations "
        "WHERE provenance_sha256 = ? ORDER BY id ASC",
        (None if provenance is None else provenance[0],)).fetchall()]
    return {"technical_evidence": evidence, "native_smoke_receipts": smoke,
            "semantic_attestations": attestations}


def _require_row_digests(rows: Mapping[str, list[list[Any]]], *, version_id: str,
                         provenance_sha256: str) -> None:
    """Every row is internally consistent and belongs to this version/chain."""
    pairs = {
        "technical_evidence": (_EVIDENCE_COLUMNS, (("context_json", "context_sha256"),
                                                   ("detail_json", "detail_sha256"))),
        "native_smoke_receipts": (_SMOKE_RECEIPT_COLUMNS, (("receipt_json", "receipt_sha256"),)),
        "semantic_attestations": (_ATTESTATION_COLUMNS,
                                  (("attestation_json", "attestation_sha256"),)),
    }
    if not isinstance(rows, Mapping) or set(rows) != set(_TABLES):
        raise DurableAuthorityError("an evidence snapshot must list exactly its three tables")
    for table, (columns, digests) in pairs.items():
        names = _columns(columns)
        previous = 0
        for row in rows[table]:
            if not isinstance(row, list) or len(row) != len(names):
                raise DurableAuthorityError(f"a {table} row has the wrong shape")
            record = dict(zip(names, row, strict=True))
            if type(record["id"]) is not int or record["id"] <= previous:
                raise DurableAuthorityError(
                    f"{table} rows must keep strictly increasing origin ids"
                )
            previous = record["id"]
            for text, digest in digests:
                value = record[text]
                if not isinstance(value, str) or _sha256(value.encode("utf-8")) != record[digest]:
                    raise DurableAuthorityError(f"a {table} row does not hash to its own {digest}")
            if table == "technical_evidence" and (
                record["version_id"] != version_id
                or record["provenance_sha256"] != provenance_sha256
            ):
                raise DurableAuthorityError(
                    "a technical evidence row names another version or chain"
                )
            if (table == "semantic_attestations"
                    and record["provenance_sha256"] != provenance_sha256):
                raise DurableAuthorityError("a semantic attestation names another chain")


def _by_id(rows: Mapping[str, list[list[Any]]]) -> dict[tuple[str, int], str]:
    return {(table, row[0]): _canonical(row) for table in _TABLES for row in rows[table]}


def _origin_identity_key(conn: sqlite3.Connection) -> str:
    try:
        database = _main_database_file(conn)
        if database is None:
            raise DurableAuthorityError(
                "the origin connection has no database file, so it has no durable identity")
        device, file_index = _identity(database)
        return _origin_key(_canonical_database_path(database), device, file_index)
    except OriginRegistrationError as exc:
        raise DurableAuthorityError(f"the origin database identity is unusable: {exc}") from exc


def _publish_commit(store: StrategyLibraryAuthorityCommitStore, name: str, data: bytes) -> bool:
    """The commit boundary: one exclusive create of a named, signed commit record."""
    return store.publish_exclusive(name, data)


def _publish_head(store: StrategyLibraryAuthorityCommitStore, name: str, data: bytes) -> bool:
    """One exclusive create of a write-once, signed head record."""
    return store.publish_exclusive(name, data)


class DurableVersionAuthority:
    """Retain, adopt and load the durable authority of library versions."""

    def __init__(self, library_root: str | Path, *, authority: object | None = None) -> None:
        self._root = Path(library_root)
        self._authority = authority
        self._sources = StrategyLibraryArtifactStore(self._root)
        self._objects = StrategyLibraryAuthorityObjectStore(self._root)
        self._commits = StrategyLibraryAuthorityCommitStore(self._root)

    # -- signer ---------------------------------------------------------------

    def _signer(self, *, required: bool):
        if self._authority is not None:
            return self._authority
        try:
            signer = load_professional_evidence_authority(required=required)
        except Exception as exc:
            raise DurableAuthorityError(
                f"the program evidence authority is unavailable ({type(exc).__name__}); "
                "nothing was written"
            ) from exc
        if signer is None:
            raise DurableAuthorityError(
                "no program evidence authority is available to sign or verify the durable "
                "library authority; nothing was written"
            )
        return signer

    # -- writes ---------------------------------------------------------------

    def retain(self, conn: sqlite3.Connection, *, version_id: str, workspace_root,
               kernel_root) -> AuthorityCommit:
        """Commit the version's identity and current evidence from a live library DB.

        Refuses an open caller transaction FIRST, before the signer is even
        consulted: uncommitted rows could be rolled back and their origin ids
        reused for other content. The caller's transaction is left untouched.
        """
        if conn.in_transaction:
            raise DurableAuthorityError(
                f"version {version_id!r} cannot be retained inside an open transaction; commit "
                "or roll back first (nothing was read or written)")
        return self._retain_committed(conn, version_id=version_id,
                                      workspace_root=workspace_root, kernel_root=kernel_root)

    def _retain_committed(self, conn: sqlite3.Connection, *, version_id: str, workspace_root,
                          kernel_root) -> AuthorityCommit:
        """`retain()` once the connection is known to read committed rows only."""
        signer = self._signer(required=True)
        try:
            identity_bytes = self._identity_bytes(
                conn, version_id=version_id, workspace_root=workspace_root,
                kernel_root=kernel_root, signer=signer)
            identity = _open_envelope(identity_bytes, signer, kind=_IDENTITY_KIND,
                                      what="version identity")
            rows = _origin_rows(conn, version_id)
            _require_row_digests(rows, version_id=version_id,
                                 provenance_sha256=identity["provenance_sha256"])
            evidence = _decode(version_id, identity, rows)[2]  # the batch, as load() reads it
            account, _reason = derive_authored_account(
                conn, json.loads(evidence[-1].context_json) if evidence else None)
        except DurableAuthorityError:
            raise
        except (StorageError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
            raise DurableAuthorityError(
                f"version {version_id!r} cannot be retained: {exc}"
            ) from exc
        identity_sha256 = _payload_sha256(identity)
        account_payload = None
        if account is not None:  # the whole prospective fact is validated before any write
            account_payload = _account_payload(version_id, identity_sha256, account)
            _account_of(account_payload, version_id=version_id, identity_sha256=identity_sha256,
                        provenance=identity["provenance"])
        attested = self._account(version_id, signer, self._latest(version_id, signer),
                                 self._account_names(version_id))
        if attested is not None and account is not None and attested != account:
            raise DurableAuthorityError(
                f"version {version_id!r} already attests another authored account; an "
                "attested account is never replaced (nothing was written)")
        identity_object_sha256 = _sha256(identity_bytes)
        snapshot_bytes = _envelope({
            "kind": _SNAPSHOT_KIND, "version_id": version_id, "identity_sha256": identity_sha256,
            "origin_key": identity["origin_key"], "rows": rows,
        }, signer)
        snapshot_sha256 = _sha256(snapshot_bytes)
        for _attempt in range(_COMMIT_ATTEMPTS):
            latest = self._latest(version_id, signer)
            if latest is not None:
                if latest["identity_sha256"] != identity_sha256:
                    raise DurableAuthorityError(
                        f"version {version_id!r} is already durable under another identity "
                        "(another origin or different rows); the committed identity is kept"
                    )
                committed, proposed = _by_id(latest["rows"]), _by_id(rows)
                changed = [key for key in committed.keys() & proposed.keys()
                           if committed[key] != proposed[key]]
                if changed:
                    raise DurableAuthorityError(
                        f"committed origin row(s) {sorted(changed)[:3]!r} differ from the "
                        "origin now; committed evidence is never rewritten"
                    )
                if proposed.keys() <= committed.keys():
                    # Equal (replay) or a stale subset: the newer commit stands.
                    self._advance_head(version_id, latest, signer)
                    result = AuthorityCommit(version_id, latest["sequence"], False,
                                             latest["snapshot_sha256"])
                    break
                if not committed.keys() <= proposed.keys():
                    raise DurableAuthorityError(
                        "the proposed evidence neither extends nor equals the committed "
                        "snapshot; refusing a divergent history"
                    )
            sequence = 1 if latest is None else latest["sequence"] + 1
            try:
                self._objects.publish_source(identity_bytes)
                self._objects.publish_source(snapshot_bytes)
            except StorageError as exc:
                raise DurableAuthorityError(
                    f"authority objects could not be stored: {exc}"
                ) from exc
            commit_bytes = _envelope({
                "kind": _COMMIT_KIND, "version_id": version_id, "sequence": sequence,
                "identity_sha256": identity_sha256,
                "identity_object_sha256": identity_object_sha256,
                "snapshot_sha256": snapshot_sha256,
                "previous_commit_sha256": None if latest is None else latest["commit_sha256"],
            }, signer)
            try:
                created = _publish_commit(self._commits, _commit_name(version_id, sequence),
                                          commit_bytes)
            except StrategyLibraryConflictError:
                continue  # another writer committed this sequence: re-read and decide again
            self._advance_head(version_id, {"sequence": sequence,
                                            "commit_sha256": _sha256(commit_bytes)}, signer)
            result = AuthorityCommit(version_id, sequence, created, snapshot_sha256)
            break
        else:
            raise DurableAuthorityError(
                f"version {version_id!r} could not be committed after {_COMMIT_ATTEMPTS} "
                "attempts")
        if account_payload is not None and attested is None:
            self._attest_account(version_id, identity_sha256, account_payload, account, signer)
        return result

    def _attest_account(self, version_id: str, identity_sha256: str,
                        payload: Mapping[str, Any], account: AuthoredAccount, signer) -> None:
        """Create the version's write-once authored-account record, after its commit.

        Another writer may create the same name first: an equal fact converges,
        another one is kept and this call refuses.
        """
        name = _account_name(version_id, identity_sha256)
        try:
            _publish_account(self._commits, name, _envelope(payload, signer))
        except StrategyLibraryConflictError:
            winner = self._account(version_id, signer, self._latest(version_id, signer),
                                   self._account_names(version_id))
            if winner != account:
                raise DurableAuthorityError(
                    f"another authored account of version {version_id!r} was attested "
                    "concurrently; it is kept and never replaced") from None
        except (StorageError, OSError) as exc:
            raise DurableAuthorityError(
                f"version {version_id!r} is committed, but its authored-account record could "
                f"not be stored ({type(exc).__name__}); the record may exist, and the next "
                "retain verifies or completes it") from exc

    def adopt(self, *, origin_key: str, version_id: str, workspace_root,
              kernel_root) -> AuthorityCommit:
        """Retain from a registered origin, opened read-only and never changed."""
        from rtb.strategy_library.catalogue_origins import CatalogueOriginError, open_origin

        self._signer(required=True)
        try:
            with open_origin(artifact_root=self._root, kernel_root=kernel_root,
                             origin_key=origin_key) as session:
                # `open_origin` owns this connection: `mode=ro`, `query_only`, and its
                # transaction is a READ snapshot, so it holds no uncommitted writes.
                return self._retain_committed(session.connection, version_id=version_id,
                                              workspace_root=workspace_root,
                                              kernel_root=kernel_root)
        except DurableAuthorityError:
            raise
        except (CatalogueOriginError, OriginRegistrationError, StorageError, sqlite3.Error,
                OSError) as exc:
            raise DurableAuthorityError(
                f"origin {origin_key!r} cannot be adopted: {exc}") from exc

    def _identity_bytes(self, conn, *, version_id, workspace_root, kernel_root, signer) -> bytes:
        from rtb.strategy_library.service import StrategyLibraryPublicationService

        version = conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM strategy_library_versions WHERE version_id = ?",
            (version_id,)).fetchone()
        if version is None:
            raise DurableAuthorityError(f"library version {version_id!r} is not registered")
        record = _version_record(version)
        if record.provenance_sha256 is None:
            raise DurableAuthorityError(f"library version {version_id!r} records no provenance")
        if _manifest_sha256_of_json(record.manifest_json) != record.manifest_sha256:
            raise DurableAuthorityError(f"library version {version_id!r} manifest digest differs")
        strategy = conn.execute(
            f"SELECT {_STRATEGY_COLUMNS} FROM strategy_library_strategies "
            "WHERE library_strategy_id = ?", (record.library_strategy_id,)).fetchone()
        if strategy is None:
            raise DurableAuthorityError(
                f"library strategy {record.library_strategy_id!r} is missing"
            )
        self._sources.verify_source(record.source_sha256)
        names = _columns(_EVIDENCE_COLUMNS)
        subjects = {
            (row[names.index("design_id")], row[names.index("campaign_id")],
             row[names.index("candidate_id")])
            for row in conn.execute(
                f"SELECT {_EVIDENCE_COLUMNS} FROM strategy_library_technical_evidence "
                "WHERE version_id = ?", (version_id,)).fetchall()
        }
        if len(subjects) != 1:
            raise DurableAuthorityError(
                f"library version {version_id!r} has no single native subject to re-derive")
        ((design_id, campaign_id, candidate_id),) = subjects
        service = StrategyLibraryPublicationService(
            conn=conn, artifacts=self._sources, workspace_root=Path(workspace_root),
            kernel_root=Path(kernel_root))
        try:
            provenance = service.resolve_provenance(
                design_id=design_id, campaign_id=campaign_id, candidate_id=candidate_id)
        except Exception as exc:  # typed provenance refusals and their causes
            raise DurableAuthorityError(
                f"the provenance of version {version_id!r} cannot be re-derived: {exc}") from exc
        if provenance.provenance_sha256 != record.provenance_sha256:
            raise DurableAuthorityError(
                f"the re-derived provenance of version {version_id!r} is not its pinned one")
        design = conn.execute(
            "SELECT design_json FROM strategy_designs WHERE design_id = ?", (design_id,)).fetchone()
        if design is None:
            raise DurableAuthorityError(f"the original design {design_id!r} is missing")
        identity = {
            "kind": _IDENTITY_KIND, "version_id": version_id,
            "origin_key": _origin_identity_key(conn), "strategy": list(strategy),
            "version": list(version), "provenance": provenance.to_document(),
            "provenance_sha256": record.provenance_sha256, "design_id": design_id,
            "design_json": design[0],
        }
        binding = AuthoredRevisionRepository(conn).get(design_id)
        if binding is not None:
            from rtb.strategy_library.authored_revisions import verify_stored_authored_revision

            verify_stored_authored_revision(
                conn, binding=binding, artifact_root=self._root, kernel_root=kernel_root,
                durable_authority=self,
            )
            identity["authored_revision"] = asdict(binding)
        _revision_from_identity(identity, _strategy_record(strategy), record)
        return _envelope(identity, signer)

    # -- reads ----------------------------------------------------------------

    def _latest(
        self, version_id: str, signer, *, identity_names: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        """Verify the commit chain; an identity listing neither reads nor returns evidence."""
        sequences = []
        try:
            for name in self._commits.names() if identity_names is None else identity_names:
                match = _COMMIT_NAME.match(name)
                if match and match["version"] == version_id:
                    sequences.append(int(match["sequence"]))
        except StorageError as exc:
            raise DurableAuthorityError(f"the authority commits cannot be listed: {exc}") from exc
        heads = self._heads(version_id, signer, names=identity_names)
        if not sequences:
            if heads:
                raise DurableAuthorityError(
                    f"version {version_id!r} head names commit {max(heads)} but no "
                    "commit exists; committed evidence is missing")
            return None
        sequences.sort()
        if sequences != list(range(1, len(sequences) + 1)):
            raise DurableAuthorityError(
                f"version {version_id!r} has a gap in its commit sequence {sequences!r}")
        previous: dict[str, Any] | None = None
        chain: dict[int, dict[str, Any]] = {}
        for sequence in sequences:
            try:
                data = self._commits.read_named(_commit_name(version_id, sequence))
            except StorageError as exc:
                raise DurableAuthorityError(f"commit {sequence} cannot be read: {exc}") from exc
            commit = _open_envelope(data, signer, kind=_COMMIT_KIND, what=f"commit {sequence}")
            expected_previous = None if previous is None else previous["commit_sha256"]
            if (commit.get("version_id") != version_id or commit.get("sequence") != sequence
                    or commit.get("previous_commit_sha256") != expected_previous
                    or (previous is not None
                        and commit.get("identity_sha256") != previous["identity_sha256"])):
                raise DurableAuthorityError(
                    f"commit {sequence} of version {version_id!r} is not bound to its chain")
            identity = self._object(commit.get("identity_object_sha256"), signer,
                                    kind=_IDENTITY_KIND, what="version identity")
            if _payload_sha256(identity) != commit.get("identity_sha256"):
                raise DurableAuthorityError(
                    f"commit {sequence} names a version identity it does not hold")
            if identity_names is not None:
                snapshot_ref = commit.get("snapshot_sha256")
                if (identity.get("version_id") != version_id
                        or not isinstance(snapshot_ref, str)
                        or not _SHA256.fullmatch(snapshot_ref)):
                    raise DurableAuthorityError(f"commit {sequence} has invalid identity bindings")
                previous = {"commit_sha256": _sha256(data),
                            "identity_sha256": commit["identity_sha256"], "identity": identity}
                if sequence in heads and heads[sequence] != previous["commit_sha256"]:
                    raise DurableAuthorityError(
                        f"version {version_id!r} head names another commit {sequence}")
                continue
            snapshot = self._object(commit["snapshot_sha256"], signer, kind=_SNAPSHOT_KIND,
                                    what="evidence snapshot")
            if (identity.get("version_id") != version_id
                    or snapshot.get("version_id") != version_id
                    or snapshot.get("identity_sha256") != commit["identity_sha256"]
                    or snapshot.get("origin_key") != identity.get("origin_key")):
                raise DurableAuthorityError(
                    f"commit {sequence} binds objects of another version or origin")
            rows = snapshot["rows"]
            _require_row_digests(rows, version_id=version_id,
                                 provenance_sha256=identity["provenance_sha256"])
            if previous is not None:
                before, after = _by_id(previous["rows"]), _by_id(rows)
                if any(after.get(key) != value for key, value in before.items()):
                    raise DurableAuthorityError(
                        f"commit {sequence} does not extend the evidence it follows")
            chain[sequence] = {
                "commit_sha256": _sha256(data),
                "max_ids": {table: max((row[0] for row in rows[table]), default=0)
                            for table in _TABLES},
            }
            previous = {"sequence": sequence, "commit_sha256": _sha256(data),
                        "identity_sha256": commit["identity_sha256"],
                        "snapshot_sha256": commit["snapshot_sha256"], "identity": identity,
                        "rows": rows, "chain": chain}
            if sequence in heads and heads[sequence] != previous["commit_sha256"]:
                raise DurableAuthorityError(
                    f"version {version_id!r} head names another commit {sequence}")
        if heads and max(heads) > sequences[-1]:
            raise DurableAuthorityError(
                f"version {version_id!r} head names commit {max(heads)} but only "
                f"{sequences[-1]} commit(s) exist; a newer committed state is missing")
        return previous

    # -- pending intents ----------------------------------------------------------

    def begin_intent(self, *, version_id: str, intent_key: str, purpose: str,
                     required) -> PendingIntent:
        """Record a signed intent BEFORE an origin write that may lower qualification.

        Only an already exported version can take one (an unexported version has
        no durable PASS to supersede). The intent binds the latest verified
        commit and the exact origin rows that complete the update. Its identity
        is its KEY (`version_id` plus `intent_key`): beginning the same key again
        is a replay that writes nothing -- also after later commits or a signer
        rotation -- and the same key with other rows or purpose is refused.
        Every existing intent is authenticated before anything is written, so a
        validation refusal leaves the store unchanged. A storage failure says
        whether this call's intent exists: if the exclusive create succeeded
        before the store failed, the error says it was established (it is never
        removed) and a same-key retry is the replay that confirms it.
        """
        signer = self._signer(required=True)
        if not isinstance(intent_key, str) or not _INTENT_KEY.match(intent_key):
            raise DurableAuthorityError(f"intent key {intent_key!r} is malformed")
        if purpose not in _INTENT_PURPOSES:
            raise DurableAuthorityError(
                f"intent purpose {purpose!r} is not one of {sorted(_INTENT_PURPOSES)}")
        matches = _required_document(required)
        names = self._intent_names()  # listed BEFORE the chain: every base already exists
        latest = self._latest(version_id, signer)
        if latest is None:
            raise DurableAuthorityError(
                f"version {version_id!r} has no durable authority; an intent protects an "
                "exported version only")
        existing = self._intents(version_id, signer, latest, names)
        name = _intent_name(version_id, intent_key)
        if name in names:
            return _replay(existing[name], purpose=purpose, required=matches)
        payload = {
            "kind": _INTENT_KIND, "version_id": version_id,
            "identity_sha256": latest["identity_sha256"],
            "base_sequence": latest["sequence"], "base_commit_sha256": latest["commit_sha256"],
            "intent_key": intent_key, "purpose": purpose, "required": matches,
        }
        data = _envelope(payload, signer)
        try:
            created = _publish_commit(self._commits, name, data)
        except StrategyLibraryConflictError:
            created = False  # a concurrent begin of the same key won the exclusive create
        except (StorageError, OSError) as exc:
            # The exclusive link may already have succeeded before the store failed
            # (for example removing its private temporary file). An intent is
            # write-once and never removed, so say which state this call left.
            names = self._intent_names()
            if name in names:
                found = self._intents(
                    version_id, signer, self._latest(version_id, signer), names)[name]
                if found["required_document"] == matches and found["purpose"] == purpose:
                    raise DurableAuthorityError(
                        f"the intent was established, but the store then failed "
                        f"({type(exc).__name__}); do not proceed in this call: beginning the "
                        "same intent key again returns it as a replay before the origin "
                        "update") from exc
            raise DurableAuthorityError(
                f"the intent could not be stored ({type(exc).__name__}); no intent was "
                "established, so the origin update must not proceed") from exc
        if not created:
            names = self._intent_names()
            winner = self._intents(version_id, signer, self._latest(version_id, signer), names)
            return _replay(winner[name], purpose=purpose, required=matches)
        return _pending(_intent_record(name, payload), created=True)

    def _intent_names(self) -> frozenset[str]:
        try:
            return frozenset(name for name in self._commits.names() if _INTENT_NAME.match(name))
        except StorageError as exc:
            raise DurableAuthorityError(f"the authority intents cannot be listed: {exc}") from exc

    def _intents(self, version_id: str, signer, latest: Mapping[str, Any] | None,
                 names: frozenset[str]) -> dict[str, dict[str, Any]]:
        """Every verified intent of `version_id` among `names`, by name, with `resolved`.

        `names` must be listed BEFORE `latest` was read: an intent is written only
        after its base commit exists, so each listed intent's base is in that
        chain, and an intent begun after the listing is simply not considered
        (that read precedes the begin).
        """
        intents: dict[str, dict[str, Any]] = {}
        for name in sorted(names):
            match = _INTENT_NAME.match(name)
            if not match or match["version"] != version_id:
                continue
            try:
                data = self._commits.read_named(name)
            except StorageError as exc:
                raise DurableAuthorityError(f"intent {name!r} cannot be read: {exc}") from exc
            payload = _open_envelope(data, signer, kind=_INTENT_KIND, what=f"intent {name!r}")
            chain = {} if latest is None else latest["chain"]
            base = chain.get(payload.get("base_sequence"))
            if (not isinstance(payload.get("intent_key"), str)
                    or _intent_name(version_id, payload["intent_key"]) != name
                    or payload.get("version_id") != version_id
                    or latest is None
                    or payload.get("identity_sha256") != latest["identity_sha256"]
                    or base is None
                    or payload.get("base_commit_sha256") != base["commit_sha256"]
                    or payload.get("purpose") not in _INTENT_PURPOSES):
                raise DurableAuthorityError(
                    f"intent {name!r} is not bound to this version's committed chain")
            required = _required_document(
                tuple(RequiredOriginRow(**item) for item in payload.get("required") or ()))
            if required != payload["required"]:
                raise DurableAuthorityError(f"intent {name!r} names malformed origin rows")
            record = _intent_record(name, payload)
            record["resolved"] = all(
                _has_newer_row(latest["rows"], item, base["max_ids"]) for item in required)
            intents[name] = record
        return intents

    # -- head marker (lower bound) --------------------------------------------

    def _heads(
        self, version_id: str, signer, *, names: tuple[str, ...] | None = None,
    ) -> dict[int, str]:
        """Every verified head record of `version_id`: sequence -> commit digest.

        Head records are WRITE-ONCE, one per commit (`<version_id>.head.<seq>.json`),
        created exclusively like the commits themselves; the effective head is the
        highest one present. Nothing is ever replaced, so a slow writer cannot move
        the head back under a newer commit.
        """
        heads: dict[int, str] = {}
        if names is None:
            try:
                names = self._commits.names()
            except StorageError as exc:
                raise DurableAuthorityError(f"the head records cannot be listed: {exc}") from exc
        for name in names:
            match = _HEAD_NAME.match(name)
            if not match or match["version"] != version_id:
                continue
            sequence = int(match["sequence"])
            try:
                data = self._commits.read_named(name)
            except StorageError as exc:
                raise DurableAuthorityError(
                    f"head record {sequence} cannot be read: {exc}"
                ) from exc
            head = _open_envelope(data, signer, kind=_HEAD_KIND, what=f"head record {sequence}")
            if (head.get("version_id") != version_id or head.get("sequence") != sequence
                    or not isinstance(head.get("commit_sha256"), str)):
                raise DurableAuthorityError(
                    f"head record {sequence} of {version_id!r} is not bound to its name")
            heads[sequence] = head["commit_sha256"]
        return heads

    def _advance_head(self, version_id: str, commit: Mapping[str, Any], signer) -> None:
        """Create the write-once head record of `commit` if it does not exist yet.

        A LOWER BOUND, not the source of truth: the newest valid chained commit is
        still what `load()` reads, and a head record only makes the loss of the
        commit it names refuse. An existing record for that sequence (equal, or
        signed by an earlier signer) is kept. Bounded retries absorb Windows
        sharing violations; a commit whose head could not be created stays durable
        and is repaired by the next retain.
        """
        if commit["sequence"] in self._heads(version_id, signer):
            return
        data = _envelope({"kind": _HEAD_KIND, "version_id": version_id,
                          "sequence": commit["sequence"],
                          "commit_sha256": commit["commit_sha256"]}, signer)
        last_error: Exception | None = None
        for attempt in range(_HEAD_ATTEMPTS):
            try:
                _publish_head(self._commits, _head_name(version_id, commit["sequence"]), data)
                return
            except StrategyLibraryConflictError:
                return  # another writer created this sequence's head; load verifies it
            except (PermissionError, StorageError) as exc:
                last_error = exc
                if attempt + 1 < _HEAD_ATTEMPTS:
                    time.sleep(_HEAD_BACKOFF_SECONDS)
        raise DurableAuthorityError(
            f"commit {commit['sequence']} of version {version_id!r} is durable, but its head "
            f"record could not be created ({last_error}); the next retain repairs it"
        ) from last_error

    def _object(self, digest: object, signer, *, kind: str, what: str) -> dict[str, Any]:
        if not isinstance(digest, str):
            raise DurableAuthorityError(f"the {what} reference is malformed")
        try:
            if _DEPENDENCIES.get() is not None and _SHA256.fullmatch(digest):
                _record(self._root / "authority-objects" / digest)
            data = self._objects.verify_source(digest)
        except StorageError as exc:
            raise DurableAuthorityError(f"the referenced {what} is unavailable: {exc}") from exc
        return _open_envelope(data, signer, kind=kind, what=what)

    def load(self, version_id: str, *, allow_pending: bool = False) -> DurableVersionView:
        """The verified durable version and its qualification; the origin is not needed.

        Fails closed with `DurableVersionPendingError` while a signed intent is
        unresolved, because the committed qualification may already be
        superseded in the origin. `allow_pending=True` returns the view for
        inspection, listing the unresolved intents; it never makes reuse safe.

        Successful loads may be reused after checking the observed file metadata
        and directory membership. Same-user replacement preserving size, mtime
        and identity is outside cooperative custody; this is not atomic against
        changes wholly between checks.
        """
        signer = self._signer(required=False)
        policy = _policy_identity(signer)
        if policy is None or type(version_id) is not str or type(allow_pending) is not bool:
            return self._load_verified(version_id, allow_pending=allow_pending, signer=signer)
        root = self._root.absolute()
        key = (str(root), version_id, allow_pending, policy)
        directory = root / "authority-commits"
        with _CACHE_LOCK:
            entry = _CACHE.get(key)
            if entry is not None:
                dependencies, names, view = entry
                if _unchanged(dependencies, directory, names):
                    _CACHE.move_to_end(key)
                    return copy.deepcopy(view)
                del _CACHE[key]
        dependencies: dict[Path, tuple] = {}
        try:
            names = _names(directory)
            for path in (root, directory, root / "authority-objects", root / "sources"):
                dependencies[path] = _stamp(path)
            for name in names:
                if name.startswith(version_id + "."):
                    path = directory / name
                    dependencies[path] = _stamp(path)
        except OSError:
            return self._load_verified(version_id, allow_pending=allow_pending, signer=signer)
        token = _DEPENDENCIES.set(dependencies)
        try:
            view = self._load_verified(version_id, allow_pending=allow_pending, signer=signer)
        finally:
            _DEPENDENCIES.reset(token)
        if not view.pending_intents and _unchanged(dependencies, directory, names):
            with _CACHE_LOCK:
                _CACHE[key] = (dependencies, names, copy.deepcopy(view))
                _CACHE.move_to_end(key)
                while len(_CACHE) > _CACHE_LIMIT:
                    _CACHE.popitem(last=False)
        return view

    def _load_verified(self, version_id: str, *, allow_pending: bool, signer) -> DurableVersionView:
        names = self._intent_names()  # listed BEFORE the chain (see `_intents`)
        accounts = self._account_names(version_id)  # likewise written after their commit
        latest = self._latest(version_id, signer)
        if latest is None:
            if any(_INTENT_NAME.match(n)["version"] == version_id for n in names):
                raise DurableAuthorityError(
                    f"version {version_id!r} has intents but no durable commit")
            if accounts:
                raise DurableAuthorityError(
                    f"version {version_id!r} has an authored-account record but no durable "
                    "commit")
            raise DurableAuthorityError(f"version {version_id!r} has no durable authority")
        pending = tuple(
            _pending(intent)
            for intent in self._intents(version_id, signer, latest, names).values()
            if not intent["resolved"])
        if pending and not allow_pending:
            raise DurableVersionPendingError(
                f"version {version_id!r} has {len(pending)} unresolved intent(s) "
                f"({', '.join(sorted(i.purpose for i in pending))}); its durable qualification "
                "may be superseded, so reuse is refused until the named origin update is "
                "retained")
        account = self._account(version_id, signer, latest, accounts)
        identity, rows = latest["identity"], latest["rows"]
        strategy, version, evidence, smoke, attestations, qualification = _decode(
            version_id, identity, rows)
        try:
            if (_DEPENDENCIES.get() is not None
                    and isinstance(version.source_sha256, str)
                    and _SHA256.fullmatch(version.source_sha256)):
                _record(self._root / "sources" / version.source_sha256)
            self._sources.verify_source(version.source_sha256)
        except StorageError as exc:
            raise DurableAuthorityError(
                f"version {version_id!r} source is unavailable: {exc}"
            ) from exc
        return DurableVersionView(
            version_id=version_id, sequence=latest["sequence"],
            origin_key=identity["origin_key"], strategy=strategy, version=version,
            provenance_document=identity["provenance"], design_json=identity["design_json"],
            evidence=evidence, smoke_rows=smoke, attestations=attestations,
            qualification=qualification, pending_intents=pending, authored_account=account,
            authored_revision=_revision_from_identity(identity, strategy, version),
        )

    # -- read-only enumeration (T3b) --------------------------------------------

    def catalogue_identities(
        self, *, exclude_version_ids: frozenset[str] = frozenset(),
    ) -> tuple[tuple[LibraryStrategyRecord, LibraryVersionRecord], ...]:
        """Read signed committed identities without validating qualification or source availability.

        The commit/head bindings and identity digests still have to verify. This
        projection gives no evidence, qualification, provenance use or launch authority.
        """
        names = self._listed_names()
        ids = tuple(version_id for version_id in self._version_ids_from_names(names)
                    if version_id not in exclude_version_ids)
        if not ids:
            return ()
        signer = self._signer(required=False)
        identities = []
        for version_id in ids:
            latest = self._latest(version_id, signer, identity_names=names)
            if latest is None:
                raise DurableAuthorityError(f"version {version_id!r} has no durable commit")
            identities.append(_decode_identity(version_id, latest["identity"]))
        return tuple(identities)

    def version_ids(self) -> tuple[str, ...]:
        """Every version id ANY durable record names, sorted; nothing is verified here.

        Commits, heads, intents and authored-account records all count, so a
        version whose first, latest or every commit is missing still surfaces
        and reaches `load()`'s own refusal instead of silently disappearing. A
        listing fault, or a record name none of the grammars recognise, refuses
        the whole enumeration rather than answering with a shorter list.
        Content-addressed objects are not versions and are not listed.

        The directory is read WITHOUT the store's name filter, so a record under a
        name the store would hide (a space, a non-ASCII character, a renamed
        intent) refuses the enumeration instead of silently dropping out. Only an
        exclusive create's private temporary file is skipped.
        """
        return self._version_ids_from_names(self._listed_names())

    def _listed_names(self) -> tuple[str, ...]:
        try:
            return self._record_names()
        except (StorageError, OSError) as exc:
            raise DurableAuthorityError(
                f"the durable authority records cannot be listed ({type(exc).__name__})"
            ) from exc

    @staticmethod
    def _version_ids_from_names(names: tuple[str, ...]) -> tuple[str, ...]:
        found: set[str] = set()
        for name in names:
            if _PRIVATE_TEMPORARY.match(name):
                continue
            for grammar in (_HEAD_NAME, _INTENT_NAME, _ACCOUNT_RECORD, _COMMIT_NAME):
                match = grammar.match(name)
                if match:
                    found.add(match["version"])
                    break
            else:
                raise DurableAuthorityError(
                    "the durable authority holds a record no grammar recognises; nothing is "
                    "listed rather than an incomplete library")
        return tuple(sorted(found))

    def _record_names(self) -> tuple[str, ...]:
        """Every entry of the authority-commits directory, unfiltered, pinned like `names()`."""
        commits = self._commits
        if not commits._derived_directory().exists():
            return ()
        trusted = commits._open_managed_directory(create=False)
        names = tuple(os.listdir(trusted.managed))
        commits._revalidate(trusted)
        return names

    # -- authored account (T4b2c) ---------------------------------------------

    def _account_names(self, version_id: str) -> tuple[str, ...]:
        """EVERY record name claiming this version's account, canonical or not.

        Only the exact prefix decides membership, so a malformed or duplicate
        name is seen and refused by `_account()`, never silently ignored.
        """
        try:
            names = self._commits.names()
        except StorageError as exc:
            raise DurableAuthorityError(
                f"the authored-account records cannot be listed: {exc}") from exc
        prefix = f"{version_id}.account."
        return tuple(sorted(name for name in names if name.startswith(prefix)))

    def _account(self, version_id: str, signer, latest: Mapping[str, Any] | None,
                 names: tuple[str, ...]) -> AuthoredAccount | None:
        """The version's verified authored account, `None` if never attested.

        Every record named for the version must be signed, carry exactly the
        fact's fields, sit under the one name its version and identity determine,
        and bind the committed identity and the campaign its provenance names;
        anything else refuses rather than reading as "unknown".
        """
        if not names:
            return None
        if latest is None:
            raise DurableAuthorityError(
                f"version {version_id!r} has an authored-account record but no durable commit")
        expected = _account_name(version_id, latest["identity_sha256"])
        if names != (expected,):
            raise DurableAuthorityError(
                f"version {version_id!r} has an authored-account record that is not bound to "
                "its committed identity")
        try:
            data = self._commits.read_named(expected)
        except StorageError as exc:
            raise DurableAuthorityError(
                f"the authored-account record cannot be read: {exc}") from exc
        payload = _open_envelope(data, signer, kind=_ACCOUNT_KIND, what="authored-account record")
        return _account_of(payload, version_id=version_id,
                           identity_sha256=latest["identity_sha256"],
                           provenance=latest["identity"]["provenance"])


_CONTEXT_FACTS = ("design_id", "campaign_id", "candidate_id", "provenance_sha256")


def _payload_sha256(payload: Mapping[str, Any]) -> str:
    """The digest of a signed document's PAYLOAD: stable across a signer rotation."""
    return _sha256(_canonical(payload).encode("utf-8"))


def _revision_from_identity(identity, strategy, version):
    """Validate the signed optional binding against the child's own identity."""
    marker = version.manifest.authored_revision_sha256
    if "authored_revision" not in identity:
        if marker is not None:
            raise DurableAuthorityError("authored revision binding is missing")
        return None
    if marker is None:
        raise DurableAuthorityError("authored revision manifest marker is missing")
    try:
        binding = AuthoredRevisionBinding(**identity["authored_revision"])
        _validate_revision_binding(binding)
        provenance = identity["provenance"]
        if (authored_revision_sha256(binding) != marker
                or binding.design_id != identity["design_id"]
                or binding.design_id != provenance["design_id"]
                or binding.campaign_id != provenance["campaign_row_id"]
                or binding.library_strategy_id != version.library_strategy_id
                or (binding.library_strategy_id, binding.group_name, binding.group_description,
                    binding.group_created_at_utc) != (
                        strategy.library_strategy_id, strategy.name, strategy.description,
                        strategy.created_at_utc)):
            raise ValueError("revision subject or group differs")
        return binding
    except (TypeError, ValueError, KeyError) as exc:
        raise DurableAuthorityError(
            "authored revision identity is malformed or mismatched"
        ) from exc


def _decode_identity(
    version_id: str, identity: Mapping[str, Any],
) -> tuple[LibraryStrategyRecord, LibraryVersionRecord]:
    try:
        strategy = _strategy_record(tuple(identity["strategy"]))
        version = _version_record(tuple(identity["version"]))
    except (StorageError, TypeError, ValueError, KeyError) as exc:
        raise DurableAuthorityError(f"version {version_id!r} records are malformed: {exc}") from exc
    if (version.version_id != version_id
            or version.provenance_sha256 != identity.get("provenance_sha256")
            or _payload_sha256(identity.get("provenance")) != version.provenance_sha256
            or _manifest_sha256_of_json(version.manifest_json) != version.manifest_sha256
            or strategy.library_strategy_id != version.library_strategy_id):
        raise DurableAuthorityError(
            f"version {version_id!r} identity does not match its own pinned digests")
    _revision_from_identity(identity, strategy, version)
    return strategy, version


def _decode(version_id: str, identity: Mapping[str, Any], rows: Mapping[str, Any]):
    """Parse one identity + snapshot with the origin's readers and qualify it.

    Retention and full load both require each evidence row's native subject.
    The identity-only catalogue never calls this evidence decoder.
    """
    from rtb.strategy_library.service import (
        _smoke_subject_from_context,
        native_smoke_check_from_rows,
        qualification_from_evidence,
    )

    strategy, version = _decode_identity(version_id, identity)
    try:
        evidence = tuple(_evidence_record(tuple(row)) for row in rows["technical_evidence"])
        smoke = tuple(_smoke_receipt_record(tuple(row)) for row in rows["native_smoke_receipts"])
        attestations = tuple(_attestation_record(tuple(row))
                             for row in rows["semantic_attestations"])
    except (StorageError, TypeError, ValueError, KeyError) as exc:
        raise DurableAuthorityError(f"version {version_id!r} records are malformed: {exc}") from exc
    for record in evidence:
        context = json.loads(record.context_json)
        if (any(context.get(name) != getattr(record, name) for name in _CONTEXT_FACTS)
                or _smoke_subject_from_context(context) is None):
            raise DurableAuthorityError(
                f"technical evidence {record.evidence_id!r} does not carry its native subject")
    current = newest_technical_evidence(evidence)

    def rows_for(design_id: str, campaign_id: str) -> tuple[LibraryNativeSmokeReceiptRecord, ...]:
        return tuple(row for row in smoke
                     if row.design_id == design_id and row.campaign_id == campaign_id)

    try:
        qualification = qualification_from_evidence(
            version_id=version_id, provenance_sha256=version.provenance_sha256,
            current=current,
            smoke_override=native_smoke_check_from_rows(current=current, rows_for=rows_for),
        )
    except (StorageError, TypeError, ValueError, KeyError) as exc:
        raise DurableAuthorityError(
            f"version {version_id!r} evidence cannot be qualified: {exc}"
        ) from exc
    return strategy, version, evidence, smoke, attestations, qualification


def _account_name(version_id: str, identity_sha256: str) -> str:
    """One name per (version, identity): the digest of exactly that pair."""
    digest = _payload_sha256({"version_id": version_id, "identity_sha256": identity_sha256})
    return f"{version_id}.account.{digest}.json"


def _account_payload(version_id: str, identity_sha256: str,
                     account: AuthoredAccount) -> dict[str, Any]:
    return {
        "kind": _ACCOUNT_KIND, "version_id": version_id, "identity_sha256": identity_sha256,
        "campaign_id": account.campaign_id, "campaign_row_id": account.campaign_row_id,
        "profile_id": account.profile_id, "profile_sha256": account.profile_sha256,
        "schema_version": account.schema_version, "model": account.model,
        "currency": account.currency,
    }


def _account_of(payload: Mapping[str, Any], *, version_id: str, identity_sha256: str,
                provenance: Mapping[str, Any]) -> AuthoredAccount:
    """The fact a payload states, only if it is exactly this version's own."""

    def positive(value: object) -> bool:
        return type(value) is int and value > 0

    currency = payload.get("currency")
    if (set(payload) != _ACCOUNT_KEYS or payload["kind"] != _ACCOUNT_KIND
            or payload["version_id"] != version_id
            or payload["identity_sha256"] != identity_sha256
            or not isinstance(provenance, Mapping)
            or type(payload["campaign_id"]) is not str
            or payload["campaign_id"] != provenance.get("campaign_id")
            or not positive(payload["campaign_row_id"])
            or payload["campaign_row_id"] != provenance.get("campaign_row_id")
            or not positive(payload["profile_id"])
            or not isinstance(payload["profile_sha256"], str)
            or not _SHA256.match(payload["profile_sha256"])
            or type(payload["schema_version"]) is not int
            or payload["schema_version"] != REQUIRED_SCHEMA_VERSION
            or type(payload["model"]) is not int or payload["model"] != REQUIRED_MODEL
            or not isinstance(currency, str) or not currency or currency.strip() != currency):
        raise DurableAuthorityError(
            f"the authored-account record of version {version_id!r} is not this version's "
            "own fact (fields, identity, campaign, profile or schema)")
    return AuthoredAccount(
        campaign_id=payload["campaign_id"], campaign_row_id=payload["campaign_row_id"],
        profile_id=payload["profile_id"], profile_sha256=payload["profile_sha256"],
        schema_version=payload["schema_version"], model=payload["model"], currency=currency)


def _publish_account(store: StrategyLibraryAuthorityCommitStore, name: str, data: bytes) -> bool:
    """One exclusive create of a write-once, signed authored-account record."""
    return store.publish_exclusive(name, data)


def _required_document(required) -> list[dict[str, Any]]:
    """The canonical, validated form of an intent's required origin rows."""
    try:
        items = tuple(required)
    except TypeError as exc:
        raise DurableAuthorityError("an intent's required rows must be a sequence") from exc
    if not items:
        raise DurableAuthorityError("an intent must name at least one required origin row")
    document = []
    for item in items:
        if not isinstance(item, RequiredOriginRow) or item.table not in _TABLE_COLUMNS:
            raise DurableAuthorityError(f"required origin row {item!r} names no retained table")
        columns = set(_columns(_TABLE_COLUMNS[item.table])) - {"id"}
        if (not isinstance(item.match, Mapping) or not item.match
                or not set(item.match) <= columns):
            raise DurableAuthorityError(
                f"required origin row for {item.table!r} must match known non-id columns")
        for value in item.match.values():
            if value is not None and type(value) not in (str, int):
                raise DurableAuthorityError("required origin row values must be text, int or null")
        document.append({"table": item.table, "match": dict(sorted(item.match.items()))})
    return sorted(document, key=_canonical)


def _has_newer_row(rows: Mapping[str, Any], item: Mapping[str, Any],
                   base_max_ids: Mapping[str, int]) -> bool:
    """A committed row newer than the intent's base commit matches `item` exactly."""
    names = _columns(_TABLE_COLUMNS[item["table"]])
    floor = base_max_ids[item["table"]]
    for row in rows[item["table"]]:
        record = dict(zip(names, row, strict=True))
        if record["id"] > floor and all(
                record[column] == value for column, value in item["match"].items()):
            return True
    return False


def _intent_record(name: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "name": name, "version_id": payload["version_id"],
        "intent_sha256": _payload_sha256(payload), "intent_key": payload["intent_key"],
        "purpose": payload["purpose"], "base_sequence": payload["base_sequence"],
        "required": tuple(RequiredOriginRow(item["table"], dict(item["match"]))
                          for item in payload["required"]),
        "required_document": payload["required"],
    }


def _replay(existing: Mapping[str, Any], *, purpose: str, required) -> PendingIntent:
    """An existing intent of the same key: a replay, or a refused redefinition."""
    if existing["purpose"] != purpose or existing["required_document"] != required:
        raise DurableAuthorityError(
            f"intent key {existing['intent_key']!r} already names other origin rows or "
            "purpose; an intent is never redefined")
    return _pending(existing, created=False)


def _pending(intent: Mapping[str, Any], *, created: bool = False) -> PendingIntent:
    return PendingIntent(
        version_id=intent["version_id"], intent_sha256=intent["intent_sha256"],
        intent_key=intent["intent_key"], purpose=intent["purpose"],
        base_sequence=intent["base_sequence"], required=intent["required"], created=created)


def _intent_name(version_id: str, intent_key: str) -> str:
    """One exclusive name per (version, key): the digest of exactly that pair."""
    digest = _payload_sha256({"version_id": version_id, "intent_key": intent_key})
    return f"{version_id}.intent.{digest}.json"


def _head_name(version_id: str, sequence: int) -> str:
    return f"{version_id}.head.{sequence:08d}.json"


def _commit_name(version_id: str, sequence: int) -> str:
    return f"{version_id}.{sequence:08d}.json"
