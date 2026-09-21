"""Validated, read-only source declarations for the final-results report.

This leaf intentionally contains no SQLite access.  It resolves only named,
repository-confined sources; the report projection owns read-only connections.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class FinalResultsSource:
    source_id: str
    label: str
    path: Path
    campaign_id: str | None
    artifact_root: Path | None = None


class FinalResultsSourceError(ValueError):
    """A final-results source declaration is invalid or unsafe."""


def default_final_results_sources_path(repo_root: Path) -> Path:
    return repo_root / "config" / "final-results-sources.json"


def _confined_path(value: object, *, repo_root: Path) -> Path:
    if not isinstance(value, str) or not value:
        raise FinalResultsSourceError("source database must be a non-empty string")
    candidate = Path(value)
    if candidate.is_absolute():
        raise FinalResultsSourceError("source database paths must be repository-relative")
    resolved = (repo_root / candidate).resolve()
    try:
        resolved.relative_to(repo_root)
    except ValueError as exc:
        raise FinalResultsSourceError("source database path escapes the repository") from exc
    return resolved


def load_final_results_sources(
    path: str | Path,
    *,
    api_db_path: str | Path,
    repo_root: Path,
) -> tuple[FinalResultsSource, ...]:
    """Load the finite source allowlist, resolving ``database: api`` safely."""
    registry_path = Path(path)
    try:
        parsed = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FinalResultsSourceError(f"cannot read final-results sources: {exc}") from exc
    if not isinstance(parsed, dict) or set(parsed) != {"schema_version", "sources"}:
        raise FinalResultsSourceError("final-results registry has unsupported top-level keys")
    if parsed.get("schema_version") != 1:
        raise FinalResultsSourceError("final-results registry schema_version must be 1")
    entries = parsed.get("sources")
    if not isinstance(entries, list) or not entries:
        raise FinalResultsSourceError("final-results sources must contain a non-empty sources list")
    root = repo_root.resolve()
    source_ids: set[str] = set()
    paths: set[Path] = set()
    result: list[FinalResultsSource] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise FinalResultsSourceError("each final-results source must be an object")
        allowed_keys = {"id", "label", "database", "campaign_id", "artifact_root"}
        if not set(entry) <= allowed_keys or set(entry) - {"campaign_id", "artifact_root"} != {
            "id",
            "label",
            "database",
        }:
            raise FinalResultsSourceError("final-results source has unsupported or missing keys")
        source_id = entry.get("id")
        valid_id = (
            isinstance(source_id, str)
            and bool(source_id)
            and source_id.isascii()
            and source_id.replace("-", "").replace("_", "").isalnum()
        )
        if not valid_id:
            raise FinalResultsSourceError("source id must be a non-empty ASCII alphanumeric slug")
        if source_id in source_ids:
            raise FinalResultsSourceError(f"duplicate final-results source id '{source_id}'")
        label = entry.get("label")
        if not isinstance(label, str) or not label.strip():
            raise FinalResultsSourceError("source label must be a non-empty string")
        database = entry.get("database")
        if database == "api":
            resolved = Path(api_db_path).resolve()
        else:
            resolved = _confined_path(database, repo_root=root)
        if resolved in paths:
            raise FinalResultsSourceError(f"duplicate final-results source path '{resolved}'")
        campaign_id = entry.get("campaign_id")
        if campaign_id is not None and (not isinstance(campaign_id, str) or not campaign_id):
            raise FinalResultsSourceError(
                "source campaign_id must be a non-empty string when supplied"
            )
        source_ids.add(source_id)
        paths.add(resolved)
        artifact_root = (
            _confined_path(entry["artifact_root"], repo_root=root)
            if "artifact_root" in entry
            else None
        )
        result.append(FinalResultsSource(source_id, label, resolved, campaign_id, artifact_root))
    return tuple(result)
