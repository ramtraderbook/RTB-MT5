"""Read cross-mission attempt memory from verified temporary SQLite snapshots."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from rtb.final_results_sources import FinalResultsSourceError, load_final_results_sources
from rtb.storage.attempt_memory import AttemptMemoryRepository, FamilyMemory
from rtb.storage.strategy_designs import StrategyDesignRepository


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _snapshot(source: Path, temporary: Path) -> Path:
    wal = Path(str(source) + "-wal")
    for index in range(3):
        attempt_dir = temporary / str(index)
        attempt_dir.mkdir()
        destination = attempt_dir / "snapshot.db"
        wal_exists = wal.exists()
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
        if before == copied == after and wal.exists() == wal_exists:
            return destination
    raise RuntimeError("unstable snapshot")


def _identity(attempt: object) -> tuple[str, str, str | None]:
    return (attempt.campaign_id, attempt.design_id, attempt.candidate_id)


def read_prior_sources(
    conn: sqlite3.Connection, fingerprint: str, current_memory: FamilyMemory,
    *, registry: Path, repo_root: Path,
) -> dict[str, object]:
    try:
        registry.stat()
    except FileNotFoundError:
        return {"configured": False}
    except OSError as exc:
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
        sources = load_final_results_sources(
            registry, api_db_path=current_path or repo_root, repo_root=repo_root
        )
    except (FinalResultsSourceError, OSError, TypeError, UnicodeDecodeError) as exc:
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
