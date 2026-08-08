from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.errors import UnsupportedMigrationShapeError
from rtb.storage.rowid_audit import inspect_missing_guard_identities


ROOT = Path(__file__).resolve().parents[4]


def snapshot(path: Path) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{path}{suffix}")
        result[suffix or "db"] = (
            hashlib.sha256(candidate.read_bytes()).hexdigest()
            if candidate.exists()
            else None
        )
    return result


def inspect(connection: sqlite3.Connection) -> dict[str, object]:
    missing, uncheckable = inspect_missing_guard_identities(connection)
    return {
        "version": schema.current_version(connection),
        "attestation": verify_migration_attestation(connection).verdict,
        "missing_identities": [
            [item.table, list(item.columns), item.kind] for item in missing
        ],
        "uncheckable_identities": [item.table for item in uncheckable],
    }


def main() -> None:
    result: dict[str, object] = {"latest_version": schema.latest_version()}
    with contextlib.closing(db.connect(":memory:")) as fresh:
        result["fresh"] = inspect(fresh)

    with contextlib.closing(sqlite3.connect(":memory:")) as repaired:
        schema.apply_migrations(repaired, target_version=18)
        repaired.executescript(
            """
            CREATE TABLE incomplete_guard (
                id INTEGER PRIMARY KEY,
                code TEXT NOT NULL UNIQUE
            );
            CREATE TRIGGER incomplete_guard_no_reinsert_existing
            BEFORE INSERT ON incomplete_guard
            WHEN EXISTS (SELECT 1 FROM incomplete_guard WHERE id = NEW.id)
            BEGIN SELECT RAISE(ABORT, 'identity already exists'); END;
            """
        )
        repaired.commit()
        schema.apply_migrations(
            repaired, target_version=19, adopt_mismatched_schema=True
        )
        schema.apply_migrations(repaired)
        repaired.execute("INSERT INTO incomplete_guard (code) VALUES ('same')")
        refused_replace = False
        try:
            repaired.execute(
                "INSERT OR REPLACE INTO incomplete_guard (code) VALUES ('same')"
            )
        except sqlite3.IntegrityError:
            refused_replace = True
        result["repaired_missing_unique"] = {
            **inspect(repaired),
            "replace_refused": refused_replace,
        }

    with contextlib.closing(sqlite3.connect(":memory:")) as refused:
        schema.apply_migrations(refused, target_version=18)
        refused.executescript(
            """
            CREATE TABLE expression_guard (id INTEGER PRIMARY KEY, code TEXT NOT NULL);
            CREATE UNIQUE INDEX expression_guard_code_unique
            ON expression_guard(lower(code));
            CREATE TRIGGER expression_guard_no_reinsert_existing
            BEFORE INSERT ON expression_guard
            WHEN EXISTS (SELECT 1 FROM expression_guard WHERE id = NEW.id)
            BEGIN SELECT RAISE(ABORT, 'identity already exists'); END;
            """
        )
        refused.commit()
        schema.apply_migrations(
            refused, target_version=28, adopt_mismatched_schema=True
        )
        before_hash = schema._canonical_schema_sha256(refused)
        refusal = None
        try:
            schema.apply_migrations(refused)
        except UnsupportedMigrationShapeError as exc:
            refusal = str(exc)
        result["unrepairable_refusal"] = {
            "error": refusal,
            "version": schema.current_version(refused),
            "schema_unchanged": schema._canonical_schema_sha256(refused)
            == before_hash,
            "ledger_29_rows": refused.execute(
                "SELECT COUNT(*) FROM schema_migrations WHERE version = 29"
            ).fetchone()[0],
        }

    databases = [ROOT / "research.db", ROOT / "backend" / "var" / "rtb.db"]
    before = {str(path.relative_to(ROOT)): snapshot(path) for path in databases}
    copies: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="rtb-remediation-") as temporary:
        for index, path in enumerate(databases):
            key = str(path.relative_to(ROOT))
            source = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                copy_path = Path(temporary) / f"copy-{index}.db"
                destination = sqlite3.connect(copy_path)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            finally:
                source.close()
            with contextlib.closing(db.connect(copy_path)) as upgraded:
                copies[key] = inspect(upgraded)
    result["upgraded_copies"] = copies
    result["originals_unchanged"] = before == {
        str(path.relative_to(ROOT)): snapshot(path) for path in databases
    }

    assert result["latest_version"] == 29
    assert result["fresh"] == {
        "version": 29,
        "attestation": "verified",
        "missing_identities": [],
        "uncheckable_identities": [],
    }
    assert result["repaired_missing_unique"]["replace_refused"] is True
    assert result["repaired_missing_unique"]["missing_identities"] == []
    assert result["unrepairable_refusal"]["error"] is not None
    assert result["unrepairable_refusal"]["version"] == 28
    assert result["unrepairable_refusal"]["schema_unchanged"] is True
    assert result["unrepairable_refusal"]["ledger_29_rows"] == 0
    assert all(item["version"] == 29 for item in copies.values())
    assert all(item["missing_identities"] == [] for item in copies.values())
    assert result["originals_unchanged"] is True
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
