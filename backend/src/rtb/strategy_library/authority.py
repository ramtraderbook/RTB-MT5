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

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rtb.storage.errors import StorageError
from rtb.storage.evidence import load_professional_evidence_authority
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
_TABLE_COLUMNS = {
    "technical_evidence": _EVIDENCE_COLUMNS,
    "native_smoke_receipts": _SMOKE_RECEIPT_COLUMNS,
    "semantic_attestations": _ATTESTATION_COLUMNS,
}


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
            _decode(version_id, identity, rows)  # the whole batch, as load() reads it
        except DurableAuthorityError:
            raise
        except (StorageError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
            raise DurableAuthorityError(
                f"version {version_id!r} cannot be retained: {exc}"
            ) from exc
        identity_sha256 = _payload_sha256(identity)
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
                    return AuthorityCommit(version_id, latest["sequence"], False,
                                           latest["snapshot_sha256"])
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
            return AuthorityCommit(version_id, sequence, created, snapshot_sha256)
        raise DurableAuthorityError(
            f"version {version_id!r} could not be committed after {_COMMIT_ATTEMPTS} attempts")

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
        return _envelope({
            "kind": _IDENTITY_KIND, "version_id": version_id,
            "origin_key": _origin_identity_key(conn), "strategy": list(strategy),
            "version": list(version), "provenance": provenance.to_document(),
            "provenance_sha256": record.provenance_sha256, "design_id": design_id,
            "design_json": design[0],
        }, signer)

    # -- reads ----------------------------------------------------------------

    def _latest(self, version_id: str, signer) -> dict[str, Any] | None:
        """The verified newest commit of `version_id`, or `None` when none exists."""
        sequences = []
        try:
            for name in self._commits.names():
                match = _COMMIT_NAME.match(name)
                if match and match["version"] == version_id:
                    sequences.append(int(match["sequence"]))
        except StorageError as exc:
            raise DurableAuthorityError(f"the authority commits cannot be listed: {exc}") from exc
        heads = self._heads(version_id, signer)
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

    def _heads(self, version_id: str, signer) -> dict[int, str]:
        """Every verified head record of `version_id`: sequence -> commit digest.

        Head records are WRITE-ONCE, one per commit (`<version_id>.head.<seq>.json`),
        created exclusively like the commits themselves; the effective head is the
        highest one present. Nothing is ever replaced, so a slow writer cannot move
        the head back under a newer commit.
        """
        heads: dict[int, str] = {}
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
        """
        signer = self._signer(required=False)
        names = self._intent_names()  # listed BEFORE the chain (see `_intents`)
        latest = self._latest(version_id, signer)
        if latest is None:
            if any(_INTENT_NAME.match(n)["version"] == version_id for n in names):
                raise DurableAuthorityError(
                    f"version {version_id!r} has intents but no durable commit")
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
        identity, rows = latest["identity"], latest["rows"]
        strategy, version, evidence, smoke, attestations, qualification = _decode(
            version_id, identity, rows)
        try:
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
            qualification=qualification, pending_intents=pending,
        )


_CONTEXT_FACTS = ("design_id", "campaign_id", "candidate_id", "provenance_sha256")


def _payload_sha256(payload: Mapping[str, Any]) -> str:
    """The digest of a signed document's PAYLOAD: stable across a signer rotation."""
    return _sha256(_canonical(payload).encode("utf-8"))


def _decode(version_id: str, identity: Mapping[str, Any], rows: Mapping[str, Any]):
    """Parse one identity + snapshot with the origin's readers and qualify it.

    The ONE decoding path: `retain()` runs it over the proposed batch before any
    write and `load()` over the committed one, so nothing can be committed that
    a later load would refuse. Every evidence context must carry the native
    subject (`_CONTEXT_FACTS` matching its own row, plus a complete smoke
    subject); a context missing them is refused, never read as "no smoke".
    """
    from rtb.strategy_library.service import (
        _smoke_subject_from_context,
        native_smoke_check_from_rows,
        qualification_from_evidence,
    )

    try:
        strategy = _strategy_record(tuple(identity["strategy"]))
        version = _version_record(tuple(identity["version"]))
        evidence = tuple(_evidence_record(tuple(row)) for row in rows["technical_evidence"])
        smoke = tuple(_smoke_receipt_record(tuple(row))
                      for row in rows["native_smoke_receipts"])
        attestations = tuple(_attestation_record(tuple(row))
                             for row in rows["semantic_attestations"])
    except (StorageError, TypeError, ValueError, KeyError) as exc:
        raise DurableAuthorityError(
            f"version {version_id!r} records are malformed: {exc}"
        ) from exc
    if (version.version_id != version_id
            or version.provenance_sha256 != identity.get("provenance_sha256")
            or _payload_sha256(identity.get("provenance")) != version.provenance_sha256
            or _manifest_sha256_of_json(version.manifest_json) != version.manifest_sha256
            or strategy.library_strategy_id != version.library_strategy_id):
        raise DurableAuthorityError(
            f"version {version_id!r} identity does not match its own pinned digests")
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
