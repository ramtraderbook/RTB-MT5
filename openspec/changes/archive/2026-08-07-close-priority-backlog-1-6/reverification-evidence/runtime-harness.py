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
from rtb.storage.rowid_audit import (
    audit_non_positive_rowids,
    inspect_missing_guard_identities,
)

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
    missing, uncheckable_identities = inspect_missing_guard_identities(connection)
    rowids = audit_non_positive_rowids(connection)
    return {
        "version": schema.current_version(connection),
        "schema_sha256": schema._canonical_schema_sha256(connection),
        "attestation": verify_migration_attestation(connection).verdict,
        "missing_identities": [
            [item.table, list(item.columns), item.kind] for item in missing
        ],
        "uncheckable_identities": [item.table for item in uncheckable_identities],
        "rowid_verdict": rowids.verdict,
        "rowid_checked": list(rowids.checked),
        "rowid_immune": list(rowids.immune),
        "rowid_blocked": [item.table for item in rowids.blocked],
        "rowid_uncheckable": [item.table for item in rowids.uncheckable],
    }


def seed_deal_parent(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('s', 1, 1, 'EURUSD', 'H1', 'x')"
    )
    connection.execute(
        "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, "
        "symbol, timeframe, ingested_at_utc, total_net_profit, gross_profit, "
        "gross_loss, total_trades) VALUES "
        "('h', 's', 1, 1, 'EURUSD', 'H1', 'x', 1, 1, 0, 1)"
    )


def insert_deal(connection: sqlite3.Connection, *, rowid: int | None, seq: int) -> None:
    columns = (
        "backtest_id, seq, time_utc, deal_ticket, symbol, type, volume, price, "
        "commission, swap, profit"
    )
    values: tuple[object, ...] = (1, seq, f"2024-01-{seq + 1:02d}", 100 + seq)
    if rowid is not None:
        columns = f"id, {columns}"
        values = (rowid, *values)
    connection.execute(
        f"INSERT INTO deals ({columns}) VALUES "
        f"({','.join('?' for _ in values)}, 'EURUSD', 'buy', 0.1, 1.1, 0, 0, 1)",
        values,
    )


def main() -> None:
    result: dict[str, object] = {"latest_version": schema.latest_version()}
    with contextlib.closing(db.connect(":memory:")) as fresh:
        result["fresh"] = inspect(fresh)

    with contextlib.closing(sqlite3.connect(":memory:")) as planted:
        schema.apply_migrations(planted, target_version=27)
        seed_deal_parent(planted)
        insert_deal(planted, rowid=-1, seq=1)
        planted.commit()
        schema.apply_migrations(planted)
        insert_deal(planted, rowid=None, seq=2)
        result["planted_upgrade"] = {
            **inspect(planted),
            "deal_count_after_legitimate_insert": planted.execute(
                "SELECT COUNT(*) FROM deals"
            ).fetchone()[0],
        }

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
            BEGIN SELECT RAISE(ABORT, 'guarded identity already exists'); END;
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
    readonly: dict[str, object] = {}
    copies: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="rtb-reverify-") as temporary:
        for index, path in enumerate(databases):
            key = str(path.relative_to(ROOT))
            source = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                readonly[key] = inspect(source)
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
    result["readonly_originals"] = readonly
    result["upgraded_copies"] = copies
    result["originals_unchanged"] = before == {
        str(path.relative_to(ROOT)): snapshot(path) for path in databases
    }

    assert result["latest_version"] == 29
    assert result["fresh"]["version"] == 29
    assert result["fresh"]["attestation"] == "verified"
    assert result["fresh"]["rowid_verdict"] == "clean"
    assert result["fresh"]["missing_identities"] == []
    assert result["fresh"]["uncheckable_identities"] == []
    assert result["planted_upgrade"]["deal_count_after_legitimate_insert"] == 2
    assert result["planted_upgrade"]["rowid_verdict"] == "clean"
    assert result["repaired_missing_unique"]["replace_refused"] is True
    assert result["repaired_missing_unique"]["missing_identities"] == []
    assert result["unrepairable_refusal"]["error"] is not None
    assert result["unrepairable_refusal"]["version"] == 28
    assert result["unrepairable_refusal"]["schema_unchanged"] is True
    assert result["unrepairable_refusal"]["ledger_29_rows"] == 0
    assert all(item["attestation"].startswith("verified") for item in readonly.values())
    assert all(item["rowid_verdict"] == "clean" for item in readonly.values())
    assert all(item["version"] == 29 for item in copies.values())
    assert all(item["attestation"].startswith("verified") for item in copies.values())
    assert all(item["rowid_verdict"] == "clean" for item in copies.values())
    assert all(item["missing_identities"] == [] for item in copies.values())
    assert result["originals_unchanged"] is True
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
