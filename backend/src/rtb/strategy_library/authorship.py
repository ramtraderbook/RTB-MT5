"""Read-only source presence, not publication or technical qualification.

Only an explicit origin/workspace binding authorizes directory references. Native
legacy slug rules are retained on reads; no database-parent or source-hash guess
is an authorship or reuse binding. Filesystem checks are cooperative observations,
not isolation against a redirect wholly between checks.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
from collections.abc import Mapping, Sequence
from pathlib import Path

from rtb.storage.authored_revisions import AuthoredRevisionError, AuthoredRevisionRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import StrategyLibraryPublicationRepository
from rtb.strategy_library.catalogue_origins import CatalogueOriginError, resolve_origin_workspace
from rtb.strategy_library.origins import (
    OriginRegistrationError,
    _is_link_like,
    _reject_alias_components,
    _workspace_identity,
)

# Same legacy slug grammar as native authoring, not the newer creation-date gate.
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")


def overlay_authored_sources(
    conn: sqlite3.Connection,
    *,
    artifact_root: Path,
    origin_key: str,
    documents: Sequence[Mapping[str, object]],
    limit: int,
) -> tuple[dict[str, object], ...]:
    """Overlay actual sources within ONE origin, retaining all existing evidence.

    Missing legacy binding leaves the original documents unchanged. Invalid
    binding raises a generic origin fault; the caller retains the base library
    contribution while reporting the unavailable optional source projection.
    """
    root = resolve_origin_workspace(artifact_root=artifact_root, origin_key=origin_key)
    if root is None:
        return tuple(dict(document) for document in documents)
    root_identity = _workspace_identity(root)
    repository = StrategyDesignRepository(conn)
    subjects = repository.list_authored_for_library(limit=limit + 1)
    if len(subjects) > limit:
        raise CatalogueOriginError(
            "origin_entry_limit_exceeded", "the source subject enumeration exceeds its limit"
        )
    groups = {str(item["library_strategy_id"]): dict(item) for item in documents}
    for subject in subjects:
        if not isinstance(subject.design_id, str) or not _SLUG.fullmatch(subject.design_id):
            continue
        try:
            binding = AuthoredRevisionRepository(conn).get(subject.design_id)
        except AuthoredRevisionError as exc:
            raise CatalogueOriginError(
                "origin_reference_unusable", "the authored revision binding is unusable"
            ) from exc
        try:
            design = json.loads(subject.design_json)
            strategy_id = design.get("strategy_id") if isinstance(design, dict) else None
            if not isinstance(strategy_id, str) or not _SLUG.fullmatch(strategy_id):
                continue
            directory = _source_directory(root, subject.design_id, strategy_id)
        except (ValueError, TypeError, OSError, OriginRegistrationError):
            continue
        if directory is None:
            continue
        if binding is not None:
            bound_versions = StrategyLibraryPublicationRepository(conn).versions_bound_to_subject(
                design_id=subject.design_id,
                campaign_id=repository.library_campaign_id(subject.design_id),
            )
            document = groups.setdefault(binding.library_strategy_id, {
                "library_strategy_id": binding.library_strategy_id,
                "name": binding.group_name,
                "description": binding.group_description,
                "created_at_utc": binding.group_created_at_utc,
                "versions": [], "pending_registrations": [],
            })
            if any(version["version_id"] in bound_versions for version in document["versions"]):
                continue
            for field, expected in (("name", binding.group_name),
                                    ("description", binding.group_description),
                                    ("created_at_utc", binding.group_created_at_utc)):
                if document.get(field) is not None and document[field] != expected:
                    raise CatalogueOriginError(
                        "origin_reference_unusable", "authored revision group identity conflicts"
                    )
            drafts = list(document.get("authored_revision_drafts", ()))
            drafts.append({
                "design_id": subject.design_id, "origin_key": origin_key,
                "workspace_directory": directory, "authorship": "authored_draft",
            })
            document["authored_revision_drafts"] = drafts
            continue
        key = f"strategy-{subject.design_id}"
        document = groups.setdefault(key, {
            "library_strategy_id": key,
            "name": None,
            "description": None,
            "created_at_utc": None,
            "versions": [],
            "pending_registrations": [],
        })
        # A durable retained version with the same name can come from another
        # origin. Names alone cannot attach its dossier to a local workspace.
        if document["versions"]:
            bound_versions = StrategyLibraryPublicationRepository(conn).versions_bound_to_subject(
                design_id=subject.design_id,
                campaign_id=repository.library_campaign_id(subject.design_id),
            )
            if any(version["version_id"] not in bound_versions for version in document["versions"]):
                continue
        document["workspace_directory"] = directory
        document["authorship"] = (
            "registered" if document["versions"] or document["pending_registrations"]
            else "authored_draft"
        )
    final_root = resolve_origin_workspace(artifact_root=artifact_root, origin_key=origin_key)
    if _workspace_identity(root) != root_identity or final_root != root:
        raise CatalogueOriginError("origin_reference_unusable", "the source workspace changed")
    return tuple(groups.values())


def _source_directory(root: Path, design_id: str, strategy_id: str) -> str | None:
    directory = root / design_id
    experts = directory / "Experts"
    _reject_alias_components(experts)
    directory_identity = _workspace_identity(directory)
    preferred = experts / f"{strategy_id}.mq5"
    _reject_alias_components(preferred)
    if preferred.exists():
        reference = _observed_source(directory, preferred, directory_identity)
        if reference is not None:
            return reference
    # Native writes accept any safe bare MQ5 filename. Empty files do not
    # establish source presence, but must not hide another actual source.
    with os.scandir(experts) as entries:
        for ordinal, entry in enumerate(entries):
            if ordinal >= 1024:
                raise CatalogueOriginError(
                    "origin_entry_limit_exceeded", "the source directory exceeds its limit"
                )
            if Path(entry.name).suffix != ".mq5" or entry.name == preferred.name:
                continue
            try:
                reference = _observed_source(directory, experts / entry.name, directory_identity)
            except (OSError, OriginRegistrationError):
                continue
            if reference is not None:
                return reference
    return None


def _observed_source(directory: Path, source: Path, directory_identity) -> str | None:
    _reject_alias_components(source)
    info = os.lstat(source)
    if (_is_link_like(info) or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1 or info.st_size <= 0):
        return None
    reference = str(directory.resolve(strict=True))
    after = os.lstat(source)
    _reject_alias_components(source)
    if ((after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            != (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
            or _is_link_like(after) or after.st_nlink != 1
            or _workspace_identity(directory) != directory_identity):
        return None
    return reference
