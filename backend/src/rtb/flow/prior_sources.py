"""Read cross-mission attempt memory from verified temporary SQLite snapshots."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing
from pathlib import Path

from rtb.final_results_sources import (
    FinalResultsSource,
    FinalResultsSourceError,
    _confined_path,
    _discovered_source_id,
    _discovery_roots,
    _valid_source_id,
)
from rtb.storage.attempt_memory import AttemptMemoryRepository, FamilyMemory
from rtb.storage.strategy_designs import StrategyDesignRepository


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _wal_present(wal: Path) -> bool:
    try:
        wal.stat()
    except FileNotFoundError:
        return False
    return True


def _reject_duplicate_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate registry member: {key}")
        result[key] = value
    return result


def _load_sources(
    parsed: object, *, repo_root: Path, operational_db_path: Path | None,
) -> tuple[FinalResultsSource, ...]:
    if not isinstance(parsed, dict):
        raise FinalResultsSourceError("final-results registry must be an object")
    version = parsed.get("schema_version")
    if version not in (1, 2):
        raise FinalResultsSourceError("final-results registry schema_version must be 1 or 2")
    keys = {"schema_version", "sources"}
    if version == 2:
        keys.add("discovery_roots")
    if set(parsed) != keys:
        raise FinalResultsSourceError("final-results registry has unsupported top-level keys")
    entries = parsed["sources"]
    if not isinstance(entries, list) or (version == 1 and not entries):
        raise FinalResultsSourceError("final-results sources must contain a non-empty sources list")
    root = repo_root.resolve()
    ids: set[str] = set()
    paths: set[Path] = set()
    result: list[FinalResultsSource] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise FinalResultsSourceError("each final-results source must be an object")
        if not set(entry) <= {"id", "label", "database", "campaign_id", "artifact_root"} or (
            set(entry) - {"campaign_id", "artifact_root"} != {"id", "label", "database"}
        ):
            raise FinalResultsSourceError("final-results source has unsupported or missing keys")
        source_id = entry["id"]
        if not _valid_source_id(source_id) or source_id in ids:
            raise FinalResultsSourceError("invalid or duplicate final-results source id")
        label = entry["label"]
        if not isinstance(label, str) or not label.strip():
            raise FinalResultsSourceError("source label must be a non-empty string")
        database = entry["database"]
        if database == "api":
            if operational_db_path is None:
                raise FinalResultsSourceError("operational database path is unknown")
            resolved = operational_db_path.resolve()
        else:
            resolved = _confined_path(database, repo_root=root)
        if resolved in paths:
            raise FinalResultsSourceError(f"duplicate final-results source path '{resolved}'")
        campaign_id = entry.get("campaign_id")
        if campaign_id is not None and (not isinstance(campaign_id, str) or not campaign_id):
            raise FinalResultsSourceError("source campaign_id must be a non-empty string")
        artifact_root = (
            _confined_path(entry["artifact_root"], repo_root=root)
            if "artifact_root" in entry else None
        )
        ids.add(source_id)
        paths.add(resolved)
        result.append(FinalResultsSource(source_id, label, resolved, campaign_id, artifact_root))
    if version == 2:
        for discovery_root, database_name in _discovery_roots(
            parsed["discovery_roots"], repo_root=root
        ):
            try:
                root_mode = discovery_root.stat().st_mode
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(root_mode):
                raise FinalResultsSourceError("discovery root is not a directory")
            for child in sorted(discovery_root.iterdir(), key=lambda item: item.name):
                if not stat.S_ISDIR(child.stat().st_mode):
                    continue
                resolved_child = child.resolve()
                resolved_child.relative_to(discovery_root)
                resolved_child.relative_to(root)
                candidate = child / database_name
                try:
                    candidate.stat()
                except FileNotFoundError:
                    continue
                resolved = candidate.resolve()
                resolved.relative_to(discovery_root)
                resolved.relative_to(root)
                if resolved in paths:
                    continue
                source_id = _discovered_source_id(resolved)
                if source_id in ids:
                    raise FinalResultsSourceError(
                        f"duplicate final-results source id '{source_id}'"
                    )
                paths.add(resolved)
                ids.add(source_id)
                result.append(FinalResultsSource(
                    source_id, f"Discovered isolated campaign: {child.name}",
                    resolved, None, discovered=True,
                ))
    return tuple(result)


def _snapshot(source: Path, temporary: Path) -> Path:
    wal = Path(str(source) + "-wal")
    for index in range(3):
        attempt_dir = temporary / str(index)
        attempt_dir.mkdir()
        destination = attempt_dir / "snapshot.db"
        wal_exists = _wal_present(wal)
        originals = [source, wal] if wal_exists else [source]
        targets = [destination, Path(str(destination) + "-wal")] if wal_exists else [destination]
        try:
            before = [_digest(path) for path in originals]
            for original, target in zip(originals, targets, strict=True):
                shutil.copyfile(original, target)
            copied = [_digest(path) for path in targets]
            after = [_digest(path) for path in originals]
        except FileNotFoundError:
            if not source.exists():
                raise
            continue
        if before == copied == after and _wal_present(wal) == wal_exists:
            return destination
    raise RuntimeError("unstable snapshot")


def _identity(attempt: object) -> tuple[str, str, str | None]:
    return (attempt.campaign_id, attempt.design_id, attempt.candidate_id)


def read_prior_sources(
    conn: sqlite3.Connection, fingerprint: str, current_memory: FamilyMemory,
    *, registry: Path, repo_root: Path, operational_db_path: Path | None = None,
) -> dict[str, object]:
    try:
        registry.stat()
    except FileNotFoundError:
        return {"configured": False}
    except (OSError, ValueError) as exc:
        return {
            "configured": True, "sources_checked": 0, "matches": [],
            "total_measured_count": 0,
            "unverified_sources": [{"path": str(registry), "reason": str(exc)}],
        }
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    current_path = Path(db_file).resolve() if db_file else None
    result: dict[str, object] = {
        "configured": True, "sources_checked": 0, "matches": [],
        "total_measured_count": 0, "unverified_sources": [],
    }
    try:
        parsed = json.loads(
            registry.read_bytes().decode("utf-8"), object_pairs_hook=_reject_duplicate_members
        )
        sources = _load_sources(
            parsed, operational_db_path=operational_db_path, repo_root=repo_root
        )
    except (ValueError, OSError, TypeError, UnicodeDecodeError) as exc:
        result["unverified_sources"].append({"path": str(registry), "reason": str(exc)})
        return result
    measured = {_identity(a) for a in current_memory.attempts if a.spent_measurement}
    external_measured: set[tuple[str, str, str | None]] = set()
    for source in sources:
        if current_path is not None and source.path == current_path:
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="rtb-prior-") as temporary:
                snapshot = _snapshot(source.path, Path(temporary))
                with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as copy:
                    copy.execute("PRAGMA query_only=ON")
                    copy.execute("BEGIN")
                    prior = StrategyDesignRepository(copy).prior_attempts_for(fingerprint)
                    memory = AttemptMemoryRepository(copy).family_memory(fingerprint)
            result["sources_checked"] += 1
            for attempt in memory.attempts:
                key = _identity(attempt)
                if attempt.spent_measurement and key not in measured:
                    external_measured.add(key)
            if prior or memory.measured_count:
                result["matches"].append({
                    "path": str(source.path), "prior_count": len(prior),
                    "measured_count": memory.measured_count,
                })
        except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
            result["unverified_sources"].append({"path": str(source.path), "reason": str(exc)})
    result["total_measured_count"] = len(external_measured)
    return result
