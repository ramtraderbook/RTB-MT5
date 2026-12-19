"""Validated, read-only source declarations for the final-results report.

This leaf intentionally contains no SQLite access.  It resolves only named,
repository-confined sources; the report projection owns read-only connections.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class FinalResultsSource:
    source_id: str
    label: str
    path: Path
    campaign_id: str | None
    artifact_root: Path | None = None
    discovered: bool = False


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


def _valid_source_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value.isascii()
        and value.replace("-", "").replace("_", "").isalnum()
    )


def _discovery_roots(value: object, *, repo_root: Path) -> tuple[tuple[Path, str], ...]:
    if not isinstance(value, list):
        raise FinalResultsSourceError("final-results discovery_roots must be a list")
    roots: list[tuple[Path, str]] = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != {"root", "database"}:
            raise FinalResultsSourceError(
                "final-results discovery root has unsupported or missing keys"
            )
        database = entry["database"]
        if (
            not isinstance(database, str)
            or not database
            or Path(database).name != database
            or database in {".", ".."}
        ):
            raise FinalResultsSourceError("discovery database must be a bare filename")
        roots.append((_confined_path(entry["root"], repo_root=repo_root), database))
    return tuple(roots)


def _discovered_source_id(path: Path) -> str:
    identity = os.stat(path)
    material = f"{identity.st_dev}:{identity.st_ino}".encode("ascii")
    return f"discovered-{hashlib.sha256(material).hexdigest()}"


def _discover_sources(
    roots: tuple[tuple[Path, str], ...],
    *,
    repo_root: Path,
    known_paths: set[Path],
    known_ids: set[str],
) -> list[FinalResultsSource]:
    result: list[FinalResultsSource] = []
    for root, database_name in roots:
        if not root.exists():
            continue
        if not root.is_dir():
            raise FinalResultsSourceError("discovery root is not a directory")
        for child in sorted(root.iterdir(), key=lambda item: item.name):
            if not child.is_dir():
                continue
            resolved_child = child.resolve()
            try:
                resolved_child.relative_to(root)
                resolved_child.relative_to(repo_root)
            except ValueError as exc:
                raise FinalResultsSourceError("discovery child escapes configured root") from exc
            candidate = child / database_name
            if not candidate.exists():
                continue
            resolved = candidate.resolve()
            try:
                resolved.relative_to(root)
                resolved.relative_to(repo_root)
            except ValueError as exc:
                raise FinalResultsSourceError(
                    "discovered database escapes configured root"
                ) from exc
            if resolved in known_paths:
                continue
            source_id = _discovered_source_id(resolved)
            if source_id in known_ids:
                raise FinalResultsSourceError(f"duplicate final-results source id '{source_id}'")
            known_paths.add(resolved)
            known_ids.add(source_id)
            result.append(FinalResultsSource(
                source_id,
                f"Discovered isolated campaign: {child.name}",
                resolved,
                None,
                discovered=True,
            ))
    return result


def unverified_discovery_roots(
    registry_path: str | Path, *, repo_root: Path
) -> tuple[dict[str, str], ...]:
    """Declared discovery roots that cannot be read, for fail-closed readers.

    `load_final_results_sources()` silently skips an absent discovery root,
    which is safe for a catalogue that reports coverage per source. Family
    search cost distinguishes "no campaign there" from "that root could not be
    read" and never counts the latter as zero, so this companion reports the
    absent or non-directory roots explicitly.
    """
    parsed = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    if not isinstance(parsed, dict) or parsed.get("schema_version") != 2:
        return ()
    missing: list[dict[str, str]] = []
    for discovery_root, _database_name in _discovery_roots(
        parsed["discovery_roots"], repo_root=repo_root.resolve()
    ):
        try:
            mode = discovery_root.stat().st_mode
        except FileNotFoundError:
            missing.append({"path": str(discovery_root), "reason": "discovery root missing"})
            continue
        if not stat.S_ISDIR(mode):
            missing.append({
                "path": str(discovery_root), "reason": "discovery root is not a directory"
            })
    return tuple(missing)


def unresolved_operational_sources(
    registry_path: str | Path,
    *,
    api_db_path: str | Path | None = None,
) -> tuple[dict[str, str], ...]:
    """Declared ``api`` sources left unresolved because no operational path was supplied.

    Family search-cost aggregation must never claim complete coverage after
    silently skipping a declared operational source. The report sink has no
    operational database path, so it still skips the source entry (there is no
    path to open) but records it here as unverified, turning the family figure
    ``partial``. Callers that know the operational path (the API) pass it and
    resolve the source normally; ordinary ``load_final_results_sources`` loading
    is unchanged and keeps requiring that path.
    """
    if api_db_path is not None:
        return ()
    parsed = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    if not isinstance(parsed, dict) or parsed.get("schema_version") not in {1, 2}:
        return ()
    entries = parsed.get("sources")
    if not isinstance(entries, list):
        return ()
    unresolved: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("database") != "api":
            continue
        item = {
            "path": "api",
            "reason": "declared operational api source has no database path",
        }
        source_id = entry.get("id")
        if isinstance(source_id, str) and source_id:
            item["source_id"] = source_id
        unresolved.append(item)
    return tuple(unresolved)


def load_final_results_sources(
    path: str | Path,
    *,
    api_db_path: str | Path,
    repo_root: Path,
) -> tuple[FinalResultsSource, ...]:
    return _load_final_results_sources(
        path, api_db_path=api_db_path, repo_root=repo_root,
    )


def load_family_registry_sources(
    path: str | Path,
    *,
    api_db_path: str | Path | None,
    repo_root: Path,
) -> tuple[FinalResultsSource, ...]:
    """Load the same registry, skipping an operational source without a path.

    A report writer knows its report root but not the API's operational
    database, so an ``api`` source entry is left out rather than opened at a
    fabricated location. Callers that do know the operational path (the API)
    supply it and get the full declared set. The family loader pairs this with
    ``unresolved_operational_sources`` so the skipped entry is reported
    unverified rather than silently treated as complete coverage.
    """
    return _load_final_results_sources(
        path, api_db_path=api_db_path, repo_root=repo_root,
        skip_unknown_operational=api_db_path is None,
    )


def _load_final_results_sources(
    path: str | Path,
    *,
    api_db_path: str | Path | None,
    repo_root: Path,
    skip_unknown_operational: bool = False,
) -> tuple[FinalResultsSource, ...]:
    """Load manual sources and bounded, repository-confined discovered databases."""
    registry_path = Path(path)
    try:
        parsed = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FinalResultsSourceError(f"cannot read final-results sources: {exc}") from exc
    if not isinstance(parsed, dict):
        raise FinalResultsSourceError("final-results registry must be an object")
    version = parsed.get("schema_version")
    if version not in {1, 2}:
        raise FinalResultsSourceError("final-results registry schema_version must be 1 or 2")
    expected_keys = {"schema_version", "sources"} if version == 1 else {
        "schema_version", "sources", "discovery_roots"
    }
    if set(parsed) != expected_keys:
        raise FinalResultsSourceError("final-results registry has unsupported top-level keys")
    entries = parsed.get("sources")
    if not isinstance(entries, list) or (version == 1 and not entries):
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
            "id", "label", "database"
        }:
            raise FinalResultsSourceError("final-results source has unsupported or missing keys")
        source_id = entry.get("id")
        if not _valid_source_id(source_id):
            raise FinalResultsSourceError("source id must be a non-empty ASCII alphanumeric slug")
        if source_id in source_ids:
            raise FinalResultsSourceError(f"duplicate final-results source id '{source_id}'")
        label = entry.get("label")
        if not isinstance(label, str) or not label.strip():
            raise FinalResultsSourceError("source label must be a non-empty string")
        database = entry.get("database")
        if database == "api":
            if api_db_path is None:
                if skip_unknown_operational:
                    continue
                raise FinalResultsSourceError("operational database path is unknown")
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
        artifact_root = (
            _confined_path(entry["artifact_root"], repo_root=root)
            if "artifact_root" in entry
            else None
        )
        source_ids.add(source_id)
        paths.add(resolved)
        result.append(FinalResultsSource(source_id, label, resolved, campaign_id, artifact_root))
    if version == 2:
        result.extend(_discover_sources(
            _discovery_roots(parsed["discovery_roots"], repo_root=root),
            repo_root=root,
            known_paths=paths,
            known_ids=source_ids,
        ))
    return tuple(result)
