"""Resolve a new authored revision's group without transferring parent authority."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, fields
from pathlib import Path

from rtb.storage.authored_revisions import (
    AuthoredRevisionBinding,
    AuthoredRevisionError,
    _validate,
)
from rtb.storage.errors import StorageError
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewError,
    StrategyLibraryPreviewService,
    _require_digest,
    _require_identifier,
)


class AuthoredRevisionResolutionError(ValueError):
    """The requested parent or its immutable group cannot be authenticated."""


@dataclass(frozen=True, slots=True)
class AuthoredRevisionDeclaration:
    version_id: str
    expected_manifest_sha256: str

    def __post_init__(self) -> None:
        try:
            _require_identifier(self.version_id, field_name="version_id")
            _require_digest(self.expected_manifest_sha256, field_name="expected_manifest_sha256")
        except StrategyLibraryPreviewError as exc:
            raise AuthoredRevisionResolutionError("invalid authored revision selector") from exc

    @classmethod
    def parse(cls, document: object) -> AuthoredRevisionDeclaration:
        """Parse exactly the two explicit selector fields, with no defaults."""
        if not isinstance(document, dict) or set(document) != {
            "version_id", "expected_manifest_sha256"
        }:
            raise AuthoredRevisionResolutionError("authored revision selector requires two fields")
        return cls(**document)


def _identity(record: object) -> tuple[object, ...]:
    """Compare every persisted field except the database-local integer key."""
    return tuple(getattr(record, field.name) for field in fields(record) if field.name != "id")


def prepare_authored_revision(
    conn: sqlite3.Connection,
    *,
    design_id: str,
    campaign_id: int,
    declaration: AuthoredRevisionDeclaration,
    artifact_root: str | Path,
    kernel_root: str | Path,
    durable_authority=None,
) -> AuthoredRevisionBinding:
    """Resolve a parent and prepare an unwritten binding for a future draft."""
    if not isinstance(declaration, AuthoredRevisionDeclaration):
        raise AuthoredRevisionResolutionError("expected a parsed authored revision selector")
    try:
        # The general resolver prefers local history. Authenticate a configured durable
        # authority first, even when that local branch would otherwise hide its failure.
        durable = (
            None if durable_authority is None else durable_authority.load(declaration.version_id)
        )
        source = StrategyLibraryPreviewService(
            conn, artifact_root=artifact_root, kernel_root=kernel_root,
            durable_authority=durable_authority,
        ).resolve_source(declaration.version_id)
        version, group = source.version, source.strategy
        if group is None or version.version_id != declaration.version_id:
            raise AuthoredRevisionResolutionError("parent group identity is unavailable")
        if version.manifest_sha256 != declaration.expected_manifest_sha256:
            raise AuthoredRevisionResolutionError("parent manifest does not match selector")
        if version.library_strategy_id != group.library_strategy_id:
            raise AuthoredRevisionResolutionError("parent group identity disagrees with version")
        if durable is not None and (
            _identity(version) != _identity(durable.version)
            or _identity(group) != _identity(durable.strategy)
        ):
            raise AuthoredRevisionResolutionError("local and durable parent identities disagree")
        binding = AuthoredRevisionBinding(
            design_id=design_id, campaign_id=campaign_id,
            parent_version_id=version.version_id,
            expected_manifest_sha256=version.manifest_sha256,
            parent_provenance_sha256=version.provenance_sha256,
            library_strategy_id=group.library_strategy_id, group_name=group.name,
            group_description=group.description, group_created_at_utc=group.created_at_utc,
        )
        _validate(binding)
        return binding
    except (StorageError, StrategyLibraryPreviewError, AuthoredRevisionError, OSError) as exc:
        raise AuthoredRevisionResolutionError(
            "authored revision parent cannot be verified"
        ) from exc


def verify_stored_authored_revision(
    conn: sqlite3.Connection,
    *,
    binding: AuthoredRevisionBinding,
    artifact_root: str | Path,
    kernel_root: str | Path,
    durable_authority=None,
) -> AuthoredRevisionBinding:
    """Re-resolve a binding's parent and refuse any identity drift."""
    if not isinstance(binding, AuthoredRevisionBinding):
        raise AuthoredRevisionResolutionError("expected an authored revision binding")
    actual = prepare_authored_revision(
        conn, design_id=binding.design_id, campaign_id=binding.campaign_id,
        declaration=AuthoredRevisionDeclaration(
            binding.parent_version_id, binding.expected_manifest_sha256,
        ), artifact_root=artifact_root, kernel_root=kernel_root,
        durable_authority=durable_authority,
    )
    if actual != binding:
        raise AuthoredRevisionResolutionError("stored authored revision identity disagrees")
    return actual
