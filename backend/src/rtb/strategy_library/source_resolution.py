"""One verified source for a library version, local or durable (T4b2a).

A reuse preview must judge ONE consistent view of a version: its identity, its
technical evidence, its semantic attestation, the original design its own
records bind, and the qualification computed from those exact rows. This
module resolves that view once, from one of two authorities, and never mixes
them:

- `local`: this database holds the version's OWN native history -- at least
  one technical evidence row. Evidence rows have a foreign key to this
  database's designs and are bound to the version's provenance, so a target RUN
  that never authored the version cannot hold them. The existing readers are
  used unchanged, and malformed local rows raise; they never fall back.
- `durable`: no local history, but the program-owned durable authority holds
  the version. Its DEFAULT load is used, so an unresolved intent, a missing or
  tampered commit or a foreign signature refuses; `allow_pending` is never used
  here. A local catalog row for the same version (an imported catalog) must
  equal the durable identity in every non-id column. Its authored account is
  the authority's signed attestation (T4b2c), or absent; the origin is never
  consulted for it.

A local version with no evidence and no durable commit stays `local`, exactly as
before (an unqualified or unpublished state is reported, never invented).
Nothing here writes, and no origin database is ever opened.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from dataclasses import dataclass
from typing import Literal

from rtb.storage.errors import StorageError
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    LibrarySemanticAttestationRecord,
    LibraryStrategyRecord,
    LibraryTechnicalEvidenceRecord,
    LibraryVersionRecord,
    StrategyLibraryPublicationRepository,
    StrategyLibraryRepository,
)
from rtb.strategy_library.authored_account import AuthoredAccount
from rtb.strategy_library.models import TechnicalQualification

__all__ = [
    "ResolvedVersionSource",
    "SourceResolutionRefusedError",
    "local_version_qualification",
    "resolve_version_source",
]


class SourceResolutionRefusedError(StorageError):
    """A version's durable source cannot be verified, so it is never admitted."""


@dataclass(frozen=True, slots=True)
class ResolvedVersionSource:
    """One verified, immutable view of a library version's source and proof."""

    origin: Literal["local", "durable"]
    strategy: LibraryStrategyRecord | None
    version: LibraryVersionRecord
    evidence: tuple[LibraryTechnicalEvidenceRecord, ...]
    attestation: LibrarySemanticAttestationRecord | None
    original_design_id: str | None
    recorded_directions: tuple[str, ...] | None
    design_binding_problem: str | None
    original_design_json: str | None
    qualification: TechnicalQualification | None
    durable_sequence: int | None = None
    authored_account: AuthoredAccount | None = None
    """The durable source's verified authored-account fact; always `None` for a local
    source, whose preview derives the account from this database instead."""
    pending: bool = False
    """Only ever `True` for an INSPECTION resolution (T3b) of a durable version with
    an unresolved intent: its committed qualification may be superseded, so it is
    never presented as current and never admitted."""


def local_version_qualification(
    publication: StrategyLibraryPublicationRepository, record: LibraryVersionRecord
) -> TechnicalQualification | None:
    """The ONE local qualification reading: current evidence plus native smoke rows."""
    from rtb.strategy_library.service import (
        StrategyLibraryPublicationService,
        qualification_from_evidence,
    )

    if record.provenance_sha256 is None:
        return None
    current = publication.current_technical_evidence(record.version_id)
    return qualification_from_evidence(
        version_id=record.version_id,
        provenance_sha256=record.provenance_sha256,
        current=current,
        smoke_override=StrategyLibraryPublicationService.current_native_smoke_check(
            publication, current=current
        ),
    )


def resolve_version_source(
    conn: sqlite3.Connection,
    version_id: str,
    *,
    repository: StrategyLibraryRepository,
    publication: StrategyLibraryPublicationRepository,
    durable=None,
    inspect: bool = False,
) -> ResolvedVersionSource | None:
    """Resolve `version_id` to one verified source, or `None` when nothing holds it.

    Every local read happens inside ONE read snapshot, so a refresh another
    connection commits meanwhile can never split the evidence from the
    qualification computed from it. With no caller transaction a deferred
    read transaction is opened and closed here (nothing is written); a caller's
    own open transaction is read in place and left untouched.

    `inspect=True` (T3b, list and detail ONLY) reads a durable version with an
    unresolved intent instead of refusing it, marking the source `pending`.
    Admission paths -- preview and materialization -- never pass it.
    """
    owned = not conn.in_transaction
    if owned:
        conn.execute("BEGIN")  # deferred: a read snapshot (WAL), no write lock
    try:
        return _resolve(conn, version_id, repository=repository,
                        publication=publication, durable=durable, inspect=inspect)
    finally:
        if owned and conn.in_transaction:
            conn.execute("COMMIT")  # ends the read snapshot; nothing was written


def _resolve(conn, version_id, *, repository, publication, durable, inspect=False):
    record = repository.get_version(version_id)
    evidence = (
        () if record is None else tuple(publication.list_technical_evidence(version_id))
    )
    if record is not None and (evidence or durable is None or not _exported(durable, version_id)):
        return _local(conn, record, evidence, repository=repository, publication=publication)
    if durable is None or not _exported(durable, version_id):
        return None
    return _durable(version_id, durable, local_record=record, repository=repository,
                    inspect=inspect)


def _local(conn, record, evidence, *, repository, publication) -> ResolvedVersionSource:
    attestation = (
        None
        if record.provenance_sha256 is None
        else publication.native_semantic_attestation(record.provenance_sha256)
    )
    design_id, recorded, problem = _binding(evidence, record.provenance_sha256)
    design_json = None
    if problem is None and design_id is not None:
        row = StrategyDesignRepository(conn).get(design_id)
        design_json = None if row is None else row.design_json
    return ResolvedVersionSource(
        origin="local",
        strategy=repository.get_strategy(record.library_strategy_id),
        version=record,
        evidence=evidence,
        attestation=attestation,
        original_design_id=design_id,
        recorded_directions=recorded,
        design_binding_problem=problem,
        original_design_json=design_json,
        qualification=local_version_qualification(publication, record),
    )


def _durable(version_id, durable, *, local_record, repository,
             inspect=False) -> ResolvedVersionSource:
    from rtb.strategy_library.authority import DurableAuthorityError

    try:
        # The DEFAULT load refuses a pending intent; only inspection reads past it.
        view = durable.load(version_id, allow_pending=inspect)
    except (DurableAuthorityError, OSError) as exc:
        raise SourceResolutionRefusedError(
            f"library version {version_id!r} has no admissible durable source "
            f"({type(exc).__name__}): its durable proof is pending, missing or unverifiable"
        ) from exc
    if local_record is not None and _columns(local_record) != _columns(view.version):
        raise SourceResolutionRefusedError(
            f"the local catalog row of library version {version_id!r} disagrees with its "
            "durable identity; refusing rather than choosing between them")
    local_strategy = repository.get_strategy(view.strategy.library_strategy_id)
    if local_strategy is not None and _columns(local_strategy) != _columns(view.strategy):
        raise SourceResolutionRefusedError(
            f"the local catalog strategy {view.strategy.library_strategy_id!r} disagrees with "
            "the durable identity of the version; refusing rather than choosing between them")
    provenance = view.version.provenance_sha256
    attestations = [item for item in view.attestations if item.provenance_sha256 == provenance]
    design_id, recorded, problem = _binding(view.evidence, provenance)
    return ResolvedVersionSource(
        origin="durable",
        strategy=view.strategy,
        version=view.version,
        evidence=tuple(view.evidence),
        attestation=attestations[-1] if attestations else None,
        original_design_id=design_id,
        recorded_directions=recorded,
        design_binding_problem=problem,
        original_design_json=(
            view.design_json if problem is None and design_id is not None else None),
        qualification=view.qualification,
        durable_sequence=view.sequence,
        authored_account=view.authored_account,
        pending=bool(view.pending_intents),
    )


def _binding(evidence, provenance_sha256):
    from rtb.strategy_library.preview import _version_bound_direction_record

    return _version_bound_direction_record(evidence, provenance_sha256)


def _exported(durable, version_id: str) -> bool:
    """Whether ANY durable record names this version (T3b: not only a first commit).

    A version whose first commit went missing is therefore resolved durably and
    refused by the verified load, never mistaken for an unknown version.
    """
    from rtb.strategy_library.authority import DurableAuthorityError

    try:
        return version_id in durable.version_ids()
    except DurableAuthorityError as exc:
        raise SourceResolutionRefusedError(
            "the durable library authority cannot be enumerated, so no version can be "
            "resolved from it"
        ) from exc


def _columns(record) -> dict[str, object]:
    """Every column of a catalog record except its database-local integer key."""
    return {field.name: getattr(record, field.name)
            for field in dataclasses.fields(record) if field.name != "id"}
