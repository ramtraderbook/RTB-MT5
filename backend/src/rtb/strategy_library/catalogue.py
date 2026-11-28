"""Federated, read-only projection of every registered strategy-library source.

Feature `automatic-strategy-catalogue`, work unit AC2a. Publication from a
durable SQLite database records an opaque origin reference (AC1,
`rtb.strategy_library.origins`). This module is the READ side: one catalogue
answer that covers the database this process serves PLUS every origin the shared
artifact root names -- no copy, no ATTACH, no merge, and no migration of any
origin's database.

WHAT IT NEVER DOES, stated because each of these would be a silent lie about
what an operator is looking at:

- it never writes. No descriptor is created, no `origins` directory is made
  (a GET must not provision the registry), no row is inserted, no connection
  other than `mode=ro` + `PRAGMA query_only=ON` is ever opened, and the whole
  origin read runs inside one `BEGIN` whose `total_changes` must still be zero
  when it ends. `immutable=1` is never used: it would hide a real WAL instead of
  reporting it;
- it never migrates or seeds. `rtb.storage.db.connect()` is not reachable from
  here, so an origin that is a migration behind keeps its bytes;
- it never merges identity. Two databases listing the same
  `library_strategy_id` are TWO groups, because fusing them would let one
  origin's versions stand in for another's;
- it never leaks a location. An unusable origin is reported by its opaque
  64-hex key and a stable, path-free reason; the fault itself goes to the local
  log, where a diagnostic belongs.

AN UNUSABLE ORIGIN IS PARTIAL, NOT FATAL. A registered origin whose descriptor
is malformed, whose database is gone or replaced, or whose schema this build
cannot read is reported in `unavailable` with `partial=True` while the primary
catalogue keeps serving. That is the difference between "nothing was ever
published here" and "something is here and I cannot see it", and it is the
reason this reader has its own small failure vocabulary rather than a 500.

THE ORIGIN'S OWN SCHEMA IS CHECKED, NOT A VERSION NUMBER. An origin is accepted
when it holds the ordinary tables and the minimum columns this projection
actually reads -- derived from the authoritative column lists in
`rtb.storage.strategy_library`, never restated here. Gating on the global
`user_version` would hide every archive behind the next unrelated migration,
which is exactly what an origin must not do.

LAYERING. Importing this module costs stdlib plus the origin reference codec.
The preview/storage graph is imported INSIDE the functions that use it, the same
deferral `rtb.api.routes.strategy_library` already applies, so the API's import
layer does not gain a new eager edge here. Note that
`rtb.strategy_library.__init__` eagerly re-exports the publication service, so
reaching `rtb.strategy_library.origins` at all loads it: that is a known property
of the package, and the AC2b adapter defers importing THIS module for it.

COOPERATIVE CUSTODY, NOT ISOLATION. Descriptor and database leaves are refused
when they are links, reparse points, reachable by a second name, or when their
physical identity moves across the open/read boundary. No descriptor-relative
(open-by-handle) primitive exists for this, so a redirect that appears and
disappears entirely between two checks is not claimed to be impossible.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from rtb.strategy_library.catalogue_origins import (
    _REGISTRY_LIMIT,
    MAX_ORIGIN_REFERENCES,
    CatalogueOriginError,
    CatalogueOriginSession,
    _enumerate_origins,
    _primary_identity,
    open_origin,
    require_library_tables,
    resolve_origin,
)
from rtb.strategy_library.catalogue_origins import _table_requirements as _table_requirements

__all__ = [
    "MAX_ENUMERATED_ENTRIES_PER_ORIGIN",
    "MAX_ORIGIN_REFERENCES",
    "CatalogueOriginError",
    "CatalogueOriginGroup",
    "CatalogueOriginSession",
    "CatalogueOriginUnavailable",
    "StrategyCatalogueProjection",
    "open_origin",
    "project_catalogue",
    "require_library_tables",
    "resolve_origin",
]

logger = logging.getLogger(__name__)

MAX_ENUMERATED_ENTRIES_PER_ORIGIN = 1024
"""How many strategy groups one origin may contribute before it is refused.

Also an internal budget. Exceeding it is reported against that origin's key, so
the operator sees an origin this reader declined to enumerate rather than a
truncated list presented as the origin's whole content.
"""

_ENTRY_LIMIT = "origin_entry_limit_exceeded"
_READ_FAILED = "origin_read_failed"


@dataclass(frozen=True, slots=True)
class CatalogueOriginUnavailable:
    """One source the catalogue could not read, by opaque key and generic reason.

    `origin_key` is `None` only for a REGISTRY-level fault, where no individual
    reference can be named.
    """

    origin_key: str | None
    reason: str

    def to_document(self) -> dict[str, object]:
        """The decided payload shape: exactly `origin_key` and `reason`, nothing else.

        A closed pair, deliberately: a location field is unrepresentable here,
        which is a stronger guarantee than filtering one out later.
        """
        return {"origin_key": self.origin_key, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class CatalogueOriginGroup:
    """One source's contribution: its strategy groups, as their own documents.

    `origin_key` is `None` for the primary database this process serves, and the
    reference's 64-hex key for an external one. The strategy documents are the
    preview projection's own `to_document()` output, unchanged: this reader
    re-derives no metadata and restates no contract.
    """

    origin_key: str | None
    strategies: tuple[Mapping[str, object], ...]

    def to_documents(self) -> list[dict[str, object]]:
        """This source's group documents, each tagged with the source it came from."""
        return [{**dict(item), "origin_key": self.origin_key} for item in self.strategies]


@dataclass(frozen=True, slots=True)
class StrategyCatalogueProjection:
    """The whole catalogue answer: groups, what could not be read, and whether it is whole."""

    groups: tuple[CatalogueOriginGroup, ...]
    unavailable: tuple[CatalogueOriginUnavailable, ...]
    partial: bool

    def to_document(self) -> dict[str, object]:
        """The decided opt-in envelope: `{strategies, unavailable_origins, partial}`.

        Flat on purpose -- one `strategies` array preserves the primary answer's
        shape, and `origin_key` on each entry is what tells two identical library
        identities apart. The source-health list lives beside it rather than
        repeated per group.
        """
        return {
            "partial": self.partial,
            "strategies": [
                document for group in self.groups for document in group.to_documents()
            ],
            "unavailable_origins": [item.to_document() for item in self.unavailable],
        }


def project_catalogue(
    conn: sqlite3.Connection,
    *,
    artifact_root: str | Path,
    kernel_root: str | Path,
    durable_authority=None,
    final_results_source_for: Callable[[tuple[int, int]], str | None] | None = None,
    summary: bool = False,
) -> StrategyCatalogueProjection:
    """The catalogue: the primary database's groups, then every readable origin's.

    THE PRIMARY IS UNCHANGED AND IS NOT OPTIONAL. It is projected through the
    same read-only preview service the API already uses, with no budget applied
    and no fault swallowed: a primary failure is the surface's own failure and
    must reach the caller, not become a quietly emptier catalogue.

    EVERY ORIGIN IS ISOLATED. One unreadable reference, database or schema
    appends an `unavailable` entry and sets `partial`; the rest of the catalogue
    is still answered. An unexpected fault is caught per origin for the same
    reason and logged in full locally -- the projection carries only a code.

    AN ORIGIN NAMING THE DATABASE ALREADY BEING SERVED IS SKIPPED BY IDENTITY,
    never appended: the primary's own entries would otherwise appear twice, once
    with a key and once without. An in-memory primary has no durable origin at
    all (the writer registers nothing for one), so it can never reach that branch.

    `durable_authority` (T3b) makes the PRIMARY program catalogue also list the
    versions the program's durable authority retains, through the same verified
    preview projection; live origins are read exactly as before. Without it the
    primary is the database alone, as for every earlier caller.

    Every strategy document carries `runs`: the RUNs of ITS OWN database that used it
    (see `rtb.strategy_library.run_usage`). `final_results_source_for` maps a
    database file identity to the final-results report source that serves it, so a
    RUN with a completed final evaluation can link to its report; without it, or for
    an unregistered database, `final_results_source` stays `None`.
    """
    root = Path(os.path.abspath(str(artifact_root)))
    kernels = Path(os.path.abspath(str(kernel_root)))
    primary_identity = _primary_identity(conn)
    primary_source = _resolve_source(final_results_source_for, primary_identity)
    first = _primary_group(conn, root, kernels, durable_authority, summary=summary)
    groups = [CatalogueOriginGroup(None, _with_runs(conn, first.strategies, primary_source))]
    unavailable: list[CatalogueOriginUnavailable] = []
    keys, registry_fault = _enumerate_origins(root)
    database_reads = 0
    for key in keys:
        try:
            registration = resolve_origin(artifact_root=root, origin_key=key)
        except CatalogueOriginError as exc:
            logger.warning("catalogue origin %s is unusable: %s", key, exc)
            unavailable.append(CatalogueOriginUnavailable(key, exc.reason))
            continue
        if primary_identity is not None and (
            registration.device,
            registration.file_index,
        ) == primary_identity:
            primary = groups[0]
            groups[0] = CatalogueOriginGroup(
                None, _with_runs(conn, _source_documents(
                    conn, root, key, primary.strategies, unavailable
                ), primary_source),
            )
            continue
        # Unusable references and the primary must not spend an external read.
        if database_reads == MAX_ORIGIN_REFERENCES:
            registry_fault = registry_fault or _REGISTRY_LIMIT
            continue
        database_reads += 1
        try:
            with open_origin(
                artifact_root=root, kernel_root=kernels, origin_key=key
            ) as session:
                service = session.preview()
                views = service.list_library(summary=True) if summary else service.list_library()
                documents = _source_documents(
                    session.connection, root, key,
                    tuple(view.to_document(summary=summary) for view in views), unavailable,
                )
                documents = _with_runs(
                    session.connection, documents,
                    _resolve_source(
                        final_results_source_for,
                        (registration.device, registration.file_index),
                    ),
                )
            if len(documents) > MAX_ENUMERATED_ENTRIES_PER_ORIGIN:
                raise CatalogueOriginError(
                    _ENTRY_LIMIT,
                    f"the source lists more than {MAX_ENUMERATED_ENTRIES_PER_ORIGIN} strategies",
                )
        except CatalogueOriginError as exc:
            logger.warning("catalogue origin %s could not be read: %s", key, exc)
            unavailable.append(CatalogueOriginUnavailable(key, exc.reason))
            continue
        except Exception:
            logger.warning("catalogue origin %s failed unexpectedly", key, exc_info=True)
            unavailable.append(CatalogueOriginUnavailable(key, _READ_FAILED))
            continue
        groups.append(
            CatalogueOriginGroup(
                origin_key=key,
                strategies=documents,
            )
        )
    if registry_fault is not None:
        unavailable.append(CatalogueOriginUnavailable(None, registry_fault))
    return StrategyCatalogueProjection(
        groups=tuple(groups),
        unavailable=tuple(unavailable),
        partial=bool(unavailable),
    )


def strategy_source_reference(conn, *, artifact_root, origin_key, strategy_document):
    """Optional folder for the exact source selected by a version dossier."""
    root = Path(os.path.abspath(str(artifact_root)))
    key = origin_key
    if key is None:
        identity = _primary_identity(conn)
        keys, _fault = _enumerate_origins(root)
        for candidate in keys:
            try:
                registration = resolve_origin(artifact_root=root, origin_key=candidate)
            except CatalogueOriginError:
                continue
            if (registration.device, registration.file_index) == identity:
                key = candidate
                break
    if key is None:
        return {}
    documents = _source_documents(conn, root, key, (strategy_document,), [])
    selected = next(
        (item for item in documents
         if item["library_strategy_id"] == strategy_document["library_strategy_id"]), {}
    )
    return {field: selected[field] for field in ("workspace_directory", "authorship")
            if field in selected}


def _resolve_source(
    resolver: Callable[[tuple[int, int]], str | None] | None,
    identity: tuple[int, int] | None,
) -> str | None:
    """The report source serving one database file, or None when none is known."""
    if resolver is None or identity is None:
        return None
    try:
        return resolver(identity)
    except Exception:
        logger.warning("final-results source lookup failed", exc_info=True)
        return None


def _with_runs(conn, documents, report_source):
    """Each strategy document plus the RUNs its own database recorded for it."""
    from rtb.strategy_library.run_usage import project_run_usage

    result = []
    for document in documents:
        runs = project_run_usage(conn, str(document["library_strategy_id"]))
        if runs is not None:
            runs = [{**run, "final_results_source": (
                report_source if run["final_verdict"] is not None else None
            )} for run in runs]
        result.append({**dict(document), "runs": runs})
    return tuple(result)


def _source_documents(conn, root, key, documents, unavailable):
    """Optional source authority cannot hide existing published/pending evidence."""
    from rtb.strategy_library.authorship import overlay_authored_sources
    from rtb.strategy_library.origins import OriginRegistrationError

    try:
        return overlay_authored_sources(
            conn, artifact_root=root, origin_key=key, documents=documents,
            limit=MAX_ENUMERATED_ENTRIES_PER_ORIGIN,
        )
    except (CatalogueOriginError, OriginRegistrationError, sqlite3.Error):
        unavailable.append(CatalogueOriginUnavailable(key, "origin_reference_unusable"))
        return documents


def _primary_group(
    conn: sqlite3.Connection, artifact_root: Path, kernel_root: Path, durable_authority=None,
    *, summary: bool = False,
) -> CatalogueOriginGroup:
    """The primary database's own groups, through the existing read-only projection."""
    from rtb.strategy_library.preview import StrategyLibraryPreviewService

    service = StrategyLibraryPreviewService(
        conn, artifact_root=artifact_root, kernel_root=kernel_root,
        durable_authority=durable_authority,
    )
    views = service.list_library(summary=True) if summary else service.list_library()
    return CatalogueOriginGroup(
        origin_key=None,
        strategies=tuple(view.to_document(summary=summary) for view in views),
    )
